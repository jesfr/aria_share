"""
Game.log tail-follow — conscience situationnelle en temps réel.
Lit le Game.log de Star Citizen et maintient un état du joueur (position,
juridiction, vaisseau, contrats/objectif, blessures, destructions, sauts
quantiques) sans aucun appel API.
"""
import re
import os
import time
import threading
from datetime import datetime, timezone
from core.logger import log

_log = log("gamelog_watcher")

# ── Regex parsing ──────────────────────────────────────────────────────────────

# Format de ligne SC : <2026-03-07T06:10:45.638Z> [Notice] message
_RE_LINE = re.compile(
    r"^<(?P<ts>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z)>"
    r"\s+(?:\[(?P<lvl>[^\]]+)\])?\s*(?P<msg>.*)$"
)

# Login : nickname="Pilote" playerGEID=100000000001
_RE_LOGIN = re.compile(r'nickname="(?P<name>[^"]+)"\s+playerGEID=(?P<geid>\d+)')

# Mort/kill SC 4.x : CActor::Kill: 'victim' [GEID xxx] killed by 'killer' [GEID yyy]
_RE_KILL = re.compile(
    r"CActor::Kill:\s+'(?P<victim>[^']+)'\s+\[GEID\s+(?P<victim_geid>\d+)[^\]]*\]"
    r"\s+killed by\s+'(?P<killer>[^']+)'\s+\[GEID\s+(?P<killer_geid>\d+)[^\]]*\]"
    r"(?:\s+using\s+'(?P<weapon>[^']+)')?"
    r"(?:\s+with damage type\s+'(?P<dtype>[^']+)')?"
)

# Position lisible au calcul d'une route QT (SC 4.8) :
# "Projected Start Location is PYR2 L4 for route to destination pyro2"
# "Projected Start Location is Cellin for route to destination rs_ext_cru-leo1"
# (loc libre jusqu'a " for route" ; dest peut contenir des tirets)
_RE_QT_ROUTE = re.compile(
    r"Projected Start Location is\s+(?P<loc>\S.*?)"
    r"\s+for route to destination\s+(?P<dest>[\w\-]+)"
)

# Sélection destination QT : "Player has selected point rs_ext_cru-leo1 as their destination"
_RE_QT_DEST = re.compile(
    r"Player has selected point\s+(?P<dest>[\w\-]+)\s+as their destination"
)

# Arrivée QT : "Quantum Drive Arrived - Arrived at Final Destination"
_RE_QT_ARRIVED = re.compile(
    r"Quantum Drive Arrived|OnQuantumDriveArrived",
    re.IGNORECASE
)

# Nom du vaisseau (apparaît dans les events QT/navigation) : ex ANVL_Lightning_F8C_649406994253
_RE_SHIP = re.compile(r"\b(?P<ship>[A-Z]{2,6}_[A-Za-z][A-Za-z0-9_]+)_\d{6,}\b")

# Vaisseau du joueur via les lignes ItemNavigation cote client. Seules ces
# fonctions concernent NOTRE vaisseau (verifie sur un vrai log : 445 lignes
# "Failed to get starmap route data!", toujours le vaisseau pilote).
# "Local Route Guard - Server Rerouted" (CSCItemNavigation::PostInitialize)
# liste au contraire les vaisseaux des AUTRES joueurs -> exclu.
_RE_OWN_NAV = re.compile(
    r"NOT AUTH \|\s*(?P<ship>[A-Z]{2,6}_[A-Za-z][A-Za-z0-9_]+?)_(?P<id>\d{6,})\[\d+\]"
    r"\|CSCItemNavigation::(?P<fn>GetStarmapRouteSegmentData|OnPlayerSelectedQuantumTarget"
    r"|OnPlayerRequestFuelToQuantumTarget|CalculateRoute)\b"
)

# Type de zone (zone de sécurité / non gouvernée)
_RE_ZONE_TYPE = re.compile(
    r"(?:Entering|Entered)\s+(?P<zone_type>Armistice Zone|Ungoverned Jurisdiction)",
    re.IGNORECASE
)
_RE_ZONE_LEAVE = re.compile(r"Leaving Armistice Zone", re.IGNORECASE)

# Juridiction : "Entered UEE Jurisdiction", "Entered Rough & Ready Jurisdiction"
_RE_JURISDICTION = re.compile(r"Entered\s+(?P<j>[^:\"]+?)\s+Jurisdiction")

