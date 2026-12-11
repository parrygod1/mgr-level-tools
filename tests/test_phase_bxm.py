#!/usr/bin/env python3
"""Offline identity/edit tests for BXM + phase marker read/write helpers.

Uses the pristine editor/phase fixtures read-only; edits are verified by
parsing the written bytes back. No files are written.

Run: python -X utf8 reversing/addon/tests/test_phase_bxm.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import WORK, import_addon  # noqa: E402


def approx(a, b, tol=1e-4):
    return len(a) == len(b) and all(abs(x - y) <= tol for x, y in zip(a, b))


def main():
    import_addon()
    from mgr_level_editor import bxm, phase  # noqa: E402
    base = WORK / "editor/phase"

    # bxm primitives
    assert bxm.decode_bytes("回復".encode("cp932")) == "回復"
    assert bxm.decode_bytes(b"\xff\xfe")  # latin-1 fallback never raises
    try:
        bxm.parse(b"NOPE" + b"\0" * 20)
        raise AssertionError("parse must reject non-BXM")
    except ValueError:
        pass

    cases = [
        ("pe01_EnemySet.bxm", phase.read_enemies, phase.write_enemies),
        ("pe01_sub.bxm", phase.read_spawns, phase.write_spawns),
        ("pe01_pos.bxm", phase.read_triggers, phase.write_triggers),
    ]
    for name, read, write in cases:
        data = (base / name).read_bytes()
        rows = read(data)
        assert rows, f"{name}: no rows parsed"
        out = write(data, {})
        assert out == data, f"{name}: unedited round-trip must be byte-identical"

        first = rows[0]
        moved = (first["pos"][0] + 3.25, first["pos"][1] - 1.0, first["pos"][2] + 0.5)
        edited = write(data, {first["index"]: moved})
        assert edited != data, f"{name}: edit must change bytes"
        back = read(edited)
        by_index = {r["index"]: r for r in back}
        assert approx(by_index[first["index"]]["pos"][:3], moved), (name, by_index[first["index"]])
        assert all(approx(r["pos"], by_index[r["index"]]["pos"])
                   for r in rows if r["index"] != first["index"]), name
        print(f"{name}: {len(rows)} rows, identity + moved edit ok")

    # spawn yaw: parsed from PlayerPos[3] and preserved by a move-only edit
    spawns = phase.read_spawns((base / "pe01_sub.bxm").read_bytes())
    assert spawns[0]["yaw"] == 180.0 and spawns[-1]["yaw"] == -135.0, spawns[:2]
    sub = (base / "pe01_sub.bxm").read_bytes()
    moved_spawn = phase.write_spawns(sub, {0: (1.0, 2.0, 3.0)})
    first_spawn = phase.read_spawns(moved_spawn)[0]
    assert first_spawn["pos"][:3] == [1.0, 2.0, 3.0], first_spawn
    assert first_spawn["yaw"] == 180.0, first_spawn

    # enemy Rotation (radians) and trigger eW yaw are parsed
    enemies0 = phase.read_enemies((base / "pe01_EnemySet.bxm").read_bytes())
    assert abs(enemies0[0]["rot"] - 3.14159) < 1e-4, enemies0[0]
    triggers0 = phase.read_triggers((base / "pe01_pos.bxm").read_bytes())
    assert all(t["yaw"] == 0.0 for t in triggers0), triggers0[:2]

    # unknown edit indices are ignored (no crash, no change)
    data = (base / "pe01_EnemySet.bxm").read_bytes()
    assert phase.write_enemies(data, {9999: (0.0, 0.0, 0.0)}) == data

    # enemy group/corps bookkeeping from the shipped phase snapshot
    enemies = phase.read_enemies((WORK / "editor/phase_edited/pe01_EnemySet.bxm").read_bytes())
    assert len(enemies) == 8, len(enemies)
    assert {e["group_index"] for e in enemies} <= {0, 1}

    print("ALL OK")


if __name__ == "__main__":
    main()
