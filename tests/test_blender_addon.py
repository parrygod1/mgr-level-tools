"""Headless Blender tests for the mgr_level_editor addon.

Run: blender --background --factory-startup --python \
    reversing/addon/tests/test_blender_addon.py

Opens the editor blend read-only (never saves it), uses a temp project
manifest + temp outputs, and exercises operators/panels/preview builders.
Exits nonzero (traceback) on the first failed assertion.
"""
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import addon_utils
import bmesh
import bpy

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))
from _test_support import ADDON_DIR, EDITOR, WORK  # noqa: E402


def check(cond, msg):
    if not cond:
        raise AssertionError(msg)


def select(objs):
    for ob in bpy.data.objects:
        ob.select_set(False)
    for ob in objs:
        ob.select_set(True)
    bpy.context.view_layer.objects.active = objs[0] if objs else None


class FakeLayout:
    def __init__(self):
        self.ops = []
        self.labels = []

    def operator(self, idname, **kw):
        self.ops.append(idname)

    def label(self, text="", icon=""):
        self.labels.append(text)

    def separator(self):
        pass

    def prop(self, *a, **k):
        pass

    def row(self, align=False):
        return self

    def box(self):
        return self


class StubPanel:
    pass


def draw_panel(cls, body=False):
    panel = StubPanel()
    panel.layout = FakeLayout()
    if body:
        panel._draw_body = lambda ctx: cls._draw_body(panel, ctx)
    cls.draw(panel, bpy.context)
    return panel.layout


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def cube_object(name, collection, location=(0, 0, 0)):
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    try:
        bmesh.ops.create_cube(bm, size=2.0)
    finally:
        bm.to_mesh(mesh)
        bm.free()
    mesh.update()
    ob = bpy.data.objects.new(name, mesh)
    collection.objects.link(ob)
    ob.location = location
    return ob


