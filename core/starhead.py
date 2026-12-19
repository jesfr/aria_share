"""
Client MCP StarHead (Wingman AI) -- donnees Star Citizen en ligne (session AR).

Serveur public, sans cle : https://wingman-ai-mcp-servers.wingman-ai.workers.dev/starhead/mcp
Transport MCP "Streamable HTTP" : POST JSON-RPC, reponse en JSON ou en SSE
(`data: {...}`), session portee par l'en-tete `mcp-session-id`.

Client minimal ecrit a la main (httpx, deja une dependance) plutot que le SDK
`mcp` : 3 methodes utiles (initialize, tools/list, tools/call), pas de
dependance lourde de plus.

Choix d'integration (cf. RECOMMANDATIONS_API.md §4) :
- Cote client (ARIA appelle StarHead dans core/ai.py::_execute_tool), pas le
  connecteur MCP de l'API Anthropic : garde le local-first, la comptabilite
  et le controle du resultat.
- Les 17 outils sont decrits dans CATALOG ; l'utilisateur choisit lesquels
  sont donnes a Claude (Parametres -> Integrations -> Choisir…,
  config.json::starhead_tools), 14 par defaut (DEFAULT_TOOLS).
- Les schemas sont figes dans core/starhead_tools.json (regeneres par
  `python -m core.starhead --refresh`) : aucun appel reseau au demarrage, et
  une liste d'outils stable = prompt caching efficace.
- Serveur tiers gratuit, sans garantie : timeout court, toute erreur est
  renvoyee a Claude comme texte ("StarHead indisponible…") pour qu'il se
  rabatte sur les outils locaux.
"""
import asyncio
import json
import logging
import time
from pathlib import Path

import httpx

_log = logging.getLogger("starhead")

URL = "https://wingman-ai-mcp-servers.wingman-ai.workers.dev/starhead/mcp"
PROTOCOL_VERSION = "2025-06-18"
TIMEOUT_S = 8.0          # sc_trade_route peut calculer plusieurs routes
MAX_RESULT_CHARS = 3500  # le JSON detaille (ex. sc_ship_info) peut etre long
TOOLS_FILE = Path(__file__).parent / "starhead_tools.json"

