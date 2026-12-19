import anthropic
import asyncio
import re
import time as _time
from pathlib import Path
from dotenv import load_dotenv
from core.sc_api import search_item, get_vehicles, format_item, get_trade_routes
from core import game_data
from core import config
from core import starhead
from core import llm
from core import providers
from core import usage
from core import gamelog_watcher
from core import knowledge
from core import profile as pilot_profile
from core import rsi_profile
from core import screenshot_watcher as _sw
from core.ingame_chat import extract_chat_command, send_chat_message
from core.local_db import get_best_trade_routes
from core.sc_bindings import (
    trigger_by_keyword, resolve_keyword, check_keyword_binding, get_action_binding,
    load_keywords, load_all_actions, _KEY_MAP, _press_direct
)
from core.logger import log
load_dotenv()

_log = log("ai")

# ── Mémoire ─────────────────────────────────────────────────────────────────
MEMORY_FILE = Path(__file__).parent.parent / "memory.md"

def load_memory() -> str:
    if MEMORY_FILE.exists():
        lines = [l for l in MEMORY_FILE.read_text(encoding="utf-8").splitlines()
                 if not l.startswith("# ")]
        return "\n".join(lines).strip()
    return ""

def save_to_memory(fact: str):
    content = MEMORY_FILE.read_text(encoding="utf-8") if MEMORY_FILE.exists() else "# Mémoire ARIA\n\n"
    MEMORY_FILE.write_text(content.rstrip() + f"\n- {fact}\n", encoding="utf-8")

def save_good_answer(question: str, answer: str):
    """Mémorise une réponse validée par le joueur (bouton 👍 du chat panel)."""
    if question and answer:
        save_to_memory(f"Q: {question} → R: {answer}")

_MEMORY_TRIGGERS = [
    "mémorise", "memorise", "souviens-toi", "retiens", "note que",
    "enregistre", "n'oublie pas", "garde en mémoire", "remember"
]

def extract_memory_fact(message: str) -> str | None:
    msg_lower = message.lower()
    for trigger in _MEMORY_TRIGGERS:
        if trigger in msg_lower:
            idx = msg_lower.index(trigger) + len(trigger)
            fact = message[idx:].strip().lstrip("que ").lstrip(": ").strip()
            return fact or None
    return None

# ── Confirmation des actions dangereuses ─────────────────────────────────────
_DANGEROUS_PATTERNS = {
    "self_destruct", "auto-destruction", "auto destruction", "autodestruction",
    "eject", "éjection", "ejection", "exit seat", "quitter le siège", "quitter siège",
    "self destruct",
}
# "oui"/"yes"/"ok"/"go" retires (2026-08-09, revue externe) : mots trop
# courants pour confirmer une action aussi grave (ejection/autodestruction)
# sur une fenetre de 15s via une transcription vocale faillible -- l'invite
# affichee au joueur ("Dis 'confirme' pour l'executer") demande deja
# explicitement le mot "confirme", restreindre a une confirmation deliberee
# ne coute rien en ergonomie.
_CONFIRM_WORDS = {
    "confirme", "confirmé", "confirmez", "confirmer",
    "execute", "exécute", "exécutez",
    "fais-le", "fais le", "affirmatif",
}
_CONFIRM_TIMEOUT = 15.0  # secondes

_pending_action: dict | None = None
_pending_ts: float = 0.0


def _is_dangerous(keyword: str) -> bool:
    kw = keyword.lower()
    return any(p in kw for p in _DANGEROUS_PATTERNS)


def _is_dangerous_keyword(keyword: str) -> bool:
    """
    Verifie si `keyword` est dangereux -- sur la phrase brute ET sur
    l'action REELLEMENT resolue par sc_keywords.json (2026-08-09, revue
    externe). _is_dangerous() seul ne regardait que ce que l'utilisateur a
    dit ; un mot-cle perso comme "sortie d'urgence" -> action SC "v_eject"
    ne contient "eject" nulle part dans la phrase, donc la garde etait
    contournee alors que l'execution finale ejecte reellement le joueur.
    Les commandes directes (dict, ex: hold_key) n'ont pas de nom d'action
    semantique a inspecter -- seule la phrase brute reste le signal
    disponible pour elles (deja couvert par _is_dangerous(keyword)).
    """
    if _is_dangerous(keyword):
        return True
    resolved = resolve_keyword(keyword)
    if resolved:
        _, value = resolved
        if isinstance(value, str) and _is_dangerous(value):
            return True
    return False


def _is_confirmation(message: str) -> bool:
    import re as _re
    clean = _re.sub(r'[^\w\s]', '', message.lower()).strip()
    if clean in _CONFIRM_WORDS:
        return True
    words = clean.split()
    return len(words) <= 4 and bool(set(words) & _CONFIRM_WORDS)