# Notification HUD (source fiable des evenements de gameplay). Seule la ligne
# "SHUDEvent_OnNotification ... Added notification" compte : chaque
# notification est ensuite re-loggee 3 fois par "UpdateNotificationItem"
# (Next / StartFade / Remove), ignorees en tete de _process_line.
_RE_NOTIF = re.compile(r"<SHUDEvent_OnNotification>\s+Added notification\s+\"(?P<text>[^\"\r\n]*)")

_RE_CONTRACT = re.compile(
    r"^Contract (?P<kind>Accepted|Complete|Completed|Failed|Abandoned|Withdrawn):\s*(?P<name>.*)$"
)
# Identifiant de mission porte par la ligne de notification : "MissionId: [uuid]"
_RE_MISSION_ID = re.compile(r"MissionId: \[(?P<id>[0-9a-f]{8}-[0-9a-f-]{27})\]")
# Fin de mission cote serveur : terminee (MissionEnded) ou quittee/abandonnee
# (PlayerLeft -- vu sur un vrai log pour un contrat accepte jamais termine).
_RE_MISSION_END = re.compile(
    r"<(?P<kind>MissionEnded|PlayerLeft)>\s+Received \w+ push message for:\s+"
    r"mission_id (?P<id>[0-9a-f]{8}-[0-9a-f-]{27})(?:\s+-\s+mission_state (?P<state>\w+))?"
)
_RE_OBJ_NEW  = re.compile(r"^New Objective:\s*(?P<obj>.+)$")
_RE_OBJ_DONE = re.compile(r"^Objective Complete:\s*(?P<obj>.+)$")
_RE_FINED    = re.compile(r"^Fined\s+(?P<amount>[\d,]+)\s*a?UEC", re.IGNORECASE)
_RE_AWARDED  = re.compile(r"^Awarded\s+(?P<amount>[\d,]+)\s*a?UEC", re.IGNORECASE)
_RE_BLUEPRINT = re.compile(r"^Received Blueprint:\s*(?P<name>.+)$")
_RE_INJURY   = re.compile(
    r"^(?P<severity>\w+) Injury Detected - (?P<part>.+?) - Tier (?P<tier>\d)"
)
_RE_DOWNED   = re.compile(r"Local Emergency Services Are En Route", re.IGNORECASE)
# Entree/sortie vaisseau : "You have joined channel 'Anvil F8C Lightning : Pilote'."
_RE_SHIP_JOIN  = re.compile(r"^You have joined channel '(?P<ship>.+?) : (?P<owner>[^']+)'")
_RE_SHIP_LEAVE = re.compile(r"^You have left the channel '(?P<ship>.+?) : (?P<owner>[^']+)'")

# Sortie instantanée du siège pilote (SC 4.x, zéro latence dès que le joueur se lève) :
# <Vehicle Control Flow> CVehicleMovementBase::ClearDriver: Local client node [100000000002] releasing control token for 'AEGS_Gladius_Valiant_845109219585' ...
_RE_CLEAR_DRIVER = re.compile(
    r"CVehicleMovementBase::ClearDriver:.*?releasing control token for\s+'(?P<ship>[^']+)'"
)

# Actions au sol / en station (consoles ASOP, inventaire) confirmant que le joueur est à pied :
_RE_ASOP_GROUND = re.compile(
    r"<OnRequestFetchVehicles>|<VehicleListQuery> Fetching vehicle list|<Update Inventory Location> Player \[.*?\] is changing location",
    re.IGNORECASE
)

# Destruction de vaisseau :
# <FatalCollision> Fatal Collision occured for vehicle ANVL_Lightning_F8C_625385544700
#   [Part: body, Pos: ..., Zone: OOC_Stanton_2c_Yela, PlayerPilot: 1] after hitting ...
#   Relative Vel: x: -336.86, y: -18.90, z: -11.48, ...
_RE_FATAL_COLLISION = re.compile(
    r"<FatalCollision>.*?for vehicle\s+(?P<veh>[A-Za-z0-9_]+?)_(?P<id>\d{6,})\s*\["
    r"[^\]]*?Zone:\s*(?P<zone>[^,\]]+),\s*PlayerPilot:\s*(?P<pilot>\d)"
)
_RE_REL_VEL = re.compile(
    r"Relative Vel: x: (?P<x>-?[\d.]+), y: (?P<y>-?[\d.]+), z: (?P<z>-?[\d.]+)"
)

