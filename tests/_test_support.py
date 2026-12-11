#!/usr/bin/env python3
"""Shared helpers for the standalone test scripts in this directory.

Paths are resolved from this file, not the cwd, so the tests run from anywhere:

    python -X utf8 reversing/addon/tests/run_tests.py
"""
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve()
TESTS = HERE.parent                       # reversing/addon/tests
ADDON_DIR = TESTS.parent                  # reversing/addon
REVERSING = ADDON_DIR.parent              # reversing/
LEVEL = REVERSING / "level-structure"     # reversing/level-structure
TOOLS = LEVEL / "tools"                   # level-structure/tools (scripts under test)
GAME_ROOT = REVERSING.parent              # Metal Gear Rising root
ADDON_PKG = ADDON_DIR / "mgr_level_editor"
WORK = LEVEL / "work"
EDITOR = WORK / "editor"
HAVOK_DIR = WORK / "havok"


class _OperatorBase:
    def report(self, level, msg):
        self.last = (level, msg)
        print("REPORT", sorted(level), msg)


class _Prop:
    def __init__(self, **kw):
        self.kw = kw


class _Vec:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.x, self.y, self.z = float(x), float(y), float(z)

    def __iter__(self):
        return iter((self.x, self.y, self.z))

    def __eq__(self, other):
        return tuple(self) == tuple(other)

    def __repr__(self):
        return f"_Vec{tuple(self)!r}"


class _Matrix:
    @staticmethod
    def Identity(n):
        return _Matrix()

    def copy(self):
        return self


def install_bpy_stub():
    """Install just enough bpy/mathutils/bmesh for offline imports."""
    if "bpy" in sys.modules and hasattr(sys.modules["bpy"], "_mgr_test_stub"):
        return sys.modules["bpy"]

    bpy = types.ModuleType("bpy")
    bpy._mgr_test_stub = True
    bpy.types = types.SimpleNamespace(
        Operator=_OperatorBase, Panel=object, AddonPreferences=object,
        PropertyGroup=object, UIList=object, Scene=object)
    bpy.props = types.SimpleNamespace(
        StringProperty=_Prop, BoolProperty=_Prop, IntProperty=_Prop,
        FloatProperty=_Prop, EnumProperty=_Prop, CollectionProperty=_Prop,
        PointerProperty=_Prop)
    utils = types.ModuleType("bpy.utils")
    previews = types.ModuleType("bpy.utils.previews")
    previews.new = lambda: {}
    previews.load = lambda *a, **k: 0
    previews.remove = lambda p: None
    utils.previews = previews
    utils.register_class = lambda c: None
    utils.unregister_class = lambda c: None
    bpy.utils = utils
    sys.modules["bpy.utils"] = utils
    sys.modules["bpy.utils.previews"] = previews

    bpy.app = types.SimpleNamespace(
        handlers=types.SimpleNamespace(
            depsgraph_update_post=[], load_post=[]),
        timers=types.SimpleNamespace(
            register=lambda *a, **k: None, unregister=lambda *a, **k: None),
        version_string="test-stub")
    bpy.data = types.SimpleNamespace(
        collections=types.SimpleNamespace(get=lambda n: None,
                                          new=lambda n: types.SimpleNamespace(name=n)),
        filepath="",
        objects=types.SimpleNamespace(get=lambda n: None),
        meshes=types.SimpleNamespace(get=lambda n: None),
        materials=types.SimpleNamespace(get=lambda n: None,
                                        new=lambda n: types.SimpleNamespace(name=n)),
        images=types.SimpleNamespace(get=lambda n: None))
    bpy.context = types.SimpleNamespace(
        scene=types.SimpleNamespace(cursor=types.SimpleNamespace(location=_Vec())),
        view_layer=types.SimpleNamespace(update=lambda: None),
        selected_objects=[], active_object=None, object=None,
        evaluated_depsgraph_get=lambda: object())
    bpy.ops = types.SimpleNamespace()
    sys.modules["bpy"] = bpy

    mathutils = types.ModuleType("mathutils")
    mathutils.Matrix = _Matrix
    mathutils.Vector = _Vec
    mathutils.Euler = _Vec
    sys.modules["mathutils"] = mathutils

    bmesh = types.ModuleType("bmesh")
    bmesh.new = lambda: None
    bmesh.ops = types.SimpleNamespace(convex_hull=lambda *a, **k: {},
                                      delete=lambda *a, **k: None,
                                      create_cube=lambda *a, **k: None)
    sys.modules["bmesh"] = bmesh
    return bpy


def import_addon():
    """Install stubs, put the addon on sys.path, and import the package."""
    install_bpy_stub()
    root = str(ADDON_DIR)
    if root not in sys.path:
        sys.path.insert(0, root)
    import mgr_level_editor as addon  # noqa: F401
    return addon


def load_tool_module(name, filename):
    """Load a tools/*.py module by path (for modules with heavy imports)."""
    import importlib.util
    path = TOOLS / filename
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_addon_module(name, relpath):
    import importlib.util
    path = ADDON_DIR / relpath
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
