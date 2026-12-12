#!/usr/bin/env python3
"""Offline tests for the enemy catalog + EnemySet record writer.

No Blender scene or game launch is used.  Run:

    python -X utf8 reversing/addon/tests/test_enemies_offline.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import WORK, import_addon  # noqa: E402


def approx(a, b, tol=1e-5):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def attrs(node):
    return dict(node.attrs)


def set_nodes(data):
    from mgr_level_editor import phase
    return phase._setinfo_nodes(phase.build_tree(phase.parse(data)))


def main():
    import_addon()
    from mgr_level_editor import bxm, enemies, phase  # noqa: E402

    base_path = WORK / "editor/phase/pe01_EnemySet.bxm"
    base = base_path.read_bytes()
    rows = phase.read_enemies(base)
    assert len(rows) == 8, len(rows)
    assert [r["group"] for r in rows] == ["GROUP_00"] * 3 + ["GROUP_01"] * 5
    assert [r["set_no"] for r in rows] == [0, 1, 2, 0, 1, 2, 3, 4]
    assert all(r["corps"] == 0 for r in rows)

    # --- enemy catalog ------------------------------------------------------
    table = enemies.entries()
    assert len(table) == 49, len(table)
    assert len({e["id"] for e in table}) == len(table)
    assert len({e["model"] for e in table}) == len(table)
    assert enemies.catalog_exists()
    green = enemies.entry_by_model("em0140")
    assert green and green["id"] == 131392 and green["hex"] == "0x20140"
    assert enemies.entry_by_id(131392) is green
    assert enemies.entry_by_id(262191) is None
    for entry in table:
        assert entry["category"] in {
            "infantry", "vehicle", "boss", "npc", "gimmick"}, entry
        assert entry["usage"] > 0, entry
        assert entry["settypes"], entry
        assert entry["default_settype"] in entry["settypes"], entry
        assert (Path("D:/Games/Metal Gear Rising - Revengeance")
                / entry["thumb"]).exists() if entry.get("thumb") else True

    # --- Id -> model class test (includes 0x21xxx/0x2Dxxx) -----------------
    assert phase.enemy_model_for(131392) == "em0140"
    assert phase.enemy_model_for("0x20142") == "em0142"
    assert phase.enemy_model_for(135184) == "em1010"     # 0x21010
    assert phase.enemy_model_for(184320) == "emd000"     # 0x2D000
    assert phase.enemy_model_for(262191) == ""           # 0x4002F

    # --- group discovery ----------------------------------------------------
    groups = phase.read_enemy_groups(base)
    assert [(g["group"], g["count"], g["flag"]) for g in groups] == [
        ("GROUP_00", 3, 0), ("GROUP_01", 5, 8)], groups
    choices = enemies.group_choices()
    assert [c[0] for c in choices] == ["0:0", "0:1"], choices
    assert "initial" in choices[0][1] and "reinforcement" in choices[1][1]

    # --- identity round trips ----------------------------------------------
    assert phase.write_enemy_records(base, [], drop_missing=False) == base
    mirror = [{"src": r["src"], "id": r["id"], "type": r["type"],
               "pos": r["pos"], "rot": r["rot"], "hp": r["hp"]}
              for r in rows]
    assert phase.write_enemy_records(base, mirror, drop_missing=True) == base
    # missing optional fields keep the authored values
    sparse = [{"src": r["src"], "id": r["id"], "type": None,
               "pos": r["pos"], "rot": r["rot"], "hp": None} for r in rows]
    assert phase.write_enemy_records(base, sparse, drop_missing=True) == base

    # --- move/rotate one existing record -----------------------------------
    moved = [dict(r) for r in mirror]
    moved[0]["pos"] = (5.0, 0.05, 6.0)
    moved[0]["rot"] = 1.25
    out = phase.write_enemy_records(base, moved, drop_missing=True)
    back = phase.read_enemies(out)
    assert approx(back[0]["pos"], (5.0, 0.05, 6.0)), back[0]
    assert abs(back[0]["rot"] - 1.25) <= 1e-5, back[0]
    old = attrs(set_nodes(base)[0]["node"])
    new = attrs(set_nodes(out)[0]["node"])
    assert new["TransL"] == old["TransL"], (old["TransL"], new["TransL"])
    assert new["InitialPos"] == old["InitialPos"]
    assert new["SetFlag"] == old["SetFlag"]
    for index in range(1, 8):
        assert attrs(set_nodes(out)[index]["node"]) == attrs(
            set_nodes(base)[index]["node"]), index

    # --- delete one record --------------------------------------------------
    deleted = [dict(r) for r in mirror if r["src"] != 2]
    out = phase.write_enemy_records(base, deleted, drop_missing=True)
    back = phase.read_enemies(out)
    assert len(back) == 7, back
    assert sum(1 for r in back if r["id"] == "131394") == 2, back
    assert sum(1 for r in back if r["group"] == "GROUP_00") == 2, back
    assert [r["set_no"] for r in back[:2]] == [0, 1]

    # --- add a new GROUP_00 record -----------------------------------------
    added = [dict(r) for r in mirror]
    added.append({"src": -1, "id": 131120, "type": 1,
                  "pos": (1.0, 0.05, 2.0), "rot": 0.0, "hp": -1,
                  "corps": 0, "group_index": 0, "group": "GROUP_00",
                  "seq": 1})
    out = phase.write_enemy_records(base, added, drop_missing=True)
    back = phase.read_enemies(out)
    assert len(back) == 9, back
    new_row = back[3]
    assert new_row["id"] == "131120" and new_row["type"] == "1"
    assert new_row["group"] == "GROUP_00" and new_row["set_no"] == 3
    assert approx(new_row["pos"], (1.0, 0.05, 2.0))
    new_attrs = attrs(set_nodes(out)[3]["node"])
    template_attrs = attrs(set_nodes(base)[2]["node"])
    assert new_attrs["TransL"] == new_attrs["Trans"]
    assert new_attrs["InitialPos"] == new_attrs["Trans"]
    assert new_attrs["SetFlag"] == template_attrs["SetFlag"]
    assert new_attrs["SetType"] == "1"
    # idempotent: rebuilding from the same pristine base is byte-stable
    assert phase.write_enemy_records(base, added, drop_missing=True) == out

    # --- add to GROUP_01 ----------------------------------------------------
    added01 = [dict(r) for r in mirror]
    added01.append({"src": -1, "id": 131392, "type": 0,
                    "pos": (2.0, 0.05, 3.0), "rot": 0.0, "hp": -1,
                    "corps": 0, "group_index": 1, "group": "GROUP_01",
                    "seq": 1})
    out = phase.write_enemy_records(base, added01, drop_missing=True)
    back = phase.read_enemies(out)
    assert len(back) == 9 and back[-1]["set_no"] == 5, back[-1]
    assert back[-1]["group"] == "GROUP_01"

    # --- 16-slot cap --------------------------------------------------------
    many = [dict(r) for r in mirror]
    for i in range(13):
        many.append({"src": -1, "id": 131394, "type": 0,
                     "pos": (i, 0.05, 0.0), "rot": 0.0, "hp": -1,
                     "corps": 0, "group_index": 0, "group": "GROUP_00",
                     "seq": i})
    out = phase.write_enemy_records(base, many, drop_missing=True)
    capped = phase.read_enemies(out)
    assert sum(1 for r in capped if r["group"] == "GROUP_00") == 16, capped
    assert sum(1 for r in capped if r["group"] == "GROUP_01") == 5
    too_many = many + [{"src": -1, "id": 131394, "type": 0,
                        "pos": (9, 0.05, 0.0), "rot": 0.0, "hp": -1,
                        "corps": 0, "group_index": 0, "group": "GROUP_00",
                        "seq": 99}]
    try:
        phase.write_enemy_records(base, too_many, drop_missing=True)
        raise AssertionError("16-slot cap was not enforced")
    except ValueError:
        pass

    # --- deleting everything still leaves the group/template ----------------
    out = phase.write_enemy_records(base, [], drop_missing=True)
    assert phase.read_enemies(out) == []
    assert phase.read_enemy_groups(out) == []
    # a fully emptied group can still be repopulated from the base template
    repop = [{"src": -1, "id": 131120, "type": 0,
              "pos": (0.0, 0.05, 0.0), "rot": 0.0, "hp": -1,
              "corps": 0, "group_index": 0, "group": "GROUP_00", "seq": 1}]
    out = phase.write_enemy_records(base, repop, drop_missing=True)
    assert len(phase.read_enemies(out)) == 1

    # --- unknown group is rejected -----------------------------------------
    bad = [{"src": -1, "id": 131120, "type": 0, "pos": (0, 0, 0),
            "rot": 0.0, "hp": -1, "corps": 9, "group_index": 9,
            "group": "GROUP_99", "seq": 1}]
    try:
        phase.write_enemy_records(base, bad, drop_missing=True)
        raise AssertionError("unknown group was accepted")
    except ValueError:
        pass

    print("enemy catalog: 49 types; EnemySet add/update/delete/idempotency ok")
    print("ALL OK")


if __name__ == "__main__":
    main()