# NB : les lignes "CSCActorCorpseUtils::PopulateItemPortForItemRecoveryEntitlement"
# NE SONT PAS un signal de mort fiable -- vues aussi hors de toute mort
# (gestion d'inventaire au hangar, vrai log du 28/03). Non utilisees.
# NB 2 : aucune ligne "debut de saut" n'existe dans les logs 4.x ; "Player
# Selected Quantum Target" n'est qu'une selection (22 selections pour 17
# arrivees) -> ne doit PAS passer in_quantum a True (couperait les alertes SCM).


# ── État module-level ──────────────────────────────────────────────────────────

_state: dict = {
    "player_name": None,
    "player_geid": None,
    "current_location": None,   # dernière position lisible (depuis calcul route QT)
    "qt_destination": None,      # destination QT en cours
    "current_ship": None,        # vaisseau courant (forme classe, ex. ANVL_Lightning_F8C)
    "current_ship_id": None,     # ID d'instance (filtre des destructions)
    "zone_type": None,           # "Armistice" | "Ungoverned" | None
    "last_death": None,       # {"killer", "weapon", "damage_type", "timestamp"}
    "last_kill": None,        # {"victim", "weapon", "damage_type", "timestamp"}
    "session_start": None,
    "deaths": 0,
    "kills": 0,
    "zones_visited": [],
    "quantum_jumps": 0,
    "missions_started": 0,
    "missions_completed": 0,
    "missions_failed": 0,
    "missions_abandoned": 0,
    "active_contracts": [],      # noms des contrats acceptes non termines
    "current_objective": None,
    "jurisdiction": None,        # "UEE" | "Crusader Industries" | "Ungoverned" ...
    "ship_display_name": None,   # "Anvil F8C Lightning" (canal vaisseau)
    "in_ship": False,
    "ships_destroyed": 0,
    "last_ship_destroyed": None, # {"ship", "zone", "speed", "timestamp"}
    "downed": 0,                 # "Local Emergency Services Are En Route"
    "last_injury": None,         # {"severity", "part", "tier", "timestamp"}
    "fines_total": 0,
    "rewards_total": 0,
    "log_path": None,
    "in_quantum": False,   # session AG : True entre le depart et l'arrivee QT
}

_lock = threading.Lock()
_callback = None   # callable(event_type: str, data: dict)
_thread: threading.Thread | None = None
_running = False

# Filet de securite (session AG) : aucune ligne de fin-de-saut-annulee n'a ete
# identifiee dans un vrai Game.log — si l'arrivee n'arrive jamais (saut
# interrompu/annule), in_quantum ne doit pas rester bloque a True pour le
# reste de la session.
_QUANTUM_TIMEOUT_S = 900.0   # 15 min
_quantum_started_ts: float | None = None

# MissionId -> nom du contrat accepte (retrait sur MissionEnded/PlayerLeft)
_contract_ids: dict[str, str] = {}


# ── Helpers ────────────────────────────────────────────────────────────────────

def _upd(key, value):
    with _lock:
        _state[key] = value


