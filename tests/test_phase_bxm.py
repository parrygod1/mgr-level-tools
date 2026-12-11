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
        assert approx(by_index[first["index"]]["pos"], moved), (name, by_index[first["index"]])
        assert all(approx(r["pos"], by_index[r["index"]]["pos"])
                   for r in rows if r["index"] != first["index"]), name
        print(f"{name}: {len(rows)} rows, identity + moved edit ok")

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
