"""
core/game_data.py -- lookup local-first sur les donnees de jeu extraites
(game_data/*.json : armes, missiles, boucliers, groupes d'alimentation,
refroidisseurs, moteurs quantiques, vaisseaux), verifie AVANT l'API externe
star-citizen.wiki par search_item/search_vehicle (core/ai.py).

Teste contre les vrais fichiers game_data/ (pas de fixtures synthetiques).
"""
import pytest

import core.game_data as gd


@pytest.fixture(autouse=True)
def clear_cache():
    gd._CACHE.clear()
    yield
    gd._CACHE.clear()


def test_search_item_finds_weapon():
    entry = gd.search_item("Jericho XL")
    assert entry is not None
    assert entry["_category"] == "weapon"
    assert entry["name"] == "Jericho XL"
    assert entry["manufacturer"] == "FSKI"


def test_search_item_finds_shield():
    entry = gd.search_item("CoverAll shield")
    assert entry is not None
    assert entry["_category"] == "shield"
    assert entry["name"] == "CoverAll"
    assert entry["max_shield_health"] == 10560.0


def test_search_item_finds_powerplant():
    entry = gd.search_item("PyroOutpost")
    assert entry is not None
    assert entry["_category"] == "powerplant"
    assert entry["power_generation"] == 10000


def test_search_item_finds_missile():
    """Session AM (revue externe) : les missiles ont leur propre composant
    DCB (SCItemMissileParams, distinct des armes SCItemWeaponComponentParams)
    -- extraits separement dans missiles.json, "Rattler" resout desormais
    localement (avant : absent de weapons.json, retombait sur l'API externe)."""
    entry = gd.search_item("Rattler")
    assert entry is not None
    assert entry["_category"] == "missile"
    assert entry["name"] == "Rattler II Missile"
    assert entry["manufacturer"] == "NOVP"
    assert entry["damage_total"] == 1370.0


def test_search_item_empty_query_returns_none():
    assert gd.search_item("") is None
    assert gd.search_item("   ") is None


def test_search_item_no_match_returns_none():
    assert gd.search_item("zzznotarealitemxyz") is None


def test_search_vehicle_finds_f8c():
    entry = gd.search_vehicle("F8C")
    assert entry is not None
    assert entry["_category"] == "ship"
    assert entry["name"] == "Anvil F8C Lightning"
    assert entry["manufacturer"] == "ANVL"
    assert any(it.get("item") for it in entry["loadout"])


def test_search_vehicle_empty_query_returns_none():
    assert gd.search_vehicle("") is None


def test_search_vehicle_no_match_returns_none():
    assert gd.search_vehicle("zzznotarealshipxyz") is None


def test_format_result_weapon_includes_fire_mode_stats():
    entry = gd.search_item("Jericho XL")
    text = gd.format_result(entry)
    assert "Jericho XL" in text
    assert "coups/min" in text
    assert "DPS" in text


def test_format_result_shield_uses_french_labels():
    entry = gd.search_item("CoverAll shield")
    text = gd.format_result(entry)
    assert "Santé bouclier max" in text
    assert "Régén bouclier max" in text
    assert "décroissance" in text.lower() or "Ratio de décroissance" in text


def test_format_result_missile_includes_damage_and_lock_stats():
    entry = gd.search_item("Rattler")
    text = gd.format_result(entry)
    assert "Rattler II Missile" in text
    assert "Dégâts: 1370" in text
    assert "Verrouillage" in text
    assert "Infrared" in text


def test_format_result_missile_rounds_binary_float_imprecision():
    """Le DCB source stocke des floats binaires imprecis (ex: lock_time_s =
    0.800000011920929 en brut) -- l'affichage doit etre arrondi lisible."""
    entry = gd.search_item("Rattler")
    text = gd.format_result(entry)
    assert "0.800000011920929" not in text
    assert "0.8 s" in text


def test_format_result_powerplant():
    entry = gd.search_item("PyroOutpost")
    text = gd.format_result(entry)
    assert "Génération d'énergie" in text


def test_format_result_ship_lists_equipment():
    entry = gd.search_vehicle("F8C")
    text = gd.format_result(entry)
    assert "Anvil F8C Lightning" in text
    assert "Équipement principal" in text
    assert "hardpoint_armor" in text


def test_load_caches_by_filename(monkeypatch):
    calls = []
    real_read_text = gd.Path.read_text

    def _tracking_read_text(self, *a, **kw):
        calls.append(self.name)
        return real_read_text(self, *a, **kw)

    monkeypatch.setattr(gd.Path, "read_text", _tracking_read_text)
    gd._load("shields.json")
    gd._load("shields.json")
    assert calls.count("shields.json") == 1


def test_load_missing_file_returns_empty_list():
    assert gd._load("does_not_exist.json") == []