def _process_line(msg: str, ts: str):
    """Analyse un message parsé et met à jour l'état."""
    global _quantum_started_ts

    # Echo d'une notification deja traitee (Next / StartFade / Remove) : jamais
    # un nouvel evenement. Sans ce filtre, un "Entering Armistice Zone" en
    # cours de disparition pouvait ecraser un "Leaving" plus recent.
    if "<UpdateNotificationItem>" in msg:
        return

    # ── Login ──
    m = _RE_LOGIN.search(msg)
    if m:
        name, geid = m.group("name"), m.group("geid")
        with _lock:
            changed = (_state["player_name"], _state["player_geid"]) != (name, geid)
            _state["player_name"] = name
            _state["player_geid"] = geid
            if _state["session_start"] is None:
                _state["session_start"] = ts
        # La ligne revient a chaque (re)connexion de canal : logger au changement
        if changed:
            _log.info(f"GameLog: joueur -> {name} (GEID {geid})")
        return

    # ── Vaisseau pilote (lignes ItemNavigation client) ── pas de return :
    # les lignes de selection/route QT sont aussi traitees plus bas.
    m = _RE_OWN_NAV.search(msg)
    if m:
        _set_ship(m.group("ship"), m.group("id"))

    # ── Sortie instantanée du siège pilote (libération du token de contrôle) ──
    m = _RE_CLEAR_DRIVER.search(msg)
    if m:
        ship = m.group("ship")
        with _lock:
            _state["in_ship"] = False
        _log.info(f"GameLog: sortie du siège pilote ({ship})")
        _emit("seat_exited", {"ship": ship, "timestamp": ts})
        return

    # ── Présence au sol confirmée (terminal ASOP, inventaire de station) ──
    if _RE_ASOP_GROUND.search(msg):
        with _lock:
            if _state["in_ship"]:
                _state["in_ship"] = False
                _state["in_quantum"] = False
                _log.info("GameLog: interaction au sol / ASOP -> sortie vaisseau (in_ship=False)")

    # ── Mort / kill (CActor::Kill) ──
    m = _RE_KILL.search(msg)
    if m:
        victim      = m.group("victim")
        killer      = m.group("killer")
        weapon      = m.group("weapon") or "inconnu"
        dtype       = m.group("dtype")  or "inconnu"
        victim_geid = m.group("victim_geid")
        killer_geid = m.group("killer_geid")
        with _lock:
            pname = _state["player_name"]
            pgeid = _state["player_geid"]

        def _match(n, g):
            return (pgeid and g == pgeid) or (pname and n.lower() == pname.lower())

        if _match(victim, victim_geid):
            death = {"killer": killer, "weapon": weapon, "damage_type": dtype, "timestamp": ts}
            with _lock:
                _state["last_death"] = death
                _state["deaths"] += 1
                _state["in_ship"] = False
                _state["in_quantum"] = False
            _log.info(f"GameLog: mort -> tue par {killer} ({weapon}/{dtype})")
            if _callback:
                _callback("death", death)
        elif _match(killer, killer_geid):
            kill = {"victim": victim, "weapon": weapon, "damage_type": dtype, "timestamp": ts}
            with _lock:
                _state["last_kill"] = kill
                _state["kills"] += 1
            _log.info(f"GameLog: kill -> {victim} tue ({weapon}/{dtype})")
            if _callback:
                _callback("kill", kill)
        return

    # ── Position lisible via calcul route QT (SC 4.8) — marque aussi le DEBUT du saut ──
    # "Projected Start Location is PYR2 L4 for route to destination pyro2"
    m = _RE_QT_ROUTE.search(msg)
    if m:
        loc  = m.group("loc").strip()
        dest = m.group("dest").strip()
        with _lock:
            prev = _state["current_location"]
            _state["current_location"] = loc
            _state["qt_destination"]   = dest
            was_in_quantum = _state["in_quantum"]
            _state["in_quantum"] = True
            if loc not in _state["zones_visited"]:
                _state["zones_visited"].append(loc)
        _quantum_started_ts = time.time()
        if loc != (prev or ""):
            _log.info(f"GameLog: position -> {loc} (vers {dest})")
        if not was_in_quantum:
            _log.info("GameLog: saut quantique demarre")
        ms = _RE_SHIP.search(msg)
        if ms:
            with _lock:
                _state["current_ship"] = ms.group("ship")
        return

    # ── Sélection destination QT ──
    m = _RE_QT_DEST.search(msg)
    if m:
        dest = m.group("dest")
        with _lock:
            _state["qt_destination"] = dest
        _log.info(f"GameLog: destination QT -> {dest}")
        ms = _RE_SHIP.search(msg)
        if ms:
            with _lock:
                _state["current_ship"] = ms.group("ship")
        return

    # ── Arrivée QT : destination -> position courante ──
    if _RE_QT_ARRIVED.search(msg):
        # Cette ligne peut concerner un AUTRE vaisseau visible en reseau (meme
        # forme de message que "Local Route Guard - Server Rerouted", qui liste
        # des vaisseaux tiers) -- si un nom de vaisseau est present et differe
        # du notre, ce n'est pas notre arrivee : on ignore (ne pas compter le
        # saut ni sortir de in_quantum a la place du joueur).
        ms = _RE_SHIP.search(msg)
        with _lock:
            my_ship = _state["current_ship"]
        if ms and my_ship and ms.group("ship") != my_ship:
            return
        with _lock:
            dest = _state["qt_destination"]
            prev = _state["current_location"]
            if dest:
                _state["current_location"] = dest
                if dest not in _state["zones_visited"]:
                    _state["zones_visited"].append(dest)
            _state["quantum_jumps"] += 1
            n = _state["quantum_jumps"]
            _state["in_quantum"] = False
        _quantum_started_ts = None
        if dest and dest != (prev or ""):
            _log.info(f"GameLog: arrivee QT -> {dest} (saut #{n})")
        else:
            _log.info(f"GameLog: arrivee QT (saut #{n})")
        return

    # ── Destruction de vaisseau ──
    m = _RE_FATAL_COLLISION.search(msg)
    if m:
        _handle_fatal_collision(m, msg, ts)
        return

    # ── Notification HUD ──
    m = _RE_NOTIF.search(msg)
    if m:
        mid = _RE_MISSION_ID.search(msg)
        _handle_notification(m.group("text").strip().rstrip(":").strip(), ts,
                             mid.group("id") if mid else None)
        return

    # ── Fin de mission cote serveur ──
    m = _RE_MISSION_END.search(msg)
    if m:
        _handle_mission_end(m.group("kind"), m.group("id"), m.group("state"), ts)
        return

    # ── Type de zone (ligne brute hors notification) ──
    _handle_zone(msg)


