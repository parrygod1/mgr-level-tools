#!/usr/bin/env python3
"""Offline tests for ItemInsta alias/usage handling (items.py, no Blender scene).

Run: python -X utf8 reversing/addon/tests/test_items_offline.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import import_addon  # noqa: E402


def main():
    import_addon()
    from mgr_level_editor import items  # noqa: E402

    # catalog tables load
    aliases = items.aliases()
    assert len(aliases) == 31, len(aliases)
    assert items.alias_entry(598144365)["disp"] == "LifePack"
    assert items.alias_entry("598144365")["disp"] == "LifePack"
    assert items.alias_entry("nope") is None
    assert items.alias_entry(None) is None
    assert items.is_known(598144365) and not items.is_known(123)

    # usage: base-used safe, DLC-only/UNUSED risky, unknown safe-by-default
    assert items.alias_used(598144365) and not items.alias_risky(598144365)
    assert items.alias_tag(598144365) == ""
    assert items.alias_used(357255851) and items.alias_dlc_only(357255851)
    assert items.alias_risky(357255851) and items.alias_tag(357255851) == "DLC-only"
    assert not items.alias_used(747163277)
    assert items.alias_risky(747163277) and items.alias_tag(747163277) == "UNUSED"
    assert items.alias_tag(1225355094) == "UNUSED"
    assert not items.alias_risky(424242424)  # unknown alias: no usage record

    # labels carry notes and tags
    life = items.alias_label(598144365)
    assert life.startswith("LifePack") and "health recovery" in life, life
    ene = items.alias_label(747163277)
    assert ene.startswith("EneLoop") and "[UNUSED]" in ene, ene
    knife = items.alias_label(357255851)
    assert "[DLC-only]" in knife, knife
    assert items.alias_label(424242424) == "Item 424242424"
    assert items.display_name(575669821) == "3D Photograph"
    assert items.alias_label(575669821).startswith("3D Photograph")
    assert "Freepaper" not in items.alias_label(575669821)

    # slugs are Blender-object safe
    assert items.alias_slug(506665947) == "InfoChipM"
    assert items.alias_slug(575669821) == "3DPhotograph"
    assert items.alias_slug(424242424) == "Item424242424"

    # presets: 31 items + CUSTOM, risky entries tagged, labels unique
    presets = items.presets()
    assert len(presets) == 32, len(presets)
    assert presets[-1][0] == "CUSTOM"
    labels = [p[1] for p in presets]
    assert len(labels) == len(set(labels)), "preset labels must be unique"
    by_id = {p[0]: p for p in presets}
    assert "[UNUSED]" in by_id["747163277"][1]
    assert "[DLC-only]" in by_id["357255851"][1]
    assert by_id["575669821"][1].startswith("3D Photograph")
    assert "Freepaper" not in by_id["575669821"][1]
    assert "UNUSED" not in by_id["598144365"][1]

    # coordinate conversion is an involution, _num normalizes -0
    for pos in ((1.0, 2.0, 3.0), (-5.5, 0.0, 99.25)):
        assert items.blender_to_game(items.game_to_blender(pos)) == pos
        assert items.game_to_blender(items.blender_to_game(pos)) == pos
    assert items._num(0) == "0" and items._num(-0.0) == "0"
    assert items._num(1.5) == "1.5" and items._num(2.0) == "2"
    assert items._vec3("1 2 3 4") == [1.0, 2.0, 3.0]

    # current phase ItemInsta parses read-only
    data = items.load()
    units = items.units(data["tree"])
    assert units, "expected ItemInsta units in phase_current/pe01.dat"
    for unit in units:
        f = items.fields(unit)
        int(f["eAlias"])  # must be numeric
        assert len(items._vec3(f.get("ePos"))) == 3
    print(f"phase ItemInsta units: {len(units)}")

    print("ALL OK")


if __name__ == "__main__":
    main()
