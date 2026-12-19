"""Installe le plugin dans StreamDock (à côté des autres, sans rien remplacer d'autre).

    python streamdock/install.py [--target DOSSIER]

Les icônes viennent du StarDeck installé sur ce PC. La licence de CIG les réserve
à ce plugin officiel : elles sont copiées pour un usage personnel et ne doivent
jamais entrer dans le dépôt ni être partagées.
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
NAME = "com.aria.stardeck.sdPlugin"
sys.path.insert(0, os.path.join(HERE, "plugin"))
sys.path.insert(1, REPO)
STARDECK = os.path.join(os.environ.get("APPDATA", ""), "Elgato", "StreamDeck", "Plugins",
                        "com.cloudimperiumgames.stardeck.sdPlugin", "imgs")

# type -> icône montrée dans la liste de StreamDock
ACTION_ICONS = {
    "trigger": "fallback/v_flightready", "state-toggle": "derived/gear_on",
    "annunciator": "ann/shld_nominal_steady", "gauge": "derived/pwr_shields_on",
    "ship-status": "derived/ifcs_core_on", "boost": "fallback/v_ifcs_throttle_swap_mode",
    "flight-instrument": "fallback/v_flight_advanced_hud_toggle",
    "master-mode": "fallback/v_master_mode_set_scm", "operator-mode": "fallback/v_set_guns_mode",
    "quantum-drive": "fallback/v_set_quantum_mode", "navigation": "fallback/v_starmap",
    "pilot": "fallback/mobiglas", "mission": "fallback/v_toggle_docking_request",
    "status": "derived/pwr_all_on",
    "encoder-ship": "derived/pwr_shields_on", "encoder-navigation": "fallback/v_starmap",
    "encoder-pilot": "fallback/mobiglas", "encoder-mission": "fallback/v_toggle_docking_request",
    "encoder-instruments": "fallback/v_flight_advanced_hud_toggle",
    "encoder-master-mode": "fallback/v_master_mode_cycle", "encoder-game": "derived/pwr_all_on",
}


def manifest():
    from deck import KINDS, PREFIX
    actions = []
    for kind, widget in KINDS.items():
        icon = f"icons/{ACTION_ICONS[kind]}.png"
        actions.append({
            "UUID": PREFIX + kind, "Name": widget.name, "Tooltip": widget.name, "Icon": icon,
            "States": [{"Image": icon, "ShowTitle": False}], "UserTitleEnabled": False,
            "SupportedInMultiActions": kind == "trigger", "Controllers": list(widget.controllers),
            "PropertyInspectorPath": "inspector.html",
        })
    main_icon = f"icons/{ACTION_ICONS['encoder-ship']}.png"
    return {"Actions": actions, "Version": "1.0.0", "SDKVersion": 1, "Author": "Pilote",
            "Name": "StarDeck", "Category": "StarDeck",
            "Description": "Télémétrie officielle de Star Citizen sur StreamDock. Projet personnel non officiel.",
            "Icon": main_icon, "CategoryIcon": main_icon, "CodePathWin": "run_plugin.bat",
            "OS": [{"Platform": "windows", "MinimumVersion": "10"}]}


def install(target, icons=STARDECK):
    telemetry = os.path.join(REPO, "core", "telemetry")
    os.makedirs(target, exist_ok=True)
    for name in os.listdir(os.path.join(HERE, "plugin")):
        if name.endswith((".py", ".html")):
            shutil.copy2(os.path.join(HERE, "plugin", name), target)
    ignore = shutil.ignore_patterns("__pycache__")
    sdk = os.path.join(target, "sdk")
    os.makedirs(sdk, exist_ok=True)
    shutil.copy2(os.path.join(telemetry, "client.py"), sdk)
    shutil.copytree(os.path.join(telemetry, "gen"), os.path.join(sdk, "gen"), dirs_exist_ok=True, ignore=ignore)
    for name in ("LICENSE", "NOTICE"):
        shutil.copy2(os.path.join(telemetry, "vendor", name), sdk)
    copied = []
    for group in ("ann", "derived", "fallback"):
        source = os.path.join(icons, group)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(target, "icons", group), dirs_exist_ok=True)
            copied.append(group)
    python = r"C:\Python312\python.exe" if os.path.exists(r"C:\Python312\python.exe") else sys.executable
    with open(os.path.join(target, "run_plugin.bat"), "w", encoding="ascii", newline="\r\n") as f:
        f.write(f'@echo off\ncd /d %~dp0\n"{python}" main.py %*\n')
    with open(os.path.join(target, "local.json"), "w", encoding="utf-8") as f:
        json.dump({"aria_config": os.path.join(REPO, "config.json")}, f)
    with open(os.path.join(target, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest(), f, ensure_ascii=False, indent=2)
    return copied


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    default = os.path.join(os.environ.get("APPDATA", ""), "HotSpot", "StreamDock", "plugins", NAME)
    parser.add_argument("--target", default=default)
    args = parser.parse_args()
    groups = install(args.target)
    print("Plugin installe dans", args.target)
    print("Icones copiees :", ", ".join(groups) or "aucune (StarDeck introuvable, touches en texte)")
    print("Redemarre StreamDock pour le voir (categorie StarDeck).")