def _emit(event: str, data: dict):
    if _callback:
        try:
            _callback(event, data)
        except Exception as e:
            _log.error(f"GameLog callback '{event}' erreur: {e}", exc_info=True)


def _set_ship(ship: str, ship_id: str | None = None):
    """Vaisseau pilote (forme classe, ex. ANVL_Lightning_F8C) + ID d'instance."""
    with _lock:
        changed = _state["current_ship"] != ship
        _state["current_ship"] = ship
        if ship_id:
            _state["current_ship_id"] = ship_id
        _state["in_ship"] = True
    if changed:
        _log.info(f"GameLog: vaisseau -> {ship}")


def _handle_zone(text: str) -> bool:
    """Armistice / juridiction. Retourne True si la ligne a ete reconnue."""
    m = _RE_ZONE_TYPE.search(text)
    if m:
        ztype = m.group("zone_type")
        with _lock:
            changed = _state["zone_type"] != ztype
            _state["zone_type"] = ztype
            if ztype.lower().startswith("ungoverned"):
                _state["jurisdiction"] = "Ungoverned"
        # Le jeu re-emet la meme ligne en boucle : ne logger qu'au changement
        if changed:
            _log.info(f"GameLog: zone type -> {ztype}")
        return True

    if _RE_ZONE_LEAVE.search(text):
        with _lock:
            changed = _state["zone_type"] == "Armistice Zone"
            if changed:
                _state["zone_type"] = None
        if changed:
            _log.info("GameLog: sortie de zone Armistice")
        return True

    m = _RE_JURISDICTION.search(text)
    if m:
        j = m.group("j").strip()
        with _lock:
            changed = _state["jurisdiction"] != j
            _state["jurisdiction"] = j
            # Entree dans une juridiction gouvernee : on n'est plus en zone non gouvernee
            if _state["zone_type"] == "Ungoverned Jurisdiction":
                _state["zone_type"] = None
        if changed:
            _log.info(f"GameLog: juridiction -> {j}")
        return True
    return False


def _parse_amount(s: str) -> int:
    try:
        return int(s.replace(",", ""))
    except ValueError:
        return 0


def _handle_mission_end(kind: str, mission_id: str, state: str | None, ts: str):
    """Retire le contrat des contrats actifs. Les compteurs termines/echoues
    restent portes par les notifications (pas de double comptage) ; seul
    l'abandon (PlayerLeft), sans notification, est compte ici."""
    with _lock:
        name = _contract_ids.pop(mission_id, None)
        if name is None:
            return
        if name in _state["active_contracts"]:
            _state["active_contracts"].remove(name)
        _state["current_objective"] = None
        if kind == "PlayerLeft":
            _state["missions_abandoned"] += 1
    if kind == "PlayerLeft":
        _log.info(f"GameLog: contrat abandonne -> {name}")
        _emit("contract_abandoned", {"name": name, "timestamp": ts})


