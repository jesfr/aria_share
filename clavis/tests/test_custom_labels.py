from clavis.custom_labels import CustomLabelStore


def test_get_missing_returns_none(tmp_path) -> None:
    store = CustomLabelStore(tmp_path / "custom_labels.json")
    assert store.get("231d_0138", "button", 9, None) is None


def test_set_then_get_roundtrips(tmp_path) -> None:
    path = tmp_path / "custom_labels.json"
    store = CustomLabelStore(path)
    store.set("231d_0138", "button", 9, None, "TeamSpeak PTT")
    assert store.get("231d_0138", "button", 9, None) == "TeamSpeak PTT"

    # persistance réelle sur disque : un nouveau store relu doit retrouver la valeur
    reloaded = CustomLabelStore(path)
    assert reloaded.get("231d_0138", "button", 9, None) == "TeamSpeak PTT"


def test_set_empty_text_clears_entry(tmp_path) -> None:
    store = CustomLabelStore(tmp_path / "custom_labels.json")
    store.set("231d_0138", "button", 9, None, "Discord Mute")
    assert store.get("231d_0138", "button", 9, None) == "Discord Mute"
    store.set("231d_0138", "button", 9, None, "")
    assert store.get("231d_0138", "button", 9, None) is None


def test_keys_are_scoped_by_device_kind_index_direction(tmp_path) -> None:
    store = CustomLabelStore(tmp_path / "custom_labels.json")
    store.set("dev1", "button", 9, None, "A")
    store.set("dev2", "button", 9, None, "B")
    store.set("dev1", "hat", 9, "up", "C")
    assert store.get("dev1", "button", 9, None) == "A"
    assert store.get("dev2", "button", 9, None) == "B"
    assert store.get("dev1", "hat", 9, "up") == "C"


def test_corrupted_file_degrades_gracefully(tmp_path) -> None:
    path = tmp_path / "custom_labels.json"
    path.write_text("{not valid json", encoding="utf-8")
    store = CustomLabelStore(path)
    assert store.get("dev1", "button", 1, None) is None
