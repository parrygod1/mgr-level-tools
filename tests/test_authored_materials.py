#!/usr/bin/env python3
"""Offline test for authored materials in the Blender newmesh exporter.

Stubs bpy + a minimal mesh/object, then checks:
 1. a material with mgr_tex_hash exports as a real authored cnm material
 2. a material without a hash falls back to the template WMB material
 3. neither hash nor template is an error
 4. the stamp operator resolves a texture index via tex_preview/catalog.json

Run: python -X utf8 reversing/addon/tests/test_authored_materials.py
"""
import importlib.util
import json
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "level-structure"
ADDON = ROOT.parent / "addon"
WORK = ROOT / "work"
OUT = WORK / "editor/_auth_test"
TEMPLATE = WORK / "editor/road4.wmb"


# ---------------------------------------------------------------- fake bpy
class V:
    def __init__(self, x, y, z):
        self.x, self.y, self.z = float(x), float(y), float(z)

    def __sub__(self, other):
        return V(self.x - other.x, self.y - other.y, self.z - other.z)

    def copy(self):
        return V(self.x, self.y, self.z)

    def normalized(self):
        n = (self.x ** 2 + self.y ** 2 + self.z ** 2) ** 0.5 or 1.0
        return V(self.x / n, self.y / n, self.z / n)


class R3:
    def __matmul__(self, v):
        return v


class Mat4:
    translation = V(0.0, 0.0, 0.0)

    def copy(self):
        return self

    def __matmul__(self, v):
        return v

    def to_3x3(self):
        return R3()


class Tri:
    def __init__(self, loops, poly):
        self.loops = loops
        self.polygon_index = poly


class Loop:
    def __init__(self, vertex_index):
        self.vertex_index = vertex_index


class Vert:
    def __init__(self, co, normal):
        self.co = co
        self.normal = normal


class Poly:
    def __init__(self, material_index):
        self.material_index = material_index


class FakeMat:
    """Blender-material stand-in: custom props in a dict, like IDProperty."""

    def __init__(self, props=None, diffuse=(0.8, 0.8, 0.8, 1.0)):
        self._p = dict(props or {})
        self.diffuse_color = list(diffuse)

    def get(self, key, default=None):
        return self._p.get(key, default)

    def __getitem__(self, key):
        return self._p[key]

    def __setitem__(self, key, value):
        self._p[key] = value


class FakeMesh:
    def __init__(self, materials):
        self.materials = materials
        self.vertices = [Vert(V(0, 0, 0), V(0, 0, 1)),
                         Vert(V(1, 0, 0), V(0, 0, 1)),
                         Vert(V(0, 1, 0), V(0, 0, 1))]
        self.loops = [Loop(0), Loop(1), Loop(2)]
        self.polygons = [Poly(0)]
        self.loop_triangles = [Tri([0, 1, 2], 0)]
        self.uv_layers = types.SimpleNamespace(active=None)

    def calc_loop_triangles(self):
        pass


class Eval:
    def __init__(self, mesh):
        self._mesh = mesh

    def to_mesh(self):
        return self._mesh

    def to_mesh_clear(self):
        pass


class FakeObj:
    def __init__(self, mesh):
        self._mesh = mesh
        self.matrix_world = Mat4()
        self.type = "MESH"
        self.data = mesh
        self._p = {}

    def evaluated_get(self, dg):
        return Eval(self._mesh)

    def get(self, key, default=None):
        return self._p.get(key, default)

    def __setitem__(self, key, value):
        self._p[key] = value


class Op:
    def report(self, level, msg):
        self.last = (level, msg)
        print("REPORT", sorted(level), msg)


def install_bpy():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _test_support import install_bpy_stub
    return install_bpy_stub()


def load_addon():
    sys.path.insert(0, str(ADDON))
    import mgr_level_editor as addon  # noqa: F401
    from mgr_level_editor import newmesh, wmb  # noqa: F401
    return addon, newmesh, wmb