def _handle_notification(text: str, ts: str, mission_id: str | None = None):
    """Evenements de gameplay lus dans les notifications HUD."""
    if not text:
        return

    m = _RE_CONTRACT.match(text)
    if m:
        kind = m.group("kind")
        name = m.group("name").strip().rstrip(":").strip()
        with _lock:
            if kind == "Accepted":
                # Meme MissionId deja accepte (partage/re-accepte) : pas un nouveau contrat
                if mission_id and mission_id in _contract_ids:
                    return
                if mission_id:
                    _contract_ids[mission_id] = name
                _state["missions_started"] += 1
                if name and name not in _state["active_contracts"]:
                    _state["active_contracts"].append(name)
            else:
                if mission_id:
                    _contract_ids.pop(mission_id, None)
                if name in _state["active_contracts"]:
                    _state["active_contracts"].remove(name)
                # L'objectif affiche appartenait tres probablement a ce contrat
                _state["current_objective"] = None
                if kind in ("Complete", "Completed"):
                    _state["missions_completed"] += 1
                elif kind == "Failed":
                    _state["missions_failed"] += 1
        event = {"Accepted": "contract_accepted", "Complete": "contract_complete",
                 "Completed": "contract_complete", "Failed": "contract_failed"}.get(
                     kind, "contract_ended")
        _log.info(f"GameLog: contrat {kind.lower()} -> {name}")
        _emit(event, {"name": name, "timestamp": ts})
        return

    m = _RE_OBJ_NEW.match(text)
    if m:
        obj = m.group("obj").strip().rstrip(":").strip()
        with _lock:
            _state["current_objective"] = obj
        _log.info(f"GameLog: objectif -> {obj}")
        return

    m = _RE_OBJ_DONE.match(text)
    if m:
        obj = m.group("obj").strip()
        with _lock:
            if _state["current_objective"] == obj:
                _state["current_objective"] = None
        _log.info(f"GameLog: objectif termine -> {obj}")
        return

    m = _RE_FINED.match(text)
    if m:
        amount = _parse_amount(m.group("amount"))
        with _lock:
            _state["fines_total"] += amount
        _log.info(f"GameLog: amende {amount} UEC")
        _emit("fined", {"amount": amount, "timestamp": ts})
        return

    m = _RE_AWARDED.match(text)
    if m:
        amount = _parse_amount(m.group("amount"))
        with _lock:
            _state["rewards_total"] += amount
        _log.info(f"GameLog: recompense {amount} aUEC")
        _emit("reward", {"amount": amount, "timestamp": ts})
        return

    m = _RE_BLUEPRINT.match(text)
    if m:
        name = m.group("name").strip().rstrip(":").strip()
        _log.info(f"GameLog: blueprint recu -> {name}")
        _emit("blueprint", {"name": name, "timestamp": ts})
        return

    m = _RE_INJURY.match(text)
    if m:
        injury = {"severity": m.group("severity"), "part": m.group("part").strip(),
                  "tier": int(m.group("tier")), "timestamp": ts}
        with _lock:
            _state["last_injury"] = injury
        _log.info(f"GameLog: blessure {injury['severity']} ({injury['part']}, tier {injury['tier']})")
        _emit("injury", injury)
        return

    if _RE_DOWNED.search(text):
        with _lock:
            _state["downed"] += 1
        _log.info("GameLog: joueur a terre (secours en route)")
        _emit("downed", {"timestamp": ts})
        return

    m = _RE_SHIP_JOIN.match(text)
    if m:
        name = m.group("ship").strip()
        with _lock:
            changed = _state["ship_display_name"] != name
            _state["ship_display_name"] = name
            _state["in_ship"] = True
            if changed:
                # Nouveau vaisseau : la forme classe de l'ancien est perimee
                # (sinon le filtre d'arrivee QT rejetterait nos propres sauts).
                # Elle revient avec la prochaine ligne ItemNavigation.
                _state["current_ship"] = None
                _state["current_ship_id"] = None
        if changed:
            _log.info(f"GameLog: entree vaisseau -> {name}")
            _emit("ship_entered", {"name": name, "owner": m.group("owner"), "timestamp": ts})
        return

    if _RE_SHIP_LEAVE.match(text):
        with _lock:
            _state["in_ship"] = False
        return

    _handle_zone(text)


def _handle_fatal_collision(m, msg: str, ts: str):
    veh, vid = m.group("veh"), m.group("id")
    if m.group("pilot") != "1":
        return
    with _lock:
        my_id, my_ship = _state["current_ship_id"], _state["current_ship"]
    # Vaisseau connu et different : destruction d'un autre joueur
    if my_id and vid != my_id:
        return
    if not my_id and my_ship and veh != my_ship:
        return
    speed = None
    mv = _RE_REL_VEL.search(msg)
    if mv:
        x, y, z = (float(mv.group(k)) for k in "xyz")
        speed = round((x * x + y * y + z * z) ** 0.5)
    info = {"ship": veh, "zone": m.group("zone").strip(), "speed": speed, "timestamp": ts}
    with _lock:
        _state["ships_destroyed"] += 1
        _state["last_ship_destroyed"] = info
        _state["in_quantum"] = False
        _state["in_ship"] = False
    _log.info(f"GameLog: vaisseau detruit -> {veh} ({info['zone']}, {speed} m/s)")
    _emit("ship_destroyed", info)


