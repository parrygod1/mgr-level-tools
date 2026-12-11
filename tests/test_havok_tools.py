#!/usr/bin/env python3
"""Havok XML tool tests. The real HavokAssetCc.exe is never required.

Compile steps are either omitted (--out-xml only) or faked with a dummy
converter file + stubbed subprocess. All outputs go to a temp directory.

Run: python -X utf8 reversing/addon/tests/test_havok_tools.py
"""
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import HAVOK_DIR, TOOLS, WORK, install_bpy_stub, load_addon_module, load_tool_module  # noqa: E402

PY = sys.executable
CLEAN = HAVOK_DIR / "clean_col.xml"


def run_cli(script, *args):
    return subprocess.run([PY, str(TOOLS / script), *map(str, args)],
                          capture_output=True, text=True)


def rigid_bodies(xml_path):
    root = ET.parse(xml_path).getroot()
    data = root.find(".//hksection[@name='__data__']")
    return [o for o in data.iter("hkobject") if o.get("class") == "hkpRigidBody"]


def param_floats(obj, name):
    p = obj.find(f"hkparam[@name='{name}']")
    if p is None:
        return []
    return [float(v) for v in (p.text or "").replace("(", " ").replace(")", " ").split()]


def data_objects(xml_path):
    root = ET.parse(xml_path).getroot()
    data = root.find(".//hksection[@name='__data__']")
    return {o.get("name"): o for o in data.findall("hkobject")}