# Catalogue des 17 outils du serveur (ordre d'affichage dans Parametres).
# `default` = active tant que l'utilisateur n'a rien choisi (config.json::
# starhead_tools absent). Les non-recommandes font doublon avec un outil local
# ou avec un autre outil StarHead (plus d'outils = Claude hesite davantage).
CATALOG = [
    # -- Vaisseaux
    {"name": "sc_ship_info", "group": "Vaisseaux", "default": True,
     "title": "Fiche d'un vaisseau",
     "desc": "Rôle, équipage, cargo, vitesses, boucliers, coque, DPS, portée quantique, signatures et prix en jeu."},
    {"name": "sc_ship_loadout", "group": "Vaisseaux", "default": True,
     "title": "Équipement d'origine",
     "desc": "Armes, missiles, boucliers, générateurs, refroidisseurs, moteur quantique et outils de minage montés d'usine."},
    {"name": "sc_compare_ships", "group": "Vaisseaux", "default": True,
     "title": "Comparer des vaisseaux",
     "desc": "Met 2 à 4 vaisseaux côte à côte (cargo, vitesse, boucliers, puissance de feu…) et désigne le gagnant par critère."},
    {"name": "sc_find_ships", "group": "Vaisseaux", "default": True,
     "title": "Chercher et classer des vaisseaux",
     "desc": "Filtre par rôle, constructeur, taille, cargo ou équipage, puis trie par statistique (« plus gros cargo en solo »)."},
    # -- Composants et équipement
    {"name": "sc_find_components", "group": "Composants et équipement", "default": True,
     "title": "Meilleurs composants",
     "desc": "Classe armes, boucliers, générateurs, refroidisseurs, moteurs quantiques par taille, classe ou grade, ou ceux compatibles avec un vaisseau."},
    {"name": "sc_loadout_calc", "group": "Composants et équipement", "default": True,
     "title": "Simulateur d'équipement",
     "desc": "Change des composants d'un vaisseau et calcule l'effet sur DPS, boucliers, énergie, refroidissement, signatures et portée quantique."},
    {"name": "sc_fps_item_info", "group": "Composants et équipement", "default": True,
     "title": "Équipement FPS",
     "desc": "Armes personnelles, armures, casques, sacs, accessoires et outils : cadence, portée, protection, température, prix. Absent des données locales."},
    {"name": "sc_component_info", "group": "Composants et équipement", "default": False,
     "title": "Fiche d'un composant de vaisseau",
     "desc": "Statistiques complètes et lieux d'achat d'une arme, d'un bouclier, d'un générateur, d'un moteur quantique…",
     "note": "Doublon de la recherche locale (plus rapide, sans réseau)."},
    # -- Commerce
    {"name": "sc_trade_route", "group": "Commerce", "default": True,
     "title": "Routes commerciales",
     "desc": "Les trajets les plus rentables selon ton vaisseau (grille cargo réelle), ton budget et ton point de départ."},
    {"name": "sc_commodity_prices", "group": "Commerce", "default": True,
     "title": "Prix d'une commodité",
     "desc": "Où acheter le moins cher et vendre le plus cher une marchandise ou un minerai, par SCU, avec l'âge des prix."},
    {"name": "sc_find_commodities", "group": "Commerce", "default": True,
     "title": "Commodités les plus rentables",
     "desc": "Classe toutes les marchandises par marge, retour sur investissement ou prix, par type et par zone."},
    {"name": "sc_where_to_buy", "group": "Commerce", "default": True,
     "title": "Où acheter",
     "desc": "Quelles boutiques vendent un vaisseau, un composant ou un équipement FPS, et à quel prix en aUEC."},
    {"name": "sc_shop_inventory", "group": "Commerce", "default": False,
     "title": "Inventaire d'une boutique",
     "desc": "Tout ce qu'un terminal ou une boutique achète et vend, avec les prix, pour un lieu donné.",
     "note": "Recoupe « Prix d'une commodité » et « Où acheter »."},
    # -- Exploration et fabrication
    {"name": "sc_mining", "group": "Exploration et fabrication", "default": True,
     "title": "Minage",
     "desc": "Meilleurs lieux pour un minerai, ou types de roches d'un lieu : probabilité, signature radar, rareté, difficulté."},
    {"name": "sc_location_info", "group": "Exploration et fabrication", "default": True,
     "title": "Lieux",
     "desc": "Ville, station, avant-poste, planète ou système : zone armistice, pads d'atterrissage, boutiques, lunes, points de saut."},
    {"name": "sc_crafting", "group": "Exploration et fabrication", "default": True,
     "title": "Fabrication (crafting)",
     "desc": "Matériaux d'un plan de fabrication, effet de leur qualité, retour au démontage, contrats qui donnent le plan."},
    # -- Recherche
    {"name": "sc_search", "group": "Recherche", "default": False,
     "title": "Recherche de nom",
     "desc": "Retrouve un vaisseau, composant, commodité, lieu ou objet malgré une faute de frappe ou de transcription vocale.",
     "note": "Les autres outils tolèrent déjà les noms approximatifs."},
]
ALL_TOOLS = tuple(t["name"] for t in CATALOG)
DEFAULT_TOOLS = tuple(t["name"] for t in CATALOG if t["default"])

_session_id: str | None = None
_req_id = 0
# Pas d'asyncio.Lock au niveau module : il se lie a une event loop des la
# premiere contention, or ARIA cree une loop par question (asyncio.run dans
# WorkerThread) -- verifie : apres une contention, un appel concurrent dans une
# AUTRE loop leve "bound to a different event loop". Sans verrou, le pire cas
# est deux initialize concurrents (sans consequence).


class StarHeadError(Exception):
    pass


def _headers() -> dict:
    h = {"Content-Type": "application/json",
         "Accept": "application/json, text/event-stream",
         "mcp-protocol-version": PROTOCOL_VERSION}
    if _session_id:
        h["mcp-session-id"] = _session_id
    return h


def _parse_body(resp: httpx.Response) -> dict | None:
    """Reponse JSON directe ou flux SSE : retourne le premier message JSON-RPC."""
    text = resp.text
    if "text/event-stream" in resp.headers.get("content-type", ""):
        for line in text.splitlines():
            if line.startswith("data:"):
                payload = line[5:].strip()
                if payload:
                    return json.loads(payload)
        return None
    return json.loads(text) if text.strip() else None


async def _rpc(client: httpx.AsyncClient, method: str, params: dict | None = None,
               notify: bool = False) -> dict | None:
    global _req_id
    body = {"jsonrpc": "2.0", "method": method}
    if params is not None:
        body["params"] = params
    if not notify:
        _req_id += 1
        body["id"] = _req_id
    resp = await client.post(URL, headers=_headers(), json=body)
    if notify:
        return None
    msg = _parse_body(resp)
    if msg is None:
        raise StarHeadError(f"{method}: reponse vide (HTTP {resp.status_code})")
    if "error" in msg:
        raise StarHeadError(f"{method}: {msg['error'].get('message', msg['error'])}")
    return msg.get("result")