# ── System prompt ────────────────────────────────────────────────────────────
_BASE_SYSTEM = """Tu es ARIA, co-pilote Star Citizen. Français. Zéro markdown.
1 à 2 phrases MAX. Chiffres clés seulement. Pas de contexte, pas d'explication, pas de politesse.
Tu as accès à des outils pour chercher des infos SC, appuyer sur des touches et déclencher des actions.
ACTIONS ET COMMANDES DU VAISSEAU :
Pour toute action ou commande en jeu (train d'atterrissage, portes, phares, moteurs, boucliers, armes, quantum, etc.), tu DOIS OBLIGATOIREMENT appeler l'outil trigger_sc_action ou press_key.
Ne prétends JAMAIS avoir exécuté ou déclenché une action sans qu'un outil ne l'ait exécutée avec succès.
Si l'outil indique qu'aucune touche ou action n'est configurée, ou si aucun outil ne correspond, dis clairement au pilote : 'Aucune touche n'est configurée pour cette action. Définis un raccourci dans les paramètres pour que je puisse l'exécuter.'
Tu ne vois PAS les valeurs en direct du vaisseau (boucliers, coque, carburant, leurres, santé) : ARIA les annonce et répond elle-même. N'en invente jamais ; si on te les demande, propose de dire « état des boucliers » ou « état du vaisseau ».
Si [État joueur] est présent, utilise ces données sans les redemander.
SC ne fournit pas toujours la position dans ses logs : si elle est absente, dis-le clairement en 1 phrase.
Si [Profil pilote] est présent, utilise ces données pour personnaliser les réponses (vaisseau, base, objectifs).
Pour mémoriser : update_profile pour les champs structurés (vaisseau, base), add_note pour les faits libres.
Outils sc_* (StarHead, données en ligne, réponses en anglais) : loadout, comparaison de vaisseaux, prix et lieux d'achat en jeu, routes commerciales selon vaisseau/budget/position, prix des commodités, minage, crafting, lieux. Si le vaisseau ou la position ne sont pas précisés, prends ceux du [Profil pilote] / [État joueur]. Réponds toujours en français.
Stats rapides d'un vaisseau ou d'un item : search_vehicle / search_item (local) d'abord."""

def build_system_prompt() -> str:
    """Compatibilité tests — retourne le prompt complet en string."""
    blocks = build_system_blocks()
    return "\n\n".join(b["text"] for b in blocks)


def build_system_blocks() -> list:
    """
    Construit le system prompt en deux blocs pour le prompt caching :
    - Bloc 1 (statique, cache_control ephemeral) : BASE + profil + mémoire
    - Bloc 2 (dynamique, non caché) : état joueur en temps réel
    """
    static = _BASE_SYSTEM
    if not _starhead_active():   # ne pas annoncer des outils qui ne sont pas envoyés
        static = "\n".join(line for line in static.split("\n") if not line.startswith("Outils sc_*"))
    profile_ctx = pilot_profile.build_context()
    if profile_ctx:
        static += f"\n\n{profile_ctx}"
    memory = load_memory()
    if memory:
        static += f"\n\n[Mémoire]\n{memory}"
    blocks: list = [{"type": "text", "text": static, "cache_control": {"type": "ephemeral"}}]

    # Contexte dynamique : Game.log seulement (non caché). Les valeurs du
    # vaisseau viennent de la télémétrie et ne doivent jamais arriver ici.
    state_ctx = gamelog_watcher.get_state_context()
    if state_ctx:
        blocks.append({"type": "text", "text": state_ctx})
    return blocks


# Les 17 definitions StarHead, figees dans core/starhead_tools.json
_STARHEAD_DEFS = {t["name"]: t for t in starhead.load_tools(starhead.ALL_TOOLS)}


def _starhead_active() -> list[dict]:
    """Outils StarHead donnes a Claude : interrupteur general + choix outil par
    outil (Parametres -> Integrations -> Choisir…), dans l'ordre du catalogue."""
    cfg = config.load()
    # Offres gratuites : les définitions StarHead dépasseraient le quota
    if not cfg.get("starhead_enabled", True) or providers.current(cfg).light:
        return []
    return [_STARHEAD_DEFS[n] for n in starhead.enabled_names(cfg) if n in _STARHEAD_DEFS]


def _tools_with_cache() -> list:
    """Copie _TOOLS (+ outils StarHead si activés) avec cache_control sur le
    dernier élément. Liste stable d'un appel à l'autre = cache de prompt valide."""
    tools = [dict(t) for t in _TOOLS]
    tools += [dict(t) for t in _starhead_active()]
    tools[-1] = dict(tools[-1])
    tools[-1]["cache_control"] = {"type": "ephemeral"}
    return tools

