import os

from clavis.game_import import game_mapping_dirs, import_game_exports


def test_finds_the_game_and_copies_only_newer_exports(tmp_path):
    mappings = tmp_path / "Jeux" / "StarCitizen" / "LIVE" / "user" / "client" / "0" / "controls" / "mappings"
    mappings.mkdir(parents=True)
    export = mappings / "layout_hotas_exported.xml"
    export.write_text("<ActionMaps/>", encoding="utf-8")
    assert game_mapping_dirs([tmp_path]) == [mappings]

    library = tmp_path / "bibliotheque"
    assert import_game_exports(library, [mappings]) == [library / export.name]
    assert import_game_exports(library, [mappings]) == []

    newer = export.stat().st_mtime + 60
    os.utime(export, (newer, newer))
    assert import_game_exports(library, [mappings]) == [library / export.name]
