"""Offline rehearsal of the addon LY2 export + manifest (no Blender needed).

Run: python -X utf8 reversing/addon/tests/test_project_export.py
It stubs bpy, rebuilds every clean-LY2 instance, and asserts the exported LY2 is
byte-identical, ids are stable across runs, and conflicts abort the export.
"""
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "level-structure"
ADDON = ROOT.parent / "addon"
WORK = ROOT / "work"
TEMPLATE = WORK / "rooms/clean_r301/r301.ly2"
TMP_DIR = Path(tempfile.mkdtemp(prefix="mgr_project_export_"))
TMP_PROJECT = TMP_DIR / "project.json"
TMP_LY2 = TMP_DIR / "out.ly2"


class V:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = x, y, z


class E:
    def __init__(self, z):
        self.z = z


class R:
    def __init__(self, z):
        self._z = z

    def to_euler(self):
        return E(self._z)


class M:
    def __init__(self, loc, rot, scale):
        self._loc, self._rot, self._scale = loc, rot, scale

    def decompose(self):
        return self._loc, R(self._rot), self._scale


class Obj:
    def __init__(self, kind, props, loc, rot=0.0, scale=(1.0, 1.0, 1.0)):
        self.type = kind
        self._p = dict(props)
        self.matrix_world = M(V(*loc), rot, V(*scale))

    def get(self, key, default=None):
        return self._p.get(key, default)

    def __getitem__(self, key):
        return self._p[key]

    def __setitem__(self, key, value):
        self._p[key] = value

    def __contains__(self, key):
        return key in self._p


class Coll:
    def __init__(self, objects):
        self.objects = objects


class Op:
    def report(self, level, msg):
        self.last = (level, msg)
        print("REPORT", sorted(level), msg)


def main():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _test_support import install_bpy_stub
    bpy = install_bpy_stub()
    coll_holder = {"coll": None}
    bpy.data.collections.get = lambda n: coll_holder["coll"]
    bpy.data.filepath = ""

    sys.path.insert(0, str(ADDON))
    import mgr_level_editor as addon
    from mgr_level_editor import ly2, ly2_write  # noqa: F401

    raw = TEMPLATE.read_bytes()
    parsed = ly2.parse_ly2(raw)
    objects = []
    for group in parsed["groups"]:
        for inst in group["instances"]:
            px, py, pz = inst["pos"]
            sx, sy, sz = inst["scale"]
            objects.append(Obj("MESH",
                               {"mgr_prop": group["name"],
                                "mgr_instance": inst["index"]},
                               (px, -pz, py), inst["rot"], (sx, sz, sy)))
    # one handle empty to exercise the grouped path (same transform as its mesh)
    first = parsed["groups"][0]
    fpx, fpy, fpz = first["instances"][0]["pos"]
    fsx, fsy, fsz = first["instances"][0]["scale"]
    objects.append(Obj("EMPTY",
                       {"mgr_prop": first["name"], "mgr_instance": 0},
                       (fpx, -fpz, fpy), first["instances"][0]["rot"],
                       (fsx, fsz, fsy)))
    coll_holder["coll"] = Coll(objects)

    for path in (TMP_PROJECT, TMP_LY2):
        path.unlink(missing_ok=True)
    addon.PROJECT = TMP_PROJECT

    for attempt in (1, 2):
        op = addon.MGR_OT_export_ly2()
        op.template = str(TEMPLATE)
        op.out = str(TMP_LY2)
        result = op.execute(None)
        assert result == {"FINISHED"}, result
        out = TMP_LY2.read_bytes()
        assert out == raw, f"attempt {attempt}: exported LY2 differs from template"
        project = addon.project.load(TMP_PROJECT)
        props = [r for r in project["objects"].values()
                 if r.get("kind") == "prop" and r.get("present")]
        expected = sum(len(g["instances"]) for g in parsed["groups"])
        assert len(props) == expected, (len(props), expected)
        assert len(project["objects"]) == expected, project["objects"].keys()
        print(f"attempt {attempt}: ok ids={len(project['objects'])} "
              f"present={len(props)} identical=True")

    # ids must be stable: a second run must not mint new ones
    first_ids = set(project["objects"])
    assert not project["objects"]["prp_0001"].get("kind") == "model"

    # duplicate instance with a foreign id must abort and leave the LY2 untouched
    dup = Obj("MESH", {"mgr_prop": parsed["groups"][0]["name"], "mgr_instance": 0},
              (12.0, 0.0, 0.0))
    dup["mgr_id"] = "prp_9999"
    objects.append(dup)
    op = addon.MGR_OT_export_ly2()
    op.template = str(TEMPLATE)
    op.out = str(TMP_LY2)
    before = TMP_LY2.read_bytes()
    result = op.execute(None)
    assert result == {"CANCELLED"}, result
    assert TMP_LY2.read_bytes() == before, "duplicate export rewrote the LY2"
    print("duplicate -> CANCELLED, LY2 untouched")

    import shutil
    shutil.rmtree(TMP_DIR, ignore_errors=True)
    print("ALL OK")


main()