def main():
    addon_utils.enable("mgr_level_editor", default_set=True, persistent=True)
    import mgr_level_editor as addon
    from mgr_level_editor import areas, collision, items, newmesh_batch

    blend = EDITOR / "r301_custom_v7.blend"
    project_before = sha(addon.PROJECT)
    bpy.ops.wm.open_mainfile(filepath=str(blend))

    with tempfile.TemporaryDirectory(prefix="mgr_blender_test_") as td:
        tmp = Path(td)

        # --- preferences / havok path helper -------------------------------
        prefs = bpy.context.preferences.addons["mgr_level_editor"].preferences
        check(isinstance(prefs, addon.MGR_AddonPreferences), "prefs class")
        check(addon.havok_exe().exists(), f"default havok exe: {addon.havok_exe()}")

        # --- panels: no manual export buttons ------------------------------
        main_ops = draw_panel(addon.MGR_PT_panel).ops
        for gone in ("mgr.export_ly2", "mgr.export_phase", "mgr.export_collision",
                     "mgr.export_wmb", "mgr.export_items", "mgr.export_new_mesh"):
            check(gone not in main_ops, f"{gone} still in main panel: {main_ops}")
        for expected in ("mgr.build_install", "mgr.import_room",
                         "mgr.delete_prop", "mgr.add_box"):
            check(expected in main_ops, f"{expected} missing from main panel")

        item_layout = draw_panel(addon.MGR_PT_items, body=True)
        check(item_layout.ops == ["mgr.import_items", "mgr.add_item",
                                  "mgr.delete_item"], item_layout.ops)

        # stale items submodule (no marker_for) must not crash the panel
        saved_marker_for = items.marker_for
        del items.marker_for
        try:
            stale_layout = draw_panel(addon.MGR_PT_items, body=True)
            check(any("stale" in label for label in stale_layout.labels),
                  stale_layout.labels)
        finally:
            items.marker_for = saved_marker_for

        # --- area volumes import as solids, no wireframe modifier ----------
        psca = (EDITOR / "phase_edited/pe01_psca.bxm").read_bytes()
        info = areas.build_area_preview(psca, trigger_ids=(14,))
        coll = bpy.data.collections["MGR_Areas"]
        check(info["areas"] == len(coll.objects) == 15, info)
        check(info["triggers"] == 1, info)
        check(all(not ob.modifiers for ob in coll.objects),
              "area objects must not carry modifiers")
        trigger = next(ob for ob in coll.objects if ob.get("mgr_area_trigger"))
        check(trigger.display_type == "TEXTURED" and trigger.show_in_front,
              (trigger.display_type, trigger.show_in_front))
        check(all(len(ob.data.polygons) > 0 for ob in coll.objects), "empty area mesh")

        # --- collision styling ---------------------------------------------
        kind_for = collision.kind_for_object
        fake_ob = {"hk_direct": True}
        check(kind_for(fake_ob) == "direct", "direct kind")
        cube = cube_object("collision_style_cube",
                           bpy.context.scene.collection)
        cube["hk_direct"] = True
        check(collision.style_collision_object(cube) == "direct", "style kind")
        check(cube.display_type == "SOLID" and cube.show_wire, "collision display")
        check(cube.data.materials[0]["mgr_collision_kind"] == "direct",
              "collision material kind")
        bpy.data.objects.remove(cube, do_unlink=True)

        # --- pickups: import, add, risky guard, delete, export -------------
        created = items.import_items(replace=True)
        check(len(created) >= 9, f"imported pickups: {len(created)}")

        marker = items.add_item(598144365, room=769, location=(1.0, 2.0, 3.0))
        check(marker.get("mgr_item_src") == -1, "new marker src")
        check((marker.get("mgr_item_orig_x"), marker.get("mgr_item_orig_y"),
               marker.get("mgr_item_orig_z")) == (1.0, 3.0, -2.0),
              "blender->game conversion on add")

        extra_a = items.add_item(1977049061, room=769, location=(5.0, 5.0, 1.0))
        extra_b = items.add_item(506665947, room=769, location=(6.0, 5.0, 1.0))
        gizmo = extra_a.children[0]
        check(items.marker_for(gizmo) is extra_a, "marker_for gizmo")
        names = {extra_a.name, extra_b.name}
        select([gizmo, extra_b])
        bpy.ops.mgr.delete_item()
        check(all(n not in bpy.data.objects for n in names),
              f"multi delete failed: {names}")

        # risky alias blocked by the operator unless allowed
        scene = bpy.context.scene
        old_preset = scene.mgr_item_preset
        scene.mgr_item_preset = "747163277"  # EneLoop, UNUSED
        scene.mgr_item_allow_unused = False
        before = len([o for o in bpy.data.collections["MGR_Items"].objects
                      if o.type == "EMPTY" and "mgr_item_alias" in o])
        try:
            bpy.ops.mgr.add_item()
            raise AssertionError("risky add must be blocked")
        except RuntimeError:
            pass
        scene.mgr_item_allow_unused = True
        bpy.context.scene.cursor.location = (0.0, 0.0, 0.5)
        bpy.ops.mgr.add_item()
        after = len([o for o in bpy.data.collections["MGR_Items"].objects
                     if o.type == "EMPTY" and "mgr_item_alias" in o])
        check(after == before + 1, "risky add with allow toggle")
        scene.mgr_item_preset = old_preset
        scene.mgr_item_allow_unused = False
        select([o for o in bpy.data.objects if o.get("mgr_item_src") == -1
                and o.get("mgr_item_alias") == 747163277])
        bpy.ops.mgr.delete_item()

        # export to a temp file; unit count matches the live markers
        live = len([o for o in bpy.data.collections["MGR_Items"].objects
                    if o.type == "EMPTY" and "mgr_item_alias" in o])
        out_bxm = tmp / "pe01_ItemInsta.bxm"
        info = items.export_items(out_path=out_bxm)
        check(info["count"] == live, (info, live))
        tree = addon.bxm.build_tree(addon.bxm.parse(out_bxm.read_bytes()))
        check(len(items.units(tree)) == live, "exported unit count")

        # --- props: delete by handle, by mesh, multi-select -----------------
        real_project = addon.PROJECT
        tmp_project = tmp / "project.json"
        shutil.copy2(real_project, tmp_project)
        addon.PROJECT = tmp_project
        try:
            props_coll = bpy.data.collections["MGR_Props"]
            handles = [o for o in props_coll.objects
                       if o.type == "EMPTY" and "mgr_prop" in o]
            check(len(handles) >= 3, f"prop handles: {len(handles)}")

            child = handles[0].children[0]
            child_handle = handles[0].name
            select([child])
            bpy.ops.mgr.delete_prop()
            check(child_handle not in bpy.data.objects, "delete via child mesh")

            pair = [o for o in props_coll.objects
                    if o.type == "EMPTY" and "mgr_prop" in o][:2]
            pair_names = [o.name for o in pair]
            select(pair)
            bpy.ops.mgr.delete_prop()
            check(all(n not in bpy.data.objects for n in pair_names),
                  "multi delete props")

            select([])
            try:
                bpy.ops.mgr.delete_prop()
                raise AssertionError("empty delete must error")
            except RuntimeError as exc:
                check("select a prop handle" in str(exc), str(exc))
        finally:
            addon.PROJECT = real_project
        check(sha(real_project) == project_before, "real project.json mutated")

        # --- newmesh batch: collection export + prune ------------------------
        geo = bpy.data.collections.get("MGR_CustomGeometry")
        if geo is None:
            geo = bpy.data.collections.new("MGR_CustomGeometry")
            bpy.context.scene.collection.children.link(geo)
        mesh_ob = cube_object("r301_test_cube_blender", geo, (1.0, 2.0, 0.5))
        out_dir = tmp / "newmesh"
        batch_project = tmp / "batch_project.json"
        shutil.copy2(real_project, batch_project)
        info = newmesh_batch.export_tagged(out_dir, EDITOR / "road4.wmb",
                                           batch_project)
        check(info["count"] == 1 and info["names"] == ["r301_test_cube_blender"], info)
        spec_path = out_dir / "r301_test_cube_blender.json"
        check(spec_path.exists() and (out_dir / "r301_test_cube_blender.wmb").exists(),
              "batch outputs")
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
        check(spec["collision"]["half"] == [1.0, 1.0, 1.0], spec["collision"])

        mesh_ob.name = "TestGeometry01"  # no r301_ prefix required any more
        info = newmesh_batch.export_tagged(out_dir, EDITOR / "road4.wmb",
                                           batch_project)
        check(info["names"] == ["TestGeometry01"], info)
        check(info["removed"] == ["r301_test_cube_blender"], info)

        geo.objects.unlink(mesh_ob)
        info = newmesh_batch.export_tagged(out_dir, EDITOR / "road4.wmb",
                                           batch_project)
        check(info["count"] == 0 and info["removed"] == ["TestGeometry01"], info)
        check(not (out_dir / "TestGeometry01.json").exists(), "pruned spec")
        bpy.data.objects.remove(mesh_ob, do_unlink=True)

        # --- migrate_custom_boxes -------------------------------------------
        tools_dir = str(ADDON_DIR / "tools")
        if tools_dir not in sys.path:
            sys.path.insert(0, tools_dir)
        import migrate_custom_boxes as mig

        boxes = mig.read_boxes(str(WORK / "havok/custom_level.xml"))
        check(len(boxes) == 7, [b["name"] for b in boxes])
        dry = mig.migrate(str(WORK / "havok/custom_level.xml"), dry_run=True)
        check(dry["read"] == 7, dry)
        test_coll = bpy.data.collections.new("TmpTestBoxes")
        bpy.context.scene.collection.children.link(test_coll)
        added = mig.add_box("_hvk_unit_test", (0.0, 1.0, 2.0), (1.0, 2.0, 3.0),
                            test_coll)
        check(tuple(added.location) == (0.0, -2.0, 1.0), tuple(added.location))
        check(tuple(added.scale) == (1.0, 3.0, 2.0), tuple(added.scale))
        bpy.data.objects.remove(added, do_unlink=True)
        bpy.data.collections.remove(test_coll)

        # --- build operator via fake bpy (no real exports/saves/exe) ---------
        reports = []

        class FakeSelf:
            def report(self, level, msg):
                reports.append((set(level), msg))

        seen_ops = []
        saved = {}

        def fake_op(name):
            def call(*a, **k):
                seen_ops.append(name)
                return {"FINISHED"}
            return call

        fake_bpy = types.SimpleNamespace(
            data=types.SimpleNamespace(
                filepath="",
                collections=types.SimpleNamespace(
                    get=lambda n: object() if n in ("Collision", "MGR_Items")
                    else None)),
            ops=types.SimpleNamespace(
                mgr=types.SimpleNamespace(
                    export_wmb=fake_op("export_wmb"),
                    export_ly2=fake_op("export_ly2"),
                    export_phase=fake_op("export_phase"),
                    export_items=fake_op("export_items"),
                    export_collision=fake_op("export_collision")),
                wm=types.SimpleNamespace(
                    save_as_mainfile=lambda **k: seen_ops.append("save"))))
        fake_exe = tmp / "fake_converter.exe"
        fake_exe.write_bytes(b"fake")
        subprocess_calls = []

        class FakeProc:
            returncode = 0
            stdout = "ok"
            stderr = ""

        real_bpy = addon.bpy
        real_havok = addon.havok_exe
        real_batch = newmesh_batch.export_tagged
        real_run = subprocess.run
        addon.bpy = fake_bpy
        addon.havok_exe = lambda: fake_exe
        newmesh_batch.export_tagged = lambda *a, **k: {
            "count": 1, "names": ["r301_x"], "removed": [], "models": []}
        subprocess.run = lambda cmd, **kw: (subprocess_calls.append(
            [str(c) for c in cmd]), FakeProc())[1]
        try:
            result = addon.MGR_OT_build_install.execute(FakeSelf(), None)
            check(result == {"FINISHED"}, (result, reports))
            check(seen_ops == ["export_ly2", "export_phase", "export_items",
                               "export_collision"], seen_ops)
            check(len(subprocess_calls) == 1
                  and subprocess_calls[0][-2:] == ["--havok-exe", str(fake_exe)],
                  subprocess_calls)
            check(any("new meshes" in msg for _lvl, msg in reports), reports)

            addon.havok_exe = lambda: tmp / "missing.exe"
            seen_ops.clear()
            subprocess_calls.clear()
            result = addon.MGR_OT_build_install.execute(FakeSelf(), None)
            check(result == {"CANCELLED"}, result)
            check(not seen_ops and not subprocess_calls,
                  "missing exe must stop before exports")
            check(any("not found" in msg for _lvl, msg in reports), reports)
        finally:
            addon.bpy = real_bpy
            addon.havok_exe = real_havok
            newmesh_batch.export_tagged = real_batch
            subprocess.run = real_run

        # --- stale submodule purge -------------------------------------------
        fake_mod = types.ModuleType("mgr_level_editor.fake_test_module")
        sys.modules["mgr_level_editor.fake_test_module"] = fake_mod
        addon.fake_test_module = fake_mod
        addon._drop_stale_submodules()
        check("mgr_level_editor.fake_test_module" not in sys.modules, "purge sys.modules")
        check(not hasattr(addon, "fake_test_module"), "purge package attr")
        fresh = __import__("importlib").import_module("mgr_level_editor.items")
        check(hasattr(fresh, "marker_for"), "fresh items import")

    check(sha(addon.PROJECT) == project_before, "project.json mutated by tests")
    check(Path(bpy.data.filepath) == blend,
          f"blend path changed: {bpy.data.filepath}")
    print("ALL OK")


main()