def _prime_from_existing(log_path: str):
    """
    Lit le fichier existant sans rejouer les evenements (evite le spam
    zone/mort/kill au demarrage si Game.log contient deja une session en
    cours), mais retient le dernier login pour identifier le joueur
    et l'etat assis/a pied dans le vaisseau.
    """
    last_login = None
    last_ship = None
    last_ship_id = None
    last_ship_name = None
    in_ship = False
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                m = _RE_LINE.match(line)
                if not m:
                    continue
                msg = m.group("msg")
                lm = _RE_LOGIN.search(msg)
                if lm:
                    last_login = lm
                nav_m = _RE_OWN_NAV.search(msg)
                if nav_m:
                    last_ship = nav_m.group("ship")
                    last_ship_id = nav_m.group("id")
                    in_ship = True
                join_m = _RE_SHIP_JOIN.search(msg)
                if join_m:
                    last_ship_name = join_m.group("ship").strip()
                    in_ship = True
                if _RE_CLEAR_DRIVER.search(msg) or _RE_SHIP_LEAVE.search(msg) or _RE_ASOP_GROUND.search(msg):
                    in_ship = False
    except OSError:
        return
    with _lock:
        if last_login:
            _state["player_name"] = last_login.group("name")
            _state["player_geid"] = last_login.group("geid")
        if last_ship:
            _state["current_ship"] = last_ship
            _state["current_ship_id"] = last_ship_id
        if last_ship_name:
            _state["ship_display_name"] = last_ship_name
        _state["in_ship"] = in_ship
    if last_login:
        _log.info(f"GameLog: joueur (session existante) -> {last_login.group('name')} (in_ship={in_ship})")


def _reset_session():
    """Remet a zero l'etat de session (redemarrage du jeu detecte)."""
    global _quantum_started_ts
    with _lock:
        _state.update({
            "player_name": None,
            "player_geid": None,
            "current_location": None,
            "qt_destination": None,
            "current_ship": None,
            "zone_type": None,
            "last_death": None,
            "last_kill": None,
            "session_start": None,
            "deaths": 0,
            "kills": 0,
            "zones_visited": [],
            "quantum_jumps": 0,
            "missions_started": 0,
            "missions_completed": 0,
            "missions_failed": 0,
            "missions_abandoned": 0,
            "active_contracts": [],
            "current_objective": None,
            "jurisdiction": None,
            "current_ship_id": None,
            "ship_display_name": None,
            "in_ship": False,
            "ships_destroyed": 0,
            "last_ship_destroyed": None,
            "downed": 0,
            "last_injury": None,
            "fines_total": 0,
            "rewards_total": 0,
            "in_quantum": False,
        })
    _quantum_started_ts = None
    _contract_ids.clear()
    _log.info("GameLog: reset session (nouveau fichier detecte)")


# ── Boucle de tail-follow ──────────────────────────────────────────────────────

def _watch_loop(log_path: str):
    global _running
    _log.info(f"GameLog watcher démarré: {log_path}")
    last_pos = None  # None = pas encore initialisé (premiere iteration)

    while _running:
        try:
            if not os.path.exists(log_path):
                _log.debug("Game.log absent — jeu non lancé, attente 10s")
                time.sleep(10)
                last_pos = None
                continue

            current_size = os.path.getsize(log_path)

            if last_pos is None:
                # Premiere lecture : saute l'historique deja present (evite de
                # rejouer zones/morts/kills passes) mais retient le dernier login.
                _prime_from_existing(log_path)
                last_pos = current_size
            # Redémarrage jeu : taille diminuée → nouveau Game.log
            elif current_size < last_pos:
                _reset_session()
                last_pos = 0

            with open(log_path, "r", encoding="utf-8", errors="replace") as f:
                f.seek(last_pos)
                while _running:
                    line = f.readline()
                    if not line:
                        last_pos = f.tell()
                        break
                    m = _RE_LINE.match(line)
                    if m:
                        _process_line(m.group("msg"), m.group("ts"))

        except OSError as e:
            _log.error(f"GameLog OSError: {e}")
            time.sleep(5)
        except Exception as e:
            _log.error(f"GameLog erreur inattendue: {e}", exc_info=True)
            time.sleep(2)

        time.sleep(0.5)

    _log.info("GameLog watcher arrêté.")


# ── API publique ───────────────────────────────────────────────────────────────