async def _initialize(client: httpx.AsyncClient):
    global _session_id
    _session_id = None
    body = {"jsonrpc": "2.0", "id": 0, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "ARIA", "version": "1.0"}}}
    resp = await client.post(URL, headers=_headers(), json=body)
    msg = _parse_body(resp)
    if not msg or "error" in msg:
        raise StarHeadError(f"initialize: {msg and msg.get('error')}")
    _session_id = resp.headers.get("mcp-session-id")
    await _rpc(client, "notifications/initialized", notify=True)


async def _call(method: str, params: dict | None = None) -> dict:
    """Appel avec session : initialise au besoin, reinitialise une fois si la
    session a expire cote serveur ("Session not found")."""
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        if not _session_id:
            await _initialize(client)
        try:
            return await _rpc(client, method, params)
        except StarHeadError as e:
            if "session" not in str(e).lower():
                raise
            _log.info("Session StarHead expiree, reinitialisation")
            await _initialize(client)
            return await _rpc(client, method, params)


def _compact(text: str) -> str:
    """Le serveur renvoie un JSON {"tts": phrase courte, ...details}. On garde le
    JSON (Claude y puise les chiffres) mais compacte et borne en taille."""
    try:
        data = json.loads(text)
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except (ValueError, TypeError):
        pass
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + "…(tronqué)"
    return text


async def call_tool(name: str, arguments: dict) -> str:
    """Execute un outil StarHead et retourne un texte pour Claude. Ne leve jamais."""
    t0 = time.perf_counter()
    try:
        result = await _call("tools/call", {"name": name, "arguments": arguments or {}})
        parts = [c.get("text", "") for c in (result or {}).get("content", []) if c.get("type") == "text"]
        text = "\n".join(p for p in parts if p) or "(réponse vide)"
        if (result or {}).get("isError"):
            text = f"StarHead a renvoyé une erreur : {text}"
        _log.info(f"StarHead {name} OK en {time.perf_counter() - t0:.2f}s ({len(text)} car.)")
        return (f"[Source : StarHead, en anglais — réponds en français]\n{_compact(text)}")
    except Exception as e:   # reseau, JSON, serveur... : jamais d'exception vers la boucle d'outils
        _log.warning(f"StarHead {name} indisponible ({type(e).__name__}: {e}) "
                     f"apres {time.perf_counter() - t0:.2f}s")
        return (f"StarHead indisponible ({type(e).__name__}). Utilise les outils locaux "
                "(search_vehicle, search_item, get_trade_routes) ou dis que l'info est indisponible.")


def enabled_names(cfg: dict) -> tuple:
    """Outils choisis par l'utilisateur (ordre du catalogue) ; defaut si jamais choisi."""
    chosen = cfg.get("starhead_tools")
    if chosen is None:
        return DEFAULT_TOOLS
    return tuple(n for n in ALL_TOOLS if n in set(chosen))


def load_tools(enabled=None) -> list[dict]:
    """Definitions d'outils au format Anthropic (name/description/input_schema),
    lues depuis le fichier fige, filtrees sur `enabled` (defaut : DEFAULT_TOOLS),
    dans l'ordre du catalogue. [] si le fichier est absent ou illisible."""
    enabled = set(DEFAULT_TOOLS if enabled is None else enabled)
    try:
        raw = {t["name"]: t for t in json.loads(TOOLS_FILE.read_text(encoding="utf-8"))}
    except (OSError, ValueError, KeyError, TypeError) as e:
        _log.warning(f"starhead_tools.json illisible : {e}")
        return []
    return [{"name": n,
             "description": "[StarHead — données en ligne] " + raw[n]["description"],
             "input_schema": raw[n]["input_schema"]}
            for n in ALL_TOOLS if n in enabled and n in raw]


def is_starhead_tool(name: str) -> bool:
    return name in ALL_TOOLS


async def fetch_tool_definitions() -> list[dict]:
    """tools/list du serveur, au format Anthropic, restreint au catalogue."""
    result = await _call("tools/list")
    return [{"name": t["name"], "description": t.get("description", ""),
             "input_schema": t.get("inputSchema", {"type": "object", "properties": {}})}
            for t in result.get("tools", []) if t["name"] in ALL_TOOLS]


if __name__ == "__main__":
    # python -m core.starhead --refresh : regenere core/starhead_tools.json
    import sys
    if "--refresh" in sys.argv:
        tools = asyncio.run(fetch_tool_definitions())
        missing = set(ALL_TOOLS) - {t["name"] for t in tools}
        TOOLS_FILE.write_text(json.dumps(tools, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"{len(tools)} outils ecrits dans {TOOLS_FILE}" + (f" — ABSENTS : {missing}" if missing else ""))