def main():
    assert CLEAN.exists(), CLEAN
    base_bodies = len(rigid_bodies(CLEAN))

    with tempfile.TemporaryDirectory(prefix="mgr_havok_test_") as td:
        tmp = Path(td)

        # strict mode refuses non-direct hulls before writing output
        bad = tmp / "bad.json"
        bad.write_text(json.dumps({"hulls": [
            {"id": "#0239", "body": "x", "direct": False}], "boxes": []}),
            encoding="utf-8")
        out = tmp / "strict.xml"
        proc = run_cli("hkx_apply_collision_edits.py", "--xml", CLEAN,
                       "--edits", bad, "--out-xml", out, "--strict")
        assert proc.returncode != 0, proc.stdout + proc.stderr
        assert "strict" in (proc.stderr + proc.stdout).lower()
        assert not out.exists()

        # boxes-only edit appends exactly one body (no compiler invoked)
        boxes = tmp / "boxes.json"
        boxes.write_text(json.dumps({"hulls": [], "boxes": [
            {"name": "_hvk_unit_box", "center": [0, 1, 2], "half": [1, 2, 3]}]}),
            encoding="utf-8")
        edited = tmp / "edited.xml"
        proc = run_cli("hkx_apply_collision_edits.py", "--xml", CLEAN,
                       "--edits", boxes, "--out-xml", edited)
        assert proc.returncode == 0, proc.stderr
        assert "_hvk_unit_box" in edited.read_text(errors="replace")
        assert len(rigid_bodies(edited)) == base_bodies + 1

        # missing converter is an error, but the XML is still written first
        dummy_hkx = tmp / "out.hkx"
        proc = run_cli("hkx_apply_collision_edits.py", "--xml", CLEAN,
                       "--edits", boxes, "--out-xml", tmp / "edited2.xml",
                       "--out-hkx", dummy_hkx,
                       "--converter", tmp / "missing.exe")
        assert proc.returncode != 0 and "not found" in (proc.stderr + proc.stdout)
        assert (tmp / "edited2.xml").exists()
        assert not dummy_hkx.exists()

        # compile invocation with a faked converter (module-level stub)
        mod = load_tool_module("hkx_apply_under_test", "hkx_apply_collision_edits.py")
        calls = []
        real_run = mod.subprocess.run

        def fake_run(cmd, **kw):
            calls.append([str(c) for c in cmd])
            Path(cmd[-1]).write_bytes(b"FAKEHKX")

        fake_exe = tmp / "fake.exe"; fake_exe.write_bytes(b"fake")
        mod.subprocess.run = fake_run
        old_argv = sys.argv
        try:
            sys.argv = ["hkx_apply_collision_edits.py", "--xml", str(CLEAN),
                        "--edits", str(boxes), "--out-xml", str(tmp / "c.xml"),
                        "--out-hkx", str(tmp / "c.hkx"),
                        "--converter", str(fake_exe)]
            mod.main()
        finally:
            sys.argv = old_argv
            mod.subprocess.run = real_run
        assert calls and calls[0][1] == "-g" and calls[0][0] == str(fake_exe), calls
        assert (tmp / "c.hkx").read_bytes() == b"FAKEHKX"

        # direct hull move shifts the AABB centre in the XML
        collision = json.loads((WORK / "editor/collision.json").read_text(encoding="utf-8"))
        vol = next(v for b in collision["bodies"] for v in b["volumes"]
                   if v.get("direct") and v.get("class") == "hkpConvexVerticesShape"
                   and v.get("vertices"))
        verts = [[v[0] + 0.25, v[1], v[2]] for v in vol["vertices"]]
        xs, ys, zs = zip(*verts)
        center = [(min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2, (min(zs) + max(zs)) / 2]
        half = [(max(xs) - min(xs)) / 2, (max(ys) - min(ys)) / 2, (max(zs) - min(zs)) / 2]
        move = tmp / "move.json"
        move.write_text(json.dumps({"hulls": [
            {"id": vol["id"], "body": vol.get("body", ""), "direct": True,
             "vertices": verts, "center": center, "half": half, "planes": []}],
            "boxes": []}), encoding="utf-8")
        moved_xml = tmp / "moved.xml"
        proc = run_cli("hkx_apply_collision_edits.py", "--xml", CLEAN,
                       "--edits", move, "--out-xml", moved_xml, "--strict")
        assert proc.returncode == 0, proc.stderr
        shape = data_objects(moved_xml)[vol["id"]]
        got_center = param_floats(shape, "aabbCenter")[:3]
        assert all(abs(a - b) < 1e-4 for a, b in zip(got_center, center)), (got_center, center)

        # add_boxes_from_json: one box, duplicate guard, skip-existing, empty
        one = tmp / "one.json"
        one.write_text(json.dumps({"boxes": [
            {"name": "_hvk_json_box", "center": [1, 1, 1], "half": [1, 1, 1]}]}),
            encoding="utf-8")
        added = tmp / "added.xml"
        proc = run_cli("add_boxes_from_json.py", CLEAN, one, "--out-xml", added)
        assert proc.returncode == 0, proc.stderr
        assert len(rigid_bodies(added)) == base_bodies + 1

        proc = run_cli("add_boxes_from_json.py", added, one,
                       "--out-xml", tmp / "dup.xml")
        assert proc.returncode != 0 and "already exist" in (proc.stderr + proc.stdout)

        skipped = tmp / "skipped.xml"
        proc = run_cli("add_boxes_from_json.py", added, one,
                       "--out-xml", skipped, "--skip-existing")
        assert proc.returncode == 0, proc.stderr
        assert len(rigid_bodies(skipped)) == base_bodies + 1

        empty = tmp / "empty.json"
        empty.write_text('{"boxes": []}', encoding="utf-8")
        copied = tmp / "copied.xml"
        proc = run_cli("add_boxes_from_json.py", CLEAN, empty, "--out-xml", copied)
        assert proc.returncode == 0, proc.stderr
        assert copied.read_bytes() == CLEAN.read_bytes()

        proc = run_cli("add_boxes_from_json.py", CLEAN, one)
        assert proc.returncode != 0, "an output is required"

        # migrate_custom_boxes.read_boxes on the baked chunk (offline parse only)
        install_bpy_stub()
        mig = load_addon_module("migrate_custom_boxes_under_test",
                                "tools/migrate_custom_boxes.py")
        boxes_found = mig.read_boxes(str(HAVOK_DIR / "custom_level.xml"))
        names = {b["name"] for b in boxes_found}
        assert len(boxes_found) == 7, names
        assert "_hvk_ground_road5" in names and "_hvk_col_0095" in names
        ground = next(b for b in boxes_found if b["name"] == "_hvk_ground_road5")
        assert abs(ground["center"][0] - -22.65) < 0.01, ground
        assert mig.game_to_blender((1, 2, 3)) == (1, -3, 2)

    print("ALL OK")


if __name__ == "__main__":
    main()