def main():
    bpy = install_bpy()
    addon, newmesh, wmb = load_addon()
    OUT.mkdir(parents=True, exist_ok=True)

    # 1 authored material
    mat = FakeMat({"mgr_tex_hash": 0x69E5767A, "mgr_shader": "cnm00_SxfXX",
                   "mgr_tint": [0.35, 0.75, 1.0, 1.0], "mgr_emissive": 0.25})
    info = newmesh.export_object(FakeObj(FakeMesh([mat])), "r301_auth_tri",
                                 None, str(OUT))
    parsed = wmb.parse_wmb(Path(info["wmb"]).read_bytes())
    m0 = parsed["materials"][0]
    print("authored:", m0["name"], [hex(x) for x in m0["textures"]],
          [round(p, 3) for p in m0["params"][:5]])
    assert m0["name"] == "cnm00_SxfXX", m0
    assert [int(t["id"]) for t in parsed["textures"]] == [0x69E5767A], parsed["textures"]
    assert [round(v, 3) for v in m0["params"][:4]] == [0.35, 0.75, 1.0, 1.0], m0["params"]
    assert abs(m0["params"][4] - 0.25) < 1e-6, m0["params"]
    assert info["spec"]["materials"][0]["textures"] == ["69E5767A"]

    # 2 template fallback
    plain = FakeMat()
    info = newmesh.export_object(FakeObj(FakeMesh([plain])), "r301_tmpl_tri",
                                 str(TEMPLATE), str(OUT))
    parsed = wmb.parse_wmb(Path(info["wmb"]).read_bytes())
    m0 = parsed["materials"][0]
    print("fallback:", m0["name"], [t["id"] for t in parsed["textures"]])
    assert m0["name"] == "cnm00_SxvXX", m0
    assert int(parsed["textures"][0]["id"]) == 0x715EE1BB, parsed["textures"]

    # 3 hash as hex string + diffuse tint
    hexmat = FakeMat({"mgr_tex_hash": "0x60dad36b"},
                     diffuse=(0.2, 0.4, 0.6, 1.0))
    info = newmesh.export_object(FakeObj(FakeMesh([hexmat])), "r301_hex_tri",
                                 str(TEMPLATE), str(OUT))
    parsed = wmb.parse_wmb(Path(info["wmb"]).read_bytes())
    assert int(parsed["textures"][0]["id"]) == 0x60DAD36B, parsed["textures"]
    tint = parsed["materials"][0]["params"][:4]
    print("hex+diffuse tint:", [round(v, 3) for v in tint])
    assert [round(v, 3) for v in tint] == [0.2, 0.4, 0.6, 1.0], tint

    # 4 neither hash nor template -> error
    try:
        newmesh.export_object(FakeObj(FakeMesh([FakeMat()])), "r301_err_tri",
                              None, str(OUT))
    except ValueError as exc:
        print("expected error:", exc)
    else:
        raise AssertionError("expected ValueError without hash/template")

    # 5 stamp operator resolves index 23 via the real catalog
    bpy.context.active_object = FakeObj(FakeMesh([FakeMat()]))
    op = addon.MGR_OT_stamp_material()
    op.tex_index = 23
    op.tex_hash = ""
    op.shader = "cnm00_SxvXX"
    op.emissive = 0.0
    op.use_tint = False
    result = op.execute(bpy.context)
    stamped = bpy.context.active_object.data.materials[0]
    print("stamp:", result, stamped._p)
    assert result == {"FINISHED"}
    assert stamped._p["mgr_tex_hash"] == 0x60DAD36B, stamped._p

    # 6 stamp with explicit hash override
    op = addon.MGR_OT_stamp_material()
    op.tex_index = 0
    op.tex_hash = "50219FC8"
    op.shader = "cnm00_SxfXX"
    op.emissive = 0.5
    op.use_tint = True
    assert op.execute(bpy.context) == {"FINISHED"}
    assert stamped._p["mgr_tex_hash"] == 0x50219FC8, stamped._p
    assert stamped._p["mgr_shader"] == "cnm00_SxfXX"

    for f in OUT.iterdir():
        f.unlink()
    OUT.rmdir()
    print("ALL OK")


main()