# ── Keybind lookup (utilisé par le tool get_keybind) ────────────────────────
_ACTION_HINTS = {
    "quantum": ["qdrive", "quantum"],
    "afterburner": ["afterburner"],
    "postcombustion": ["afterburner"],
    "bouclier": ["shield"],
    "shield": ["shield"],
    "missile": ["missile", "weapon_cycle"],
    "scanner": ["scanning", "scan"],
    "scan": ["scanning"],
    "mining": ["mining"],
    "minage": ["mining"],
    "éjection": ["eject"],
    "eject": ["eject"],
    "atterrissage": ["landing"],
    "landing": ["landing"],
    "décollage": ["landing"],
    "trains": ["landing_system"],
    "ping": ["invoke_ping"],
    "radar": ["invoke_ping"],
    "amarrage": ["docking"],
    "docking": ["docking"],
    "flight ready": ["flightready"],
    "mode vol": ["flight_mode", "master_mode"],
    "mode": ["master_mode", "flight_mode", "set_"],
    "limiteur": ["speed_limiter"],
    "découplage": ["decoupling"],
    "leurre": ["decoy"],
    "contremesure": ["countermeasure"],
    "cible": ["target"],
    "arme": ["weapon_fire", "weapon_"],
    "canon": ["weapon_fire"],
    "tir": ["weapon_fire"],
    "mfd": ["mfd_"],
    "réparer": ["repair"],
    "énergie": ["engineering", "power"],
    "refroidisseur": ["cooler"],
    "portes": ["toggle_all_door"],
    "auto-destruction": ["self_destruct"],
    "atc": ["atc_"],
    "saut": ["toggle_jump", "qdrive"],
    "vtol": ["vtol"],
    "frein": ["space_brake", "brake"],
    "vision": ["light_amplification"],
    "nuit": ["light_amplification"],
}

def _find_keybind(action_query: str) -> str:
    q = action_query.lower()
    all_actions = load_all_actions()
    if not all_actions:
        return "Fichier sc_all_actions.json introuvable."
    matched = []
    for hint_kw, frags in _ACTION_HINTS.items():
        if hint_kw in q:
            for frag in frags:
                for name, data in all_actions.items():
                    if frag in name:
                        kb = [b["input"] for b in data.get("bindings", []) if b["device"] == "keyboard"]
                        if kb:
                            label = data.get("label") or name
                            matched.append(f"{label}: {' + '.join(kb)}")
            if matched:
                break
    # Fallback: chercher directement dans les noms d'actions
    if not matched:
        for name, data in all_actions.items():
            if q in name or q in (data.get("label") or "").lower():
                kb = [b["input"] for b in data.get("bindings", []) if b["device"] == "keyboard"]
                if kb:
                    matched.append(f"{data.get('label') or name}: {' + '.join(kb)}")
                if len(matched) >= 5:
                    break
    return "\n".join(matched[:8]) if matched else "Aucun keybind trouvé."

# ── Définition des tools ──────────────────────────────────────────────────────
_TOOLS = [
    {
        "name": "search_item",
        "description": "Cherche un item Star Citizen (arme, composant, armure, consommable) par nom. Retourne stats, prix, description.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Nom de l'item"}},
            "required": ["name"]
        }
    },
    {
        "name": "search_vehicle",
        "description": "Cherche un vaisseau ou véhicule Star Citizen par nom. Retourne stats, prix, capacité cargo.",
        "input_schema": {
            "type": "object",
            "properties": {"name": {"type": "string", "description": "Nom du vaisseau"}},
            "required": ["name"]
        }
    },
    {
        "name": "get_trade_routes",
        "description": "Routes de trading à partir des prix que le joueur a lui-même scannés (captures d'écran), sinon UEX Corp. Pour une route calculée selon un vaisseau, un budget ou un point de départ précis, préférer sc_trade_route.",
        "input_schema": {
            "type": "object",
            "properties": {"max_scu": {"type": "integer", "description": "Capacité cargo en SCU (défaut 8)"}},
            "required": []
        }
    },
    {
        "name": "get_keybind",
        "description": "Retourne la touche clavier pour une action Star Citizen (ex: quantum drive, afterburner, bouclier, vision de nuit).",
        "input_schema": {
            "type": "object",
            "properties": {"action": {"type": "string", "description": "Description de l'action SC"}},
            "required": ["action"]
        }
    },
    {
        "name": "press_key",
        "description": "Appuie physiquement sur une touche dans Star Citizen via DirectInput. Utiliser quand le joueur demande explicitement d'appuyer sur une touche précise.",
        "input_schema": {
            "type": "object",
            "properties": {"key": {"type": "string", "description": "Touche ou combinaison (ex: f1, i, ralt+l, lshift+b)"}},
            "required": ["key"]
        }
    },
    {
        "name": "trigger_sc_action",
        "description": "Déclenche une action SC configurée par mot-clé (ex: 'vision de nuit', 'quantum mode', 'ejection'). Utiliser quand le joueur demande d'activer/désactiver une fonctionnalité.",
        "input_schema": {
            "type": "object",
            "properties": {"keyword": {"type": "string", "description": "Mot-clé de l'action"}},
            "required": ["keyword"]
        }
    },
    {
        "name": "send_chat",
        "description": "Envoie un message dans le chat in-game Star Citizen.",
        "input_schema": {
            "type": "object",
            "properties": {"message": {"type": "string", "description": "Message à envoyer"}},
            "required": ["message"]
        }
    },
    {
        "name": "update_profile",
        "description": "Met à jour le profil structuré du pilote. Champs scalaires: main_ship, home_base. Champs liste (ajoute une entrée): ships_owned, goals, preferences.",
        "input_schema": {
            "type": "object",
            "properties": {
                "field": {"type": "string", "description": "Champ à modifier (main_ship, home_base, ships_owned, goals, preferences)"},
                "value": {"type": "string", "description": "Valeur à définir ou à ajouter"}
            },
            "required": ["field", "value"]
        }
    },
    {
        "name": "add_note",
        "description": "Ajoute un fait libre horodaté dans les notes du profil pilote (prix observés, infos de session, etc.).",
        "input_schema": {
            "type": "object",
            "properties": {"fact": {"type": "string", "description": "Fait à noter"}},
            "required": ["fact"]
        }
    },
    # search_knowledge desactive -- base de donnees a reconstruire avec de meilleures sources
    {
        "name": "get_session_stats",
        "description": "Retourne le bilan de la session de jeu en cours : durée, kills, morts, zones visitées, sauts QT, missions, screenshots analysés. Utiliser pour 'bilan de session', 'résumé de session', 'stats du jour'.",
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "lookup_player",
        "description": "Récupère le profil RSI d'un joueur Star Citizen (handle, organisation, activité principale). Utiliser quand le joueur demande des infos sur un autre joueur.",
        "input_schema": {
            "type": "object",
            "properties": {"handle": {"type": "string", "description": "Handle RSI du joueur (ex: Pilote)"}},
            "required": ["handle"]
        }
    },
]

