"""Headless Blender tests for the mgr_level_editor addon.

Run: blender --background --factory-startup --python \
    reversing/addon/tests/test_blender_addon.py

Opens the editor blend read-only (never saves it), uses a temp project
manifest + temp outputs, and exercises operators/panels/preview builders.
Exits nonzero (traceback) on the first failed assertion.
"""
import hashlib
import inspect
import json
import math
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

    def column(self):
        return self

    def split(self, factor=0.5):
        return self

    def template_list(self, *a, **k):
        pass

    def template_icon(self, *a, **k):
        pass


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
    from mgr_level_editor import (areas, collision, game_source, items,
                                  newmesh_batch)

    blend = EDITOR / "r301_custom_v7.blend"
    project_before = sha(addon.PROJECT)
    bpy.ops.wm.open_mainfile(filepath=str(blend))

    with tempfile.TemporaryDirectory(prefix="mgr_blender_test_") as td:
        tmp = Path(td)

        # --- preferences / havok path helper -------------------------------
        prefs = bpy.context.preferences.addons["mgr_level_editor"].preferences
        check(isinstance(prefs, addon.MGR_AddonPreferences), "prefs class")
        check(addon.havok_exe().exists(), f"default havok exe: {addon.havok_exe()}")

        # --- panels: one import button, no manual export/fixup buttons -----
        main_layout = draw_panel(addon.MGR_PT_panel)
        main_ops = main_layout.ops
        check(main_ops == ["mgr.build_install", "mgr.check_project",
                           "mgr.import_all", "mgr.stamp_material",
                           "mgr.duplicate_prop", "mgr.delete_prop",
                           "mgr.add_box"], main_ops)
        # prop-handle conversion and enemy previews are automatic on import
        check("mgr.convert_prop_roots" not in main_ops
              and "mgr.refresh_enemy_previews" not in main_ops, main_ops)
        for gone_label in ("Havok:", "not found", "set the path in Addon Preferences",
                           "reads the installed build", "existing collections are kept"):
            check(gone_label not in main_layout.labels,
                  f"{gone_label!r} still in main panel: {main_layout.labels}")
        check(not any(label.startswith("root:") for label in main_layout.labels),
              main_layout.labels)
        check(not hasattr(addon, "MGR_OT_catalog_debug"),
              "catalog debug operator still registered in module")
        catalog_source = inspect.getsource(addon.MGR_PT_prop_catalog._draw_body)
        check("mgr.catalog_debug" not in catalog_source, "catalog debug button remains")
        check("Search by id, name or tag" not in catalog_source,
              "catalog search hint remains")
        check("bl_info['version']" not in catalog_source,
              "addon version still shown in prop counter")
        check("mgr_catalog_addable_only" not in catalog_source,
              "Ready toggle still drawn in catalog panel")
        check(not hasattr(bpy.types.Scene, "mgr_catalog_addable_only"),
              "Ready scene property still registered")
        check(addon.MGR_PT_items.bl_label == "MGR Pickups",
              addon.MGR_PT_items.bl_label)

        # catalog filtering: unplaceable rows always hidden; cached state
        fake_items = [
            types.SimpleNamespace(ident="ba0001", label="Bridge",
                                  category="ba", search="ba0001 bridge stage",
                                  addable=False),
            types.SimpleNamespace(ident="bm0002", label="Bridge Two",
                                  category="bm", search="bm0002 bridge stage",
                                  addable=True),
            types.SimpleNamespace(ident="wp0003", label="Gun",
                                  category="wp", search="wp0003 gun weapon",
                                  addable=True),
        ]
        fake_scene = types.SimpleNamespace(
            name="FakeCatalogScene", mgr_catalog_items=fake_items,
            mgr_catalog_query="bridge", mgr_catalog_category="ALL",
            mgr_catalog_index=1)
        addon._invalidate_catalog_index()
        matched, match_count = addon._catalog_match_state(fake_scene)
        check(matched == [False, True, False] and match_count == 1,
              (matched, match_count))
        check([addon._item_matches(it, addon._query_terms(fake_scene), "ALL")
               for it in fake_items] == matched, "match state diverges from _item_matches")
        cached_matched, _cached_count = addon._catalog_match_state(fake_scene)
        check(cached_matched is matched, "catalog match state not cached")
        check(addon._selected_catalog_item(fake_scene) is fake_items[1],
              "selected catalog item")
        fake_scene.mgr_catalog_index = 0
        check(addon._selected_catalog_item(fake_scene) is None,
              "unplaceable item must not be selectable")
        check(addon._thumbnail_icon(
            types.SimpleNamespace(ident="nope_thumb_cache")) == 0,
            "missing thumbnail icon")
        check(addon._THUMB_ICONS.get("prop_nope_thumb_cache") == 0,
              "missing thumbnail not cached")
        for gone in ("mgr.export_ly2", "mgr.export_phase", "mgr.export_collision",
                     "mgr.export_wmb", "mgr.export_items", "mgr.export_new_mesh",
                     "mgr.import_room", "mgr.import_props", "mgr.import_phase",
                     "mgr.import_areas", "mgr.import_collision", "mgr.import_items",
                     "mgr.group_props", "mgr.fix_prop_transforms",
                     "mgr.toggle_prop_variants", "mgr.restyle_markers"):
            check(gone not in main_ops, f"{gone} still in main panel: {main_ops}")

        item_layout = draw_panel(addon.MGR_PT_items, body=True)
        check(item_layout.ops == ["mgr.add_item", "mgr.delete_item"],
              item_layout.ops)
        check("769 = r301, 770 = r302" not in item_layout.labels,
              item_layout.labels)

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

        # --- phase markers: arrow rotation from stored yaw ------------------
        before_colls = set(bpy.data.collections)
        made = addon._import_phase_markers(
            EDITOR / "phase/pe01_EnemySet.bxm",
            EDITOR / "phase/pe01_sub.bxm",
            EDITOR / "phase/pe01_pos.bxm")
        check(made > 0, made)
        new_coll = next(c for c in bpy.data.collections
                        if c not in before_colls)
        try:
            by_id = {str(o.get("mgr_id")): o for o in new_coll.objects}
            start = by_id["PE01_START"]          # fixture yaw 180 degrees
            check(abs((start.rotation_euler.z + math.pi) % (2 * math.pi)
                      - math.pi) < 1e-3,
                  ("PE01_START rot", tuple(start.rotation_euler)))
            check(abs(start["mgr_yaw"] - math.pi) < 1e-6, start["mgr_yaw"])
            end = by_id["PE01_END"]              # fixture yaw -135 degrees
            check(abs(end.rotation_euler.z - math.pi / 4) < 1e-4,
                  ("PE01_END rot", tuple(end.rotation_euler)))
            enemy0 = next(o for o in new_coll.objects
                          if o.get("mgr_kind") == "enemy"
                          and o.get("mgr_index") == 0)
            check(abs((enemy0.rotation_euler.z + math.pi) % (2 * math.pi)
                      - math.pi) < 1e-3,
                  ("enemy0 rot", tuple(enemy0.rotation_euler)))
        finally:
            for ob in list(new_coll.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            bpy.data.collections.remove(new_coll)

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

        # --- enemies: catalog, add/delete, EnemySet export ------------------
        from mgr_level_editor import enemies, phase
        scene = bpy.context.scene
        phase_coll = bpy.data.collections["MGR_Phase"]
        filled = enemies.backfill_markers()
        check(filled == 8, f"enemy backfill: {filled}")
        old0 = next(o for o in phase_coll.objects if o.get("mgr_index") == 0)
        check(str(old0.get("mgr_enemy_type")) == "0", old0.get("mgr_enemy_type"))
        check(old0.get("mgr_enemy_src") == 0, old0.get("mgr_enemy_src"))

        check(enemies.catalog_exists(), "enemy catalog file")
        count = enemies.populate_scene(scene)
        check(count == 49, f"enemy catalog rows: {count}")
        check(scene.mgr_enemy_loaded, "enemy catalog loaded flag")

        enemy_layout = draw_panel(addon.MGR_PT_enemies, body=True)
        check(enemy_layout.ops == ["mgr.enemy_add", "mgr.enemy_delete"],
              enemy_layout.ops)

        idx = next(i for i, it in enumerate(scene.mgr_enemy_items)
                   if it.ident == "em0030")
        scene.mgr_enemy_index = idx
        scene.mgr_enemy_group = "0:0"
        scene.mgr_enemy_set_type = 0
        scene.mgr_enemy_yaw = 0.5
        scene.mgr_enemy_drop_floor = False
        scene.mgr_enemy_hp = -1
        scene.cursor.location = (7.0, -9.0, 0.05)
        before = len([o for o in phase_coll.objects
                      if o.get("mgr_kind") == "enemy"])
        bpy.ops.mgr.enemy_add()
        new_marker = bpy.context.active_object
        check(new_marker.get("mgr_kind") == "enemy", "enemy add marker")
        check(new_marker.get("mgr_enemy_src") == -1, "new enemy src")
        check(new_marker.get("mgr_enemy_id") == "131120", "new enemy id")
        check(new_marker.get("mgr_enemy_model") == "em0030", "new enemy model")
        check(new_marker.get("mgr_enemy_group") == "GROUP_00", "new enemy group")
        check(new_marker.get("mgr_enemy_type") == "0", "new enemy settype")
        check(abs(new_marker.rotation_euler.z - (0.5 + math.pi)) < 1e-6,
              "new enemy yaw")
        enemy_previews = [c for c in new_marker.children_recursive
                          if c.get("mgr_enemy_preview")]
        check(len(enemy_previews) == 1, len(enemy_previews))
        after = len([o for o in phase_coll.objects
                     if o.get("mgr_kind") == "enemy"])
        check(after == before + 1, (before, after))

        blob = enemies.export_enemy_set()
        rows = phase.read_enemies(blob)
        check(len(rows) == 9, f"enemy export rows: {len(rows)}")
        check(rows[3]["set_no"] == 3 and rows[3]["id"] == "131120", rows[3])
        check(rows[3]["group"] == "GROUP_00", rows[3])
        check(rows[0]["pos"][0] > 10.0, rows[0])  # custom session position kept

        new_name = new_marker.name
        select([new_marker])
        bpy.ops.mgr.enemy_delete()
        check(new_name not in bpy.data.objects, "enemy delete")
        rows = phase.read_enemies(enemies.export_enemy_set())
        check(len(rows) == 8, f"enemy export after delete: {len(rows)}")

        # --- props: delete by handle, by mesh, multi-select -----------------
        real_project = addon.PROJECT
        tmp_project = tmp / "project.json"
        shutil.copy2(real_project, tmp_project)
        addon.PROJECT = tmp_project
        try:
            props_coll = bpy.data.collections["MGR_Props"]
            # Handles are invisible box roots in current scenes (legacy
            # scenes may still carry axis empties; accept either).
            handles = sorted(
                (o for o in props_coll.objects
                 if o.get("mgr_prop_root")
                 or (o.type == "EMPTY" and "mgr_prop" in o)),
                key=lambda o: o.name)
            check(len(handles) >= 3, f"prop handles: {len(handles)}")
            check(all(o.get("mgr_prop_root") for o in handles),
                  "current session handles must be box roots, not empties")

            child = handles[0].children[0]
            child_handle = handles[0].name
            select([child])
            bpy.ops.mgr.delete_prop()
            check(child_handle not in bpy.data.objects, "delete via child mesh")

            pair = [o for o in props_coll.objects
                    if o.get("mgr_prop_root")
                    or (o.type == "EMPTY" and "mgr_prop" in o)][:2]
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

        # --- unified import fixups: group, yaw/snap, hide variants ----------
        tmp_coll = bpy.data.collections.new("TmpImportFixup")
        bpy.context.scene.collection.children.link(tmp_coll)
        try:
            loose_a = cube_object("tmp_prop_a", tmp_coll, (1.0, 2.0, 3.0))
            loose_a["mgr_prop"] = "tmpprop"
            loose_a["mgr_instance"] = 0
            loose_b = cube_object("tmp_prop_b", tmp_coll, (1.0, 2.0, 3.0))
            loose_b["mgr_prop"] = "tmpprop"
            loose_b["mgr_instance"] = 0
            loose_b["mgr_variant"] = True
            bpy.context.view_layer.update()
            grouped = addon._group_prop_instances(tmp_coll)
            check(grouped == 1, grouped)
            bpy.context.view_layer.update()
            handle = next(o for o in tmp_coll.objects
                          if o.get("mgr_prop_root"))
            check(handle.type == "MESH" and handle.hide_render
                  and handle.display_type == "WIRE", "invisible box root")
            check(not handle.hide_select, "box root must stay selectable")
            check(len(handle.children) == 2, [c.name for c in handle.children])
            fixed = addon._normalize_prop_handles(tmp_coll)
            check(fixed == 1, fixed)
            # elevation is authored data: normalizing must not move the handle
            check(abs(handle.location.z - 3.0) < 1e-6, tuple(handle.location))
            check(abs(handle.location.x - 1.0) < 1e-6
                  and abs(handle.location.y - 2.0) < 1e-6, tuple(handle.location))
            check(abs(handle.rotation_euler.y) < 1e-6
                  and abs(handle.rotation_euler.x - 1.5707963) < 1e-4,
                  tuple(handle.rotation_euler))
            check(all(c.hide_select for c in handle.children),
                  "prop children must stay unselectable")
            hidden = addon._hide_prop_variants(tmp_coll)
            check(hidden == 1, hidden)
            check(loose_b.hide_get() and not loose_b.hide_viewport,
                  "variant must be eye-hidden only")
            check(not loose_a.hide_get(), "non-variant must stay visible")
        finally:
            for ob in list(tmp_coll.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            bpy.data.collections.remove(tmp_coll)

        # --- custom collision boxes recreated as editable cubes ------------
        box_coll = bpy.data.collections.get("CustomBoxes")
        if box_coll is None:
            box_coll = bpy.data.collections.new("CustomBoxes")
            bpy.context.scene.collection.children.link(box_coll)
        made = addon._import_custom_boxes(
            [{"name": "unit_ground", "hk_name": "_hvk_unit_ground",
              "center": [1.0, 2.0, 3.0], "half": [4.0, 0.5, 6.0]}],
            collection_name=box_coll.name)
        check(made == 1, made)
        box = bpy.data.objects["unit_ground"]
        check(tuple(round(v, 3) for v in box.location) == (1.0, -3.0, 2.0),
              tuple(box.location))
        check(tuple(round(v, 3) for v in box.scale) == (4.0, 6.0, 0.5),
              tuple(box.scale))
        check(box.get("hk_name") == "_hvk_unit_ground", box.get("hk_name"))
        check(box.display_type == "SOLID" and box.show_wire, "box styling")
        check(addon._import_custom_boxes(
            [{"name": "unit_ground", "hk_name": "_hvk_unit_ground",
              "center": [0, 0, 0], "half": [1, 1, 1]}],
            collection_name=box_coll.name) == 0, "duplicate box added")
        bpy.data.objects.remove(box, do_unlink=True)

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

        # --- unified import on an already-imported scene is a safe no-op --
        def stage_counts():
            counts = {}
            for name in ("MGR_Level", "MGR_Props", "MGR_Phase", "MGR_Areas",
                         "Collision", "MGR_Items"):
                coll = bpy.data.collections.get(name)
                counts[name] = len(coll.all_objects) if coll else None
            return counts

        before_counts = stage_counts()
        check(all(v for v in before_counts.values()), before_counts)

        # import_all resolves its sources first; stub the build reader so the
        # test never touches the 1.1 GB CPK or the loose room DAT.
        real_source = game_source
        calls = []
        placeholder = {k: "unused" for k in
                       ("scr", "ly2", "wtb", "enemies", "sub", "trig",
                        "psca", "items", "collision")}

        class FakeSource:
            @staticmethod
            def resolve(source="INSTALLED", converter=None):
                calls.append(source)
                return {"origin": "installed",
                        "report": ["room: test", "phase: test"],
                        "paths": dict(placeholder)}

        class BrokenSource:
            @staticmethod
            def resolve(source="INSTALLED", converter=None):
                raise RuntimeError("no installed build")

        addon.game_source = FakeSource
        try:
            result = bpy.ops.mgr.import_all()
            check(result == {"FINISHED"}, result)
            check(calls == ["INSTALLED"], calls)
            check(stage_counts() == before_counts,
                  (before_counts, stage_counts()))

            addon.game_source = BrokenSource
            try:
                bpy.ops.mgr.import_all()
                raise AssertionError("broken source must cancel")
            except RuntimeError as exc:
                check("cannot read level source" in str(exc), str(exc))
        finally:
            addon.game_source = real_source

    check(sha(addon.PROJECT) == project_before, "project.json mutated by tests")
    check(Path(bpy.data.filepath) == blend,
          f"blend path changed: {bpy.data.filepath}")
    print("ALL OK")


main()
