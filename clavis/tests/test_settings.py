from clavis.settings import SettingsStore


def test_get_missing_returns_default(tmp_path) -> None:
    store = SettingsStore(tmp_path / "settings.json")
    assert store.get("anchor", "bottom-right") == "bottom-right"


def test_set_then_get_roundtrips(tmp_path) -> None:
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.set("anchor", "top-left")
    assert store.get("anchor") == "top-left"

    reloaded = SettingsStore(path)
    assert reloaded.get("anchor") == "top-left"


def test_set_supports_nested_values(tmp_path) -> None:
    path = tmp_path / "settings.json"
    store = SettingsStore(path)
    store.set("profile", {"game_id": "star_citizen", "file_name": "layout_410_exported.xml"})

    reloaded = SettingsStore(path)
    assert reloaded.get("profile") == {"game_id": "star_citizen", "file_name": "layout_410_exported.xml"}


def test_corrupted_file_degrades_gracefully(tmp_path) -> None:
    path = tmp_path / "settings.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = SettingsStore(path)
    assert store.get("anchor", "bottom-right") == "bottom-right"