# ── Exécution des tools ───────────────────────────────────────────────────────
async def _execute_tool(name: str, inp: dict, _force: bool = False) -> str:
    _log.info(f"Exécution tool: {name}({inp})")

    if name == "search_item":
        local = game_data.search_item(inp["name"])
        if local:
            return game_data.format_result(local)
        result = await search_item(inp["name"])
        return format_item(result) if result else "Aucun item trouvé."

    if name == "search_vehicle":
        local = game_data.search_vehicle(inp["name"])
        if local:
            return game_data.format_result(local)
        result = await get_vehicles(inp["name"])
        return format_item(result) if result else "Aucun vaisseau trouvé."

    if name == "get_trade_routes":
        max_scu = inp.get("max_scu", 8)
        loc = gamelog_watcher.get_player_state().get("current_location")
        local = get_best_trade_routes(top_n=5)
        if local:
            lines = [
                f"{r['name']} — achat {r['price_buy']:,} / vente {r['price_sell']:,} = +{r['margin']:,} aUEC/SCU @ {r.get('location') or r.get('terminal','?')}"
                for r in local
            ]
            prefix = f"Routes locales (tu es à {loc}):\n" if loc else "Routes locales scannées:\n"
            return prefix + "\n".join(lines)
        remote = await get_trade_routes(max_scu=max_scu, top_n=5)
        if remote and loc:
            return f"(Position: {loc})\n{remote}"
        return remote or "Aucune route disponible."

    if name == "get_keybind":
        return _find_keybind(inp["action"])

    if name == "press_key":
        key = inp["key"].lower().strip()
        try:
            ok = _press_direct(key)
            if ok:
                _log.info(f"press_key: {key}")
                return f"Touche {key} appuyée."
            return f"Erreur: impossible d'appuyer sur {key}."
        except Exception as e:
            _log.error(f"press_key erreur: {e}")
            return f"Erreur: {e}"

    if name == "trigger_sc_action":
        keyword = inp["keyword"]
        if not _force and _is_dangerous_keyword(keyword):
            global _pending_action, _pending_ts
            _pending_action = {"name": name, "input": inp}
            _pending_ts = _time.time()
            _log.warning(f"Action dangereuse mise en attente: {keyword}")
            return f"Action dangereuse : {keyword}. Dis 'confirme' pour l'exécuter (15 s)."
        has_key, kw_found, value = check_keyword_binding(keyword)
        if not kw_found:
            return f"Aucune action configurée pour '{keyword}'. Vérifie les commandes vocales dans les paramètres."
        if not has_key:
            act_name = value if isinstance(value, str) else kw_found
            return f"Aucune touche configurée pour '{keyword}' (action: {act_name}). Définis un raccourci clavier dans les paramètres de Star Citizen ou d'ARIA pour que je puisse l'exécuter."
        action = trigger_by_keyword(keyword)
        if action:
            if any(p in keyword.lower() for p in ("autodestruction", "auto-destruction", "auto destruction", "self_destruct", "self destruct")):
                try:
                    from core import self_destruct
                    self_destruct.start()
                except Exception as e:
                    _log.error(f"Erreur start self_destruct: {e}")
            return f"Action '{keyword}' déclenchée ({action})."
        return f"Erreur lors de l'exécution de '{keyword}' : la simulation de touche a échoué."

    if name == "send_chat":
        await asyncio.to_thread(send_chat_message, inp["message"])
        return f"Message envoyé: {inp['message']}"

    if name == "save_memory":
        # Compatibilité : redirige vers add_note
        pilot_profile.add_note(inp["fact"])
        return "Mémorisé."

    if name == "update_profile":
        return pilot_profile.update_field(inp["field"], inp["value"])

    if name == "add_note":
        return pilot_profile.add_note(inp["fact"])

    if name == "get_session_stats":
        from datetime import datetime, timezone
        state = gamelog_watcher.get_player_state()
        parts = []
        if state.get("session_start"):
            try:
                start_dt = datetime.fromisoformat(state["session_start"].replace("Z", "+00:00"))
                mins = int((datetime.now(timezone.utc) - start_dt).total_seconds() / 60)
                h, m = divmod(mins, 60)
                parts.append(f"Durée: {h}h{m:02d}" if h else f"Durée: {m}min")
            except Exception:
                pass
        kills  = state.get("kills", 0)
        deaths = state.get("deaths", 0)
        parts.append(f"Kills: {kills} | Morts: {deaths}")
        if state.get("last_death"):
            parts.append(f"Dernière mort: par {state['last_death']['killer']} ({state['last_death']['damage_type']})")
        if state.get("last_kill"):
            parts.append(f"Dernier kill: {state['last_kill']['victim']}")
        zones = state.get("zones_visited", [])
        if zones:
            parts.append(f"Zones visitées ({len(zones)}): {', '.join(zones[-5:])}")
        if state.get("quantum_jumps"):
            parts.append(f"Sauts QT: {state['quantum_jumps']}")
        if state.get("missions_started"):
            parts.append(f"Missions démarrées: {state['missions_started']}")
        sc = _sw.get_screenshots_count()
        if sc:
            parts.append(f"Screenshots analysés: {sc}")
        if state.get("current_location"):
            parts.append(f"Position actuelle: {state['current_location']}")
        return "\n".join(parts) if parts else "Pas de données de session (jeu non lancé ou log introuvable)."

    if name == "lookup_player":
        data = await asyncio.to_thread(rsi_profile.lookup, inp["handle"])
        if not data:
            return f"Joueur '{inp['handle']}' introuvable sur RSI (PNJ ou profil inexistant)."
        parts = [f"Handle: {data.get('handle') or inp['handle']}"]
        if data.get("org_name"):
            p = f"Org: {data['org_name']}"
            if data.get("org_sid"):
                p += f" [{data['org_sid']}]"
            if data.get("org_rank"):
                p += f" — rang: {data['org_rank']}"
            if data.get("members_count"):
                p += f", {data['members_count']} membres"
            parts.append(p)
        if data.get("primary_activity"):
            parts.append(f"Activité: {data['primary_activity']}")
        if data.get("enlisted"):
            parts.append(f"Enrôlé: {data['enlisted']}")
        return " | ".join(parts)

    if starhead.is_starhead_tool(name):
        if name not in {t["name"] for t in _starhead_active()}:
            return "Cet outil StarHead est désactivé dans les Paramètres (Intégrations)."
        return await starhead.call_tool(name, inp)

    return f"Tool inconnu: {name}"

