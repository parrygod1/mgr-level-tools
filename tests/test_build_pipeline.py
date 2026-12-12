#!/usr/bin/env python3
"""Build-pipeline tests for build_scene.py (Havok exe is faked, never required).

Run: python -X utf8 reversing/addon/tests/test_build_pipeline.py
"""
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import HAVOK_DIR, WORK, load_tool_module  # noqa: E402


def main():
    bs = load_tool_module("build_scene_under_test", "build_scene.py")
    clean_xml = HAVOK_DIR / "clean_col.xml"
    assert clean_xml.exists(), clean_xml

    # job detection: explicit values pass through, auto is clamped to [1, 4]
    assert bs.detect_jobs(1) == 1 and bs.detect_jobs(8) == 8
    assert 1 <= bs.detect_jobs(0) <= 4

    with tempfile.TemporaryDirectory(prefix="mgr_build_test_") as td:
        tmp = Path(td)

        # fingerprint changes iff inputs change; missing files hash as "-"
        a = tmp / "a.json"; a.write_text('{"x": 1}', encoding="utf-8")
        b = tmp / "b.json"; b.write_text('{"x": 2}', encoding="utf-8")
        exe = tmp / "fake_converter.exe"; exe.write_bytes(b"fake")
        f1 = bs.collision_inputs(clean_xml, a, None, exe)["fingerprint"]
        assert f1 == bs.collision_inputs(clean_xml, a, None, exe)["fingerprint"]
        assert f1 != bs.collision_inputs(clean_xml, b, None, exe)["fingerprint"]
        assert bs.collision_inputs(tmp / "missing.xml", tmp / "missing.json",
                                    None, tmp / "missing.exe")

        # phase inputs: only existing files are forwarded; empty -> None
        phase_dir = tmp / "phase_edited"; phase_dir.mkdir()
        assert bs.phase_inputs(phase_dir, tmp / "base.dat") is None
        (phase_dir / "pe01_EnemySet.bxm").write_bytes(b"x")
        (phase_dir / "pe01_ItemInsta.bxm").write_bytes(b"x")
        args = bs.phase_inputs(phase_dir, tmp / "base.dat")
        assert "--enemyset" in args and "--iteminsta" in args
        assert "--sub" not in args and len(args) == 9, args

        # BGM bank: never embedded by default (an oversized stray bank broke
        # phase loading once), and the size guard also applies when opted in.
        bank = phase_dir / "BGM_pe01.bnk"
        bank.write_bytes(b"X" * (bs.BGM_BANK_MAX_BYTES + 1))
        assert "--bgm-bank" not in bs.phase_inputs(phase_dir, tmp / "base.dat")
        assert "--bgm-bank" not in bs.phase_inputs(
            phase_dir, tmp / "base.dat", with_bgm_bank=True)
        bank.write_bytes(b"stub")
        assert "--bgm-bank" not in bs.phase_inputs(phase_dir, tmp / "base.dat")
        assert "--bgm-bank" in bs.phase_inputs(
            phase_dir, tmp / "base.dat", with_bgm_bank=True)
        bank.unlink()

        # build_collision: no edits -> no compile, no exe needed
        empty = tmp / "empty_edits.json"
        empty.write_text('{"hulls": [], "boxes": []}', encoding="utf-8")
        hkx, info = bs.build_collision(clean_xml, empty, None,
                                       tmp / "missing.exe", tmp / "out_empty")
        assert hkx is None and info["reason"] == "no collision edits", info

        # edits + missing converter -> clear error before compiling
        edits = tmp / "edits.json"
        edits.write_text(json.dumps({"hulls": [], "boxes": [
            {"name": "_hvk_test_box", "center": [0, 1, 2], "half": [1, 1, 1]}]}),
            encoding="utf-8")
        try:
            bs.build_collision(clean_xml, edits, None, tmp / "missing.exe",
                               tmp / "out_missing")
            raise AssertionError("missing converter must abort")
        except SystemExit as exc:
            assert "not found" in str(exc), exc

        # real XML chain with a faked compiler step (dummy exe file + stub run_exe)
        calls = []

        def fake_run_exe(exe_path, *run_args):
            calls.append((str(exe_path), [str(x) for x in run_args]))
            Path(run_args[-1]).write_bytes(b"FAKEHKX")

        real_run_exe = bs.run_exe
        bs.run_exe = fake_run_exe
        try:
            out_dir = tmp / "out"
            mesh_boxes = tmp / "mesh_boxes.json"
            mesh_boxes.write_text(json.dumps({"boxes": [
                {"name": "_hvk_mesh_box", "center": [5, 1, 5], "half": [2, 1, 2]}]}),
                encoding="utf-8")
            hkx, info = bs.build_collision(clean_xml, edits, mesh_boxes, exe, out_dir)
            assert hkx is not None and hkx.exists(), info
            assert hkx.read_bytes() == b"FAKEHKX"
            assert info["boxes"] == 2 and len(calls) == 1, (info, calls)
            assert calls[0][1][0] == "-g"
            xml_text = Path(info["xml"]).read_text(errors="replace")
            assert "_hvk_test_box" in xml_text and "_hvk_mesh_box" in xml_text

            # identical inputs hit the cache: compiler not invoked again
            hkx2, info2 = bs.build_collision(clean_xml, edits, mesh_boxes, exe, out_dir)
            assert info2.get("cached") is True and len(calls) == 1, info2

            # changed edits invalidate the cache
            edits.write_text(json.dumps({"hulls": [], "boxes": [
                {"name": "_hvk_test_box", "center": [9, 1, 2], "half": [1, 1, 1]}]}),
                encoding="utf-8")
            bs.build_collision(clean_xml, edits, mesh_boxes, exe, out_dir)
            assert len(calls) == 2, calls
        finally:
            bs.run_exe = real_run_exe

        # main orchestration with every side effect stubbed
        events = []
        work = tmp / "work"
        (work / "editor/phase_edited").mkdir(parents=True)
        (work / "phase_current").mkdir(parents=True)
        (work / "editor/level_edits.json").write_text(
            json.dumps({"pos": [1, 2, 3], "rot": [0, 90, 0]}), encoding="utf-8")
        (work / "editor/phase_edited/pe01_EnemySet.bxm").write_bytes(b"x")

        orig = (bs.WORK, bs.PATCH, bs.check_project, bs.build_collision,
                bs.stage_phase, bs.run)
        bs.WORK = work
        bs.PATCH = tmp / "patch"
        bs.check_project = lambda: None
        bs.build_collision = lambda *a: (tmp / "chunk.hkx",
                                         {"hulls": 0, "boxes": 0})
        def fake_stage_phase(phase_args):
            events.append("phase-start")
            time.sleep(0.4)
            events.append("phase-end")
            return {"cpk": "candidate.cpk", "cpkSha256": "ABC"}
        bs.stage_phase = fake_stage_phase
        bs.run = lambda script, *a: events.append(f"run:{script}")
        try:
            assert bs.main(["--check-only"]) == 0
            events.clear()
            bs.main(["--jobs", "2"])
        finally:
            (bs.WORK, bs.PATCH, bs.check_project, bs.build_collision,
             bs.stage_phase, bs.run) = orig

        assert "phase-start" in events and "phase-end" in events, events
        room_at = events.index("run:stage_blender_level.py")
        assert events.index("phase-start") < room_at, events
        assert events.index("run:install_candidate.py") > room_at, events
        manifest = json.loads((work / "editor/build_manifest.json").read_text())
        assert manifest["parallelJobs"] == 2 and manifest["phaseInstalled"] is True

    print("ALL OK")


if __name__ == "__main__":
    main()