def start(log_path: str, loop=None, callback=None):
    """
    Démarre le watcher en daemon thread.
    `loop` est accepté pour compatibilité avec screenshot_watcher mais ignoré.
    `callback(event_type, data)` est appelé sur mort/kill.
    """
    global _thread, _running, _callback

    with _lock:
        _state["log_path"] = log_path
    _callback = callback

    if _thread and _thread.is_alive():
        _log.debug("GameLog watcher déjà actif")
        return

    _running = True
    _thread = threading.Thread(
        target=_watch_loop, args=(log_path,),
        daemon=True, name="gamelog-watcher"
    )
    _thread.start()


def stop():
    global _running
    _running = False


def is_running() -> bool:
    """Indique si le watcher Game.log est actif."""
    return _running and _thread is not None and _thread.is_alive()


def set_in_ship(in_ship: bool):
    """Force manuellement l'état assis/au sol (override manuel)."""
    with _lock:
        _state["in_ship"] = bool(in_ship)
    _log.info(f"GameLog: in_ship forcé manuellement à {in_ship}")


def get_player_state() -> dict:
    """Retourne une copie thread-safe de l'état courant."""
    global _quantum_started_ts
    with _lock:
        # Filet de securite : un saut "en cours" depuis plus de _QUANTUM_TIMEOUT_S
        # sans arrivee (annulation/interruption jamais confirmee par une ligne
        # de log connue) ne doit pas rester bloque a True indefiniment.
        if (_state["in_quantum"] and _quantum_started_ts is not None
                and time.time() - _quantum_started_ts > _QUANTUM_TIMEOUT_S):
            _state["in_quantum"] = False
            _quantum_started_ts = None
            _log.warning("GameLog: in_quantum expire sans arrivee detectee (timeout)")
        s = dict(_state)
        s["zones_visited"] = list(s["zones_visited"])
        s["active_contracts"] = list(s["active_contracts"])
    return s


def get_state_context() -> str:
    """
    Bloc texte court (~60 tokens) à injecter dans le contexte IA.
    Retourne "" si aucune donnée disponible.
    """
    with _lock:
        s = dict(_state)
        s["active_contracts"] = list(s["active_contracts"])

    parts = []

    where = []
    if s.get("current_location"):
        where.append(s["current_location"])
    if s.get("zone_type"):
        where.append(s["zone_type"])
    if s.get("jurisdiction") and s["jurisdiction"] != "Ungoverned":
        where.append(f"juridiction {s['jurisdiction']}")
    if where:
        parts.append(f"position: {', '.join(where)}")

    if s.get("player_name"):
        parts.append(f"joueur: {s['player_name']}")

    ship = s.get("ship_display_name") or s.get("current_ship")
    if ship:
        parts.append(f"vaisseau: {ship}" + ("" if s.get("in_ship") else " (a pied)"))

    if s.get("active_contracts"):
        parts.append(f"contrat: {s['active_contracts'][-1]}")
    if s.get("current_objective"):
        parts.append(f"objectif: {s['current_objective']}")

    # Durée de session
    session_bits = []
    if s.get("session_start"):
        try:
            start_dt = datetime.fromisoformat(s["session_start"].replace("Z", "+00:00"))
            now_dt   = datetime.now(timezone.utc)
            mins     = int((now_dt - start_dt).total_seconds() / 60)
            session_bits.append(f"{mins}min")
        except Exception:
            pass
    if s.get("kills"):
        session_bits.append(f"{s['kills']} kills")
    if s.get("deaths"):
        session_bits.append(f"{s['deaths']} morts")
    if s.get("downed"):
        session_bits.append(f"{s['downed']} fois a terre")
    if s.get("ships_destroyed"):
        session_bits.append(f"{s['ships_destroyed']} vaisseaux detruits")
    if s.get("quantum_jumps"):
        session_bits.append(f"{s['quantum_jumps']} sauts Q")
    if s.get("missions_started") or s.get("missions_completed"):
        session_bits.append(f"{s['missions_completed']}/{s['missions_started']} contrats termines")
    if session_bits:
        parts.append(f"session: {', '.join(session_bits)}")

    if s.get("last_death"):
        d = s["last_death"]
        parts.append(f"dernière mort: par {d['killer']} ({d['damage_type']})")
    if s.get("last_injury"):
        inj = s["last_injury"]
        parts.append(f"blessure: {inj['part']} (soin tier {inj['tier']})")

    return ("[État joueur] " + " | ".join(parts)) if parts else ""