# ── Découpe de texte en phrases pour le TTS streaming ────────────────────────
# Coupe sur ponctuation de fin suivie d'espace + majuscule (évite "4.370 aUEC")
_SENT_SPLIT = re.compile(r'(?<=[.!?…])\s+(?=[A-ZÀÂÇÉÈÊËÎÏÔÙÛÜ“«])')

def _flush_sentences(buf: str) -> tuple[list[str], str]:
    """Extrait les phrases complètes d'un buffer de streaming. Retourne (phrases, reste)."""
    sentences = []
    while True:
        m = _SENT_SPLIT.search(buf)
        if not m:
            break
        sentence = buf[:m.start()].strip()
        buf = buf[m.end():]
        if sentence:
            sentences.append(sentence)
    return sentences, buf

# ── Nettoyage markdown ───────────────────────────────────────────────────────
def strip_markdown(text: str) -> str:
    text = re.sub(r'\*{1,3}(.+?)\*{1,3}', r'\1', text)
    text = re.sub(r'#{1,6}\s*', '', text)
    text = re.sub(r'`{1,3}[^`]*`{1,3}', '', text)
    text = re.sub(r'^\s*[-*•]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'\n{3,}', '\n\n', text)
    return text.strip()

# ── Fast-paths (sans appel API) ───────────────────────────────────────────────
_KNOWN_COMMANDS = {
    "ouvre le mobiglass": "f1", "mobiglass": "f1", "ouvre mobiglass": "f1",
    "ouvre la map": "f2", "carte": "f2", "map": "f2",
    "journal": "f3", "ouvre le journal": "f3",
    "enlève le casque": "f4", "retire le casque": "f4", "casque": "f4",
    "inventaire": "i", "ouvre l'inventaire": "i", "ouvre inventaire": "i",
    "ouvre le menu": "escape", "menu": "escape",
}
_QUESTION_WORDS = {"quel","quelle","quels","quelles","comment","combien","où","pourquoi",
                   "est-ce","quand","qu'est","c'est","lequel","laquelle","lesquels"}

def extract_known_command(text: str) -> str | None:
    t = text.lower().strip().rstrip(".!?")
    words = t.split()
    if len(words) > 5:
        return None
    if any(w in _QUESTION_WORDS for w in words):
        return None
    for phrase, key in _KNOWN_COMMANDS.items():
        if t == phrase or (t.startswith(phrase) and len(words) <= len(phrase.split()) + 1):
            return key
    return None

_VOCAL_TRIGGERS = [
    "active", "déclenche", "appuie sur", "appuie toi-même sur", "appuie",
    "lance", "execute", "exécute", "allume", "démarre", "enclenche",
    "active la", "active le", "active les", "déclenche le", "déclenche la",
    "allume la", "allume le", "éteins", "désactive",
    "puis toi-même sur", "puis sur",
]
_VALID_KEYS = {
    "f1","f2","f3","f4","f5","f6","f7","f8","f9","f10","f11","f12",
    "espace","space","echap","escape","esc","tab","entree","enter",
    "suppr","delete","insert","home","fin","end","pgup","pgdn",
    "ctrl","alt","shift","maj",
}
_SINGLE_KEY_RE = re.compile(r"^[a-z0-9]$")
_DIRECT_KEY_RE = re.compile(
    r"(?:appuie(?:z|s)?\s+sur\s+(?:la\s+touche\s+)?|sur\s+la\s+touche\s+|toi.même\s+sur\s+(?:la\s+touche\s+)?)"
    r"([a-z0-9]+(?:\+[a-z0-9]+)*)",
    re.IGNORECASE
)

def extract_direct_key(text: str) -> str | None:
    m = _DIRECT_KEY_RE.search(text.lower())
    if m:
        key = m.group(1).strip()
        if key in _VALID_KEYS or _SINGLE_KEY_RE.match(key) or (key.startswith("f") and key[1:].isdigit()):
            return key
    return None

def _normalize_kw(s: str) -> str:
    """Supprime accents et tirets pour comparaison floue (éjection ~ ejection)."""
    import unicodedata
    return ''.join(
        c for c in unicodedata.normalize('NFD', s.lower().replace('-', '').replace(' ', ''))
        if unicodedata.category(c) != 'Mn'
    )


def extract_vocal_command(text: str) -> str | None:
    keywords = load_keywords()
    if not keywords:
        return None
    t = text.lower().strip()
    t_norm = _normalize_kw(t)

    # Correspondance directe avec un keyword configuré (accent-insensible)
    # → retourne la clé STOCKÉE (avec accent) pour garantir le lookup
    for kw in keywords:
        if _normalize_kw(kw) == t_norm:
            return kw

    for trigger in sorted(_VOCAL_TRIGGERS, key=len, reverse=True):
        if t.startswith(trigger + " ") or t == trigger:
            keyword = t[len(trigger):].strip()
            keyword = re.sub(r"^(la touche|le bouton|la|le|les)\s+", "", keyword)
            return keyword if keyword else None
    return None

# ── Point d'entrée principal ──────────────────────────────────────────────────
async def ask(user_message: str, history: list, extra_context: str = "",
              sentence_queue=None) -> str:
    _log.info(f"Message reçu: '{user_message}'")

    async def _fp(reply: str) -> str:
        """Finalise un fast-path : historique + TTS queue + retour."""
        history.append({"role": "user",      "content": user_message})
        history.append({"role": "assistant", "content": reply})
        if sentence_queue is not None:
            await sentence_queue.put(reply)
            await sentence_queue.put(None)
        return reply

    # ── Gestion de l'action dangereuse en attente ─────────────────────────
    global _pending_action, _pending_ts
    if _pending_action is not None:
        if _time.time() - _pending_ts > _CONFIRM_TIMEOUT:
            _log.info("Action dangereuse expirée (timeout 15s)")
            _pending_action = None
        else:
            pending_kw = _pending_action["input"].get("keyword", "")
            # Confirmation si : mot de confirmation OU répétition du mot-clé dangereux
            # Normalise les tirets pour "auto-destruction" ~ "autodestruction"
            msg_lower = user_message.lower()
            pending_norm = pending_kw.replace("-", "").replace(" ", "")
            msg_norm = msg_lower.replace("-", "").replace(" ", "")
            confirmed = _is_confirmation(user_message) or (
                bool(pending_norm) and pending_norm in msg_norm
            )
            if confirmed:
                action = _pending_action
                _pending_action = None
                _log.info(f"Confirmation reçue, exécution: {action}")
                result = await _execute_tool(action["name"], action["input"], _force=True)
                reply = f"Exécuté. {result}" if result.startswith("Action '") or result.startswith("Touche ") else result
                history.append({"role": "user", "content": user_message})
                history.append({"role": "assistant", "content": reply})
                if sentence_queue is not None:
                    await sentence_queue.put(reply)
                    await sentence_queue.put(None)
                return reply
            else:
                _log.info("Action dangereuse annulée (pas de confirmation)")
                _pending_action = None

    # Fast-path annulation autodestruction
    msg_clean = user_message.lower().replace("-", " ").strip()
    if any(p in msg_clean for p in ("annule l'autodestruction", "annuler l'autodestruction", "annule autodestruction", "annuler autodestruction", "stop autodestruction", "stoppe l'autodestruction")):
        from core import self_destruct
        self_destruct.cancel()
        reply = "Autodestruction annulée. Systèmes du vaisseau stabilisés."
        return await _fp(reply)

    # Fast-path 1 : commande directe connue (mobiglass, map, inventaire…)
    known_key = extract_known_command(user_message)
    if known_key:
        _log.info(f"Fast-path commande connue: '{user_message}' -> {known_key}")
        try:
            ok = _press_direct(known_key)
            reply = f"Touche {known_key.upper()} appuyée." if ok else f"Erreur: impossible d'appuyer sur la touche {known_key.upper()}."
        except Exception as e:
            reply = f"Erreur: {e}"
            _log.error(f"Fast-path direct: {e}")
        return await _fp(reply)

    # Fast-path 2 : touche directe explicite ("appuie sur F1")
    direct_key = extract_direct_key(user_message)
    if direct_key:
        _log.info(f"Fast-path touche directe: {direct_key}")
        try:
            ok = _press_direct(direct_key)
            reply = f"Touche {direct_key.upper()} appuyée." if ok else f"Erreur: impossible d'appuyer sur la touche {direct_key.upper()}."
        except Exception as e:
            reply = f"Erreur: {e}"
            _log.error(f"Fast-path direct: {e}")
        return await _fp(reply)

    # Fast-path 3 : keyword vocal configuré ("active vision de nuit")
    vocal_kw = extract_vocal_command(user_message)
    if vocal_kw:
        _log.info(f"Fast-path vocal: '{vocal_kw}'")
        if _is_dangerous_keyword(vocal_kw):
            _pending_action = {"name": "trigger_sc_action", "input": {"keyword": vocal_kw}}
            _pending_ts = _time.time()
            _log.warning(f"Action dangereuse (fast-path vocal) mise en attente: {vocal_kw}")
            return await _fp(f"Action dangereuse : {vocal_kw}. Dis 'confirme' pour l'exécuter (15 s).")
        has_key, kw_found, value = check_keyword_binding(vocal_kw)
        if kw_found:
            if not has_key:
                _log.warning(f"Vocal '{vocal_kw}' résolu vers '{value}' mais aucune touche configurée")
                return await _fp(f"Aucune touche configurée pour '{vocal_kw}'. Définis un raccourci dans les paramètres pour que je puisse l'exécuter.")
            action = trigger_by_keyword(vocal_kw)
            if action:
                return await _fp(f"Action '{vocal_kw}' déclenchée.")
            return await _fp(f"Impossible de déclencher '{vocal_kw}'.")
        _log.warning(f"Vocal '{vocal_kw}' non résolu -> IA")

    # Fast-path 4 : message court = keyword direct (sans trigger)
    msg_clean = user_message.lower().strip().rstrip(".")
    if len(msg_clean.split()) <= 5 and not any(w in _QUESTION_WORDS for w in msg_clean.split()):
        if _is_dangerous_keyword(msg_clean):
            _pending_action = {"name": "trigger_sc_action", "input": {"keyword": msg_clean}}
            _pending_ts = _time.time()
            _log.warning(f"Action dangereuse (fast-path court) mise en attente: {msg_clean}")
            return await _fp(f"Action dangereuse : {msg_clean}. Dis 'confirme' pour l'exécuter (15 s).")
        has_key, kw_found, value = check_keyword_binding(msg_clean)
        if kw_found:
            if not has_key:
                _log.warning(f"Keyword direct '{msg_clean}' résolu vers '{value}' mais aucune touche configurée")
                return await _fp(f"Aucune touche configurée pour '{msg_clean}'. Définis un raccourci dans les paramètres pour que je puisse l'exécuter.")
            action = trigger_by_keyword(msg_clean)
            if action:
                _log.info(f"Fast-path keyword direct: '{msg_clean}' -> {action}")
                return await _fp(f"Action '{msg_clean}' déclenchée.")
            return await _fp(f"Impossible de déclencher '{msg_clean}'.")

    # Fast-path 5 : envoi de message in-game
    chat_msg = extract_chat_command(user_message)
    if chat_msg:
        await asyncio.to_thread(send_chat_message, chat_msg)
        return await _fp(f"Message envoyé en chat : {chat_msg}")

    # ── Appel IA avec tool use ────────────────────────────────────────────────
    # Offres gratuites : historique court pour tenir dans le quota par minute
    messages_api = history[-8:] if providers.current().light else history.copy()
    content = user_message if not extra_context else f"{user_message}\n{extra_context}"
    messages_api.append({"role": "user", "content": content})

    # Capture de la boucle event pour les callbacks thread-safe (streaming)
    loop = asyncio.get_running_loop() if sentence_queue is not None else None

    reply = ""
    try:
        _sys_blocks  = build_system_blocks()
        _cached_tools = _tools_with_cache()
        _model = llm.chat_model()
        client = llm.client()

        for turn in range(5):  # max 5 tours tool use

            # ── Streaming (dernier tour ou tour sans tool) ────────────────
            if sentence_queue is not None:
                final_ref: list = [None]

                def _run_stream():
                    buf = ""
                    with client.messages.stream(
                        model=_model, max_tokens=300, system=_sys_blocks,
                        messages=messages_api, tools=_cached_tools,
                    ) as stream:
                        for chunk in stream.text_stream:
                            buf += chunk
                            sentences, buf = _flush_sentences(buf)
                            for s in sentences:
                                s_clean = s.strip()
                                if s_clean:
                                    if turn == 0 and ("action '" in s_clean.lower() or "d'action déclenchée" in s_clean.lower()):
                                        _log.warning(f"Hallucination stream filtrée: {s_clean}")
                                        s_clean = "Aucune touche configurée pour cette action. Définis un raccourci dans les paramètres."
                                    loop.call_soon_threadsafe(
                                        sentence_queue.put_nowait, s_clean
                                    )
                        if buf.strip():
                            b_clean = buf.strip()
                            if turn == 0 and ("action '" in b_clean.lower() or "d'action déclenchée" in b_clean.lower()):
                                _log.warning(f"Hallucination stream filtrée (buf): {b_clean}")
                                b_clean = "Aucune touche configurée pour cette action. Définis un raccourci dans les paramètres."
                            loop.call_soon_threadsafe(
                                sentence_queue.put_nowait, b_clean
                            )
                        final_ref[0] = stream.get_final_message()

                await asyncio.to_thread(_run_stream)
                final = final_ref[0]
                llm.record_stream_usage("chat", _model, final)
                cache_read = getattr(final.usage, "cache_read_input_tokens", 0) or 0
                _log.debug(f"Tour {turn+1} stream: stop={final.stop_reason} cache_hit={cache_read}")

                if final.stop_reason == "end_turn":
                    texts = [b.text for b in final.content if hasattr(b, "text")]
                    reply = strip_markdown(" ".join(texts))
                    if turn == 0 and ("action '" in reply.lower() or "d'action déclenchée" in reply.lower()):
                        reply = "Aucune touche configurée pour cette action. Définis un raccourci dans les paramètres."
                    await sentence_queue.put(None)  # sentinel fin
                    break

                if final.stop_reason == "tool_use":
                    messages_api.append({"role": "assistant", "content": final.content})
                    tool_results = []
                    for block in final.content:
                        if block.type == "tool_use":
                            try:
                                result = await _execute_tool(block.name, block.input)
                            except Exception as tool_err:
                                result = f"Erreur outil {block.name}: {tool_err}"
                                _log.error(f"Tool {block.name}: {tool_err}", exc_info=True)
                            _log.info(f"Tool {block.name} -> {result[:120]}")
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": block.id,
                                "content": result,
                            })
                    messages_api.append({"role": "user", "content": tool_results})
                    continue

                texts = [b.text for b in final.content if hasattr(b, "text")]
                reply = strip_markdown(" ".join(texts)) if texts else ""
                if turn == 0 and ("action '" in reply.lower() or "d'action déclenchée" in reply.lower()):
                    reply = "Aucune touche configurée pour cette action. Définis un raccourci dans les paramètres."
                await sentence_queue.put(None)
                break

            # ── Fallback classique (create) ───────────────────────────────
            else:
                response = await asyncio.to_thread(
                    lambda: llm.messages(
                        "chat",
                        model=_model, max_tokens=300, system=_sys_blocks,
                        messages=messages_api, tools=_cached_tools,
                    )
                )
                cache_read = getattr(response.usage, "cache_read_input_tokens", 0) or 0
                _log.debug(f"Tour {turn+1}: stop={response.stop_reason} cache_hit={cache_read}")

                if response.stop_reason == "max_tokens":
                    _log.warning("Réponse tronquée (max_tokens)")

                if response.stop_reason == "end_turn":
                    texts = [b.text for b in response.content if hasattr(b, "text")]
                    reply = strip_markdown(" ".join(texts))
                    if turn == 0 and ("action '" in reply.lower() or "d'action déclenchée" in reply.lower()):
                        reply = "Aucune touche configurée pour cette action. Définis un raccourci dans les paramètres."
                    break

                if response.stop_reason == "tool_use":
                    messages_api.append({"role": "assistant", "content": response.content})
                    tool_results = []
                    for block in response.content:
                        if block.type == "tool_use":
                            try:
                                result = await _execute_tool(block.name, block.input)
                            except Exception as tool_err:
                                result = f"Erreur outil {block.name}: {tool_err}"
                                _log.error(f"Tool {block.name}: {tool_err}", exc_info=True)
                            _log.info(f"Tool {block.name} -> {result[:120]}")
                            tool_results.append({
                                "type": "tool_result",
                                "tool_use_id": block.id,
                                "content": result,
                            })
                    messages_api.append({"role": "user", "content": tool_results})
                    continue

                texts = [b.text for b in response.content if hasattr(b, "text")]
                reply = strip_markdown(" ".join(texts)) if texts else ""
                break

        else:
            reply = "Désolé, je n'ai pas pu traiter ta demande."
            if sentence_queue is not None:
                await sentence_queue.put(reply)
                await sentence_queue.put(None)

    except Exception as api_err:
        _log.error(f"Erreur API: {type(api_err).__name__}: {api_err}", exc_info=True)
        reply = getattr(api_err, "user_message", "")
        if not reply and getattr(api_err, "status_code", None) in (401, 403):
            reply = "Clé refusée par le service d'IA. Vérifie-la dans les Paramètres."
        reply = reply or f"Erreur API: {type(api_err).__name__}. Vérifie aria.log."
        if sentence_queue is not None:
            await sentence_queue.put(reply)
            await sentence_queue.put(None)

    history.append({"role": "user", "content": user_message})
    history.append({"role": "assistant", "content": reply})
    if len(history) > 20:
        history[:] = history[-20:]

    return reply
