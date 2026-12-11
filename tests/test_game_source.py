#!/usr/bin/env python3
"""Offline tests for game_source (installed-build resolution, no Blender).

Run: python -X utf8 reversing/addon/tests/test_game_source.py

Uses the real workspace fixtures (r301.dat.decompressed, phase pe01.dat,
r301.dtt) against a temporary cache; CPK extraction itself is faked so the
1.1 GB archive and cricodecs are not needed.
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import EDITOR, WORK, import_addon  # noqa: E402

ROOM_FIXTURE = WORK / "rooms/r301.dat.decompressed"
PHASE_FIXTURE = WORK / "phase_current/pe01.dat"
DTT_FIXTURE = WORK / "dtt/r301.dtt"


def main():
    import_addon()
    from mgr_level_editor import game_source as gs

    # --- CPK listing helpers ------------------------------------------
    items = gs.parse_list_json(
        'build line\n{"format":"cpk","items":['
        '{"index":7,"name":"a.dat","path":"ba/a.dat"},'
        '{"index":1548,"name":"pe01.dat","path":"phe/pe01.dat"}]}')
    assert len(items) == 2, items
    assert gs.select_index(items, "phe/pe01.dat") == 1548
    assert gs.select_index(items, "st3/r301.dat") is None
    try:
        gs.parse_list_json("no json here")
        raise AssertionError("bad listing must raise")
    except gs.SourceError:
        pass

    # --- inner DAT unpacking ------------------------------------------
    blob = PHASE_FIXTURE.read_bytes()
    one = gs.unpack_entries(blob, {"pe01_sub.bxm"})
    assert list(one) == ["pe01_sub.bxm"], list(one)
    all_entries = gs.unpack_entries(blob)
    assert "pe01_EnemySet.bxm" in all_entries and len(all_entries) >= 30
    assert one["pe01_sub.bxm"] in all_entries.values()

    with tempfile.TemporaryDirectory(prefix="mgr_gs_") as td:
        tmp = Path(td)
        gs.CACHE = tmp / "imported"

        # --- installed room: loose DAT override -> scr/ly2/hkx -------
        gs.ROOM_LOOSE = ROOM_FIXTURE
        room = gs.resolve_room()
        assert room["source"].startswith("loose"), room["source"]
        for key in ("scr", "ly2", "hkx"):
            assert room[key].exists(), (key, room[key])
        assert room["scr"].stat().st_size > 1_000_000
        assert room["ly2"].stat().st_size > 100
        assert room["hkx"].stat().st_size > 10_000
        first_sha = room["sha"]

        # repeated resolve reuses the cache (no rewrite)
        before = {p: p.stat().st_mtime_ns for p in room.values()
                  if isinstance(p, Path) and p.exists()}
        again = gs.resolve_room()
        after = {p: p.stat().st_mtime_ns for p in again.values()
                 if isinstance(p, Path) and p.exists()}
        assert before == after, "cache must not rewrite unchanged files"
        assert again["sha"] == first_sha

        # --- installed phase: fake CPK extraction -> entries ----------
        def fake_extract(cpk, wanted, out):
            assert wanted == gs.CPK_PHASE, wanted
            shutil.copy2(PHASE_FIXTURE, out)
            return Path(out)

        real_extract = gs.extract_cpk
        real_probe = gs._cpk_stamp
        gs.extract_cpk = fake_extract
        gs._cpk_stamp = lambda cpk=None: "1-2"
        try:
            phase = gs.resolve_phase()
            for key in ("enemies", "sub", "trig", "psca", "trg"):
                assert phase[key].exists(), (key, phase[key])
            assert phase["enemies"].read_bytes() in gs.unpack_entries(
                PHASE_FIXTURE.read_bytes()).values()
            assert phase["dat"].exists()
            # stale phase cache dirs are pruned to the current one
            (tmp / "imported/phase-stale").mkdir(parents=True, exist_ok=True)
            phase = gs.resolve_phase()
            assert not (tmp / "imported/phase-stale").exists()

            # --- textures from the loose/inner DTT --------------------
            gs.DTT_LOOSE = DTT_FIXTURE
            wtb = gs.resolve_wtb()
            assert wtb["source"].startswith("loose"), wtb["source"]
            assert wtb["wtb"].name == "r301scr.wtb"
            assert wtb["wtb"].stat().st_size > 10_000_000

            # --- full installed resolve (collision baseline stubbed) ---
            real_coll = gs.resolve_collision
            gs.resolve_collision = lambda: {"json": tmp / "col.json",
                                            "source": "test", "sha": "0"}
            try:
                plan = gs.resolve("INSTALLED")
            finally:
                gs.resolve_collision = real_coll
            assert plan["origin"] == "installed"
            assert plan["paths"]["scr"] == room["scr"]
            assert plan["paths"]["ly2"] == room["ly2"]
            assert plan["paths"]["wtb"] == wtb["wtb"]
            assert plan["paths"]["items"] == phase["dat"]
            assert any("room:" in line for line in plan["report"])
            assert any("phase:" in line for line in plan["report"])
        finally:
            gs.extract_cpk = real_extract
            gs._cpk_stamp = real_probe

    # --- missing build surfaces a clear error -------------------------
    gs.ROOM_LOOSE = Path("does/not/exist.dat")
    real_cpk = gs.CPK
    gs.CPK = Path("does/not/exist.cpk")
    try:
        try:
            gs.resolve("INSTALLED")
            raise AssertionError("missing build must raise")
        except gs.SourceError as exc:
            assert "no installed build" in str(exc), exc
    finally:
        gs.CPK = real_cpk

    # --- custom collision boxes from the installed HKX ----------------
    doc = {"bodies": [
        {"name": "_hvk_ground", "volumes": [
            {"center": [1.0, 2.0, 3.0], "half": [4.0, 0.5, 6.0]}]},
        {"name": "_hvk_custom_mesh", "volumes": [
            {"center": [0.0, 0.0, 0.0], "half": [1.0, 1.0, 1.0]}]},
        {"name": "r301_body", "volumes": [
            {"center": [0.0, 0.0, 0.0], "half": [2.0, 2.0, 2.0]}]},
        {"name": "_hvk_no_aabb", "volumes": [
            {"center": None, "half": None}]},
    ]}
    boxes = gs.boxes_from_collision(doc, {"_hvk_custom_mesh"})
    assert [b["name"] for b in boxes] == ["ground"], boxes
    assert boxes[0]["hk_name"] == "_hvk_ground"
    assert boxes[0]["center"] == [1.0, 2.0, 3.0]
    assert boxes[0]["half"] == [4.0, 0.5, 6.0]
    assert gs.resolve_boxes({"hkx": None})["boxes"] == []
    assert gs.resolve_boxes({"hkx": PHASE_FIXTURE},
                            converter=None)["boxes"] == []

    # --- workspace mode still works and reports its own paths ---------
    gs.ROOM_LOOSE = ROOM_FIXTURE
    plan = gs.resolve("WORKSPACE")
    assert plan["origin"] == "workspace"
    assert plan["paths"]["scr"] == gs.WORKSPACE["scr"]
    assert plan["paths"]["items"] == gs.WORKSPACE["items"]

    print("ALL OK")


if __name__ == "__main__":
    main()
