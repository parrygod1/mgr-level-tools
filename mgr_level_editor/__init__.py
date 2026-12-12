bl_info = {
    "name": "MGR Level Editor",
    "author": "custom tooling",
    "version": (0, 3, 8),
    "blender": (5, 3, 0),
    "description": "Metal Gear Rising level authoring helpers (scene, prop catalog, collision, export)",
    "category": "Import-Export",
}

import json
import math
import subprocess
import sys
from pathlib import Path

import bmesh
import bpy
import bpy.utils.previews

from .markers import MARKER_STYLES

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
ADDON_DIR = ROOT / "reversing/addon"
ADDON_TOOLS = ADDON_DIR / "tools"
CATALOG_DIR = ADDON_DIR / "catalog"
TOOLS = ROOT / "reversing/level-structure/tools"
WORK = ROOT / "reversing/level-structure/work"
PROJECT = WORK / "editor/project.json"
GAME_DIR = Path("D:/Games/MGR_ModCopy")
PROPS_DIR = CATALOG_DIR / "props"
PY = sys.executable

CATALOG_CATEGORIES = (
    ("ALL", "All props", "Every extracted model"),
    ("stage", "Stage props", "ba / bh / bm props"),
    ("char", "Characters", "em / pl actors (skinned)"),
    ("weapon", "Weapons", "wp models"),
    ("ba", "ba", "Stage props: ba"),
    ("bh", "bh", "Stage props: bh"),
    ("bm", "bm", "Stage props: bm"),
    ("em", "em", "Enemies / NPCs"),
    ("pl", "pl", "Player / NPC bodies"),
    ("wp", "wp", "Weapons"),
    ("it", "it", "Items"),
    ("et", "et", "Effects / misc"),
    ("other", "Other", "it / et models"),
)

_PREVIEWS = None
_LOAD_TIMER = None
_POPULATE_ERROR = None
_THUMB_ICONS = {}
_CATALOG_INDEX = {"key": None, "groups": {}}
_CATALOG_FILTER = {"key": None, "matched": [], "count": 0}
_CATALOG_INDEX_VERSION = 0


def run(script, *args):
    cmd = [PY, str(TOOLS / script), *map(str, args)]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(ROOT))
    print(proc.stdout)
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr[-2000:] or f"{script} failed")
    return proc.stdout


class MGR_OT_export_ly2(bpy.types.Operator):
    bl_idname = "mgr.export_ly2"
    bl_label = "Export LY2 Props"

    template: bpy.props.StringProperty(
        name="Template LY2", subtype="FILE_PATH",
        default=str(WORK / "rooms/clean_r301/r301.ly2"))
    out: bpy.props.StringProperty(
        name="Output LY2", subtype="FILE_PATH",
        default=str(WORK / "editor/r301_edited.ly2"))

    def execute(self, context):
        from .ly2_write import build_ly2
        from . import project
        bpy.context.view_layer.update()
        coll = bpy.data.collections.get("MGR_Props")
        if coll is None:
            self.report({"ERROR"}, "no MGR_Props collection")
            return {"CANCELLED"}

        instances = {}
        entries = []
        for ob in coll.objects:
            if ob.type not in ("EMPTY", "MESH"):
                continue
            if "mgr_prop" not in ob or "mgr_instance" not in ob:
                continue
            key = (str(ob["mgr_prop"]), int(ob["mgr_instance"]))
            instances.setdefault(key, []).append(ob)
            entries.append({"id": str(ob["mgr_id"]) if ob.get("mgr_id") else None,
                            "type": ob.type, "root": bool(ob.get("mgr_prop_root")),
                            "group": key[0], "instance": key[1]})

        manifest = project.load(PROJECT)
        plan = project.plan_export(entries, manifest)
        if plan["errors"]:
            for line in plan["errors"]:
                print("MGR ERROR", line)
            self.report({"ERROR"}, plan["errors"][0])
            return {"CANCELLED"}

        for rec in manifest["objects"].values():
            if rec.get("kind") == "prop":
                rec["present"] = False

        scene = {}
        for key, ident in plan["bindings"].items():
            obs = instances[key]
            handle = next((o for o in obs if o.get("mgr_prop_root")),
                          next((o for o in obs if o.type == "EMPTY"), obs[0]))
            for o in obs:
                o["mgr_id"] = ident
            loc, rot, scale = handle.matrix_world.decompose()
            scene[key] = ((loc.x, loc.z, -loc.y),
                          (scale.x, scale.z, scale.y), rot.to_euler().z)
            project.bind(manifest, ident,
                         {"kind": "prop", "group": key[0],
                          "instance": key[1], "present": True})
        project.save(PROJECT, manifest)

        data = open(self.template, "rb").read()
        out = build_ly2(data, scene)
        open(self.out, "wb").write(out)
        self.report({"INFO"}, f"wrote {len(scene)} LY2 instances "
                              f"({len(plan['new_ids'])} new ids)")
        return {"FINISHED"}


class MGR_OT_duplicate_prop(bpy.types.Operator):
    bl_idname = "mgr.duplicate_prop"
    bl_label = "Duplicate Selected Props"

    def execute(self, context):
        from . import project
        coll = bpy.data.collections.get("MGR_Props")
        if coll is None:
            return {"CANCELLED"}
        manifest = project.load(PROJECT)
        max_idx = {}
        for ob in coll.objects:
            if ob.type == "EMPTY" and "mgr_prop" in ob:
                p = ob["mgr_prop"]
                max_idx[p] = max(max_idx.get(p, -1), int(ob["mgr_instance"]))
        made = 0
        for ob in list(context.selected_objects):
            if ob.type != "EMPTY" or "mgr_prop" not in ob:
                continue
            prop = ob["mgr_prop"]
            idx = max_idx.get(prop, -1) + 1
            max_idx[prop] = idx
            emp = ob.copy()
            coll.objects.link(emp)
            emp["mgr_instance"] = idx
            emp.location = (ob.location.x + 2.0, ob.location.y, ob.location.z)
            ident = project.mint(manifest, "prop")
            project.bind(manifest, ident,
                         {"kind": "prop", "group": str(prop), "instance": idx,
                          "present": True})
            emp["mgr_id"] = ident
            for child in ob.children:
                new = child.copy()
                coll.objects.link(new)
                new.parent = emp
                new.matrix_parent_inverse = child.matrix_parent_inverse.copy()
                new["mgr_instance"] = idx
                new["mgr_id"] = ident
                new.hide_select = True
            made += 1
        project.save(PROJECT, manifest)
        self.report({"INFO"}, f"duplicated {made} props")
        return {"FINISHED"}


def prop_marker(ob):
    """Walk up from a prop mesh (or the root itself) to its prop root."""
    while ob is not None:
        if ob.get("mgr_prop_root") or (ob.type == "EMPTY" and "mgr_prop" in ob):
            return ob
        ob = ob.parent
    return None


class MGR_OT_delete_prop(bpy.types.Operator):
    bl_idname = "mgr.delete_prop"
    bl_label = "Delete Selected Props"
    bl_description = ("Delete every selected prop instance (handle empty or "
                      "any of its meshes)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import project
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError:
                pass
        markers = {}
        candidates = list(context.selected_objects)
        if context.active_object is not None:
            candidates.append(context.active_object)
        for ob in candidates:
            marker = prop_marker(ob)
            if marker is not None:
                markers[marker.name] = marker
        if not markers:
            self.report({"ERROR"},
                        "select a prop handle (axis empty) or one of its meshes")
            return {"CANCELLED"}
        manifest = project.load(PROJECT)
        removed = []
        for name in list(markers):
            ob = bpy.data.objects.get(name)
            if ob is None:
                continue
            ident = ob.get("mgr_id")
            if ident:
                project.forget(manifest, str(ident))
            for child in list(ob.children_recursive):
                cid = child.get("mgr_id")
                if cid:
                    project.forget(manifest, str(cid))
                bpy.data.objects.remove(child, do_unlink=True)
            bpy.data.objects.remove(ob, do_unlink=True)
            removed.append(name)
        project.save(PROJECT, manifest)
        self.report({"INFO"}, f"deleted {len(removed)} props")
        return {"FINISHED"}


def _selected_phase_marker(context):
    """The enemy/spawn marker behind the active or any selected object."""
    from . import enemy_preview as _ep  # noqa: F401  (keeps import warm)
    candidates = []
    if context.active_object is not None:
        candidates.append(context.active_object)
    candidates.extend(context.selected_objects)
    for ob in candidates:
        node = ob
        while node is not None:
            if node.get("mgr_kind") in ("enemy", "spawn"):
                return node
            node = node.parent
    return None


class MGR_OT_refresh_enemy_previews(bpy.types.Operator):
    bl_idname = "mgr.refresh_enemy_previews"
    bl_label = "Refresh Enemy Previews"
    bl_description = ("Show the model each enemy spawn actually spawns "
                      "(visual preview only, never exported)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import enemy_preview
        markers, meshes = enemy_preview.refresh_all()
        self.report({"INFO"}, f"enemy previews: {meshes} meshes on "
                              f"{markers} markers")
        return {"FINISHED"}


class MGR_OT_apply_enemy_preview(bpy.types.Operator):
    bl_idname = "mgr.apply_enemy_preview"
    bl_label = "Apply Preview Model"
    bl_description = ("Build the visual model named in the selected "
                      "enemy/spawn marker's Model field (display only)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import enemy_preview
        marker = _selected_phase_marker(context)
        if marker is None:
            self.report({"ERROR"}, "select an enemy or spawn marker first")
            return {"CANCELLED"}
        model = str(marker.get("mgr_preview_model")
                    or marker.get("mgr_enemy_model") or "").strip().lower()
        if not model:
            self.report({"ERROR"}, "set a model id first (e.g. em0140)")
            return {"CANCELLED"}
        made = enemy_preview.build_preview(marker, model)
        if not made:
            self.report({"ERROR"}, f"no loadable mesh for model {model}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"{marker.name}: preview {model} ({made} meshes)")
        return {"FINISHED"}


class MGR_OT_toggle_enemy_preview(bpy.types.Operator):
    bl_idname = "mgr.toggle_enemy_preview"
    bl_label = "Toggle Preview Visibility"
    bl_description = "Show/hide the selected marker's model preview in renders"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import enemy_preview
        marker = _selected_phase_marker(context)
        if marker is None:
            self.report({"ERROR"}, "select an enemy or spawn marker first")
            return {"CANCELLED"}
        visible = not bool(marker.get("mgr_enemy_preview_on", 0))
        enemy_preview.set_preview_visible(marker, visible)
        self.report({"INFO"}, f"{marker.name}: preview "
                              f"{'visible' if visible else 'hidden'}")
        return {"FINISHED"}


class MGR_OT_convert_prop_roots(bpy.types.Operator):
    bl_idname = "mgr.convert_prop_roots"
    bl_label = "Convert Prop Handles"
    bl_description = ("Replace legacy axis empties with invisible box roots "
                      "that are easy to select (existing positions untouched)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import prop_roots
        made = prop_roots.upgrade_all()
        self.report({"INFO"}, f"converted {made} prop handle(s)")
        return {"FINISHED"}


def _group_prop_instances(coll=None):
    """Parent each LY2 prop instance's meshes under one selectable empty.

    Returns the number of new empties created. Instances imported already
    grouped (or added from the catalog) are left untouched.
    """
    if coll is None:
        coll = bpy.data.collections.get("MGR_Props")
    if coll is None:
        return 0
    groups = {}
    for ob in coll.objects:
        if ob.type == "MESH" and "mgr_prop" in ob and "mgr_instance" in ob:
            groups.setdefault((ob["mgr_prop"], int(ob["mgr_instance"])), []).append(ob)
    made = 0
    for (prop, idx), obs in groups.items():
        if obs[0].parent and "mgr_prop" in obs[0].parent:
            continue
        emp = bpy.data.objects.new(f"{prop}_{idx}", None)
        coll.objects.link(emp)
        emp.matrix_world = obs[0].matrix_world.copy()
        emp["mgr_prop"] = prop
        emp["mgr_instance"] = idx
        ident = obs[0].get("mgr_id")
        if ident:
            emp["mgr_id"] = ident
        inv = emp.matrix_world.inverted()
        for ob in obs:
            ob.parent = emp
            ob.matrix_parent_inverse = inv
        from . import prop_roots
        prop_roots.upgrade(emp)
        made += 1
    return made


def _normalize_prop_handles(coll=None):
    """Make prop roots yaw-only boxes, with unselectable children.

    The instance position is authored data (props sit on bridges, rooftops,
    etc.), so this must never move the root. LY2 stores only a yaw
    rotation: keep the imported (90deg, 0, yaw) base and clear any tilt.
    Legacy empty handles are upgraded to the new invisible box root here.
    """
    from . import prop_roots
    if coll is None:
        coll = bpy.data.collections.get("MGR_Props")
    if coll is None:
        return 0
    bpy.context.view_layer.update()
    fixed = 0
    for ob in list(coll.objects):
        if "mgr_prop" not in ob or (ob.type != "EMPTY"
                                    and not ob.get(prop_roots.ROOT_KEY)):
            continue
        root = ob if ob.get(prop_roots.ROOT_KEY) else prop_roots.upgrade(ob)
        if root is None:
            continue
        e = root.matrix_world.to_euler()
        root.rotation_mode = "XYZ"
        root.rotation_euler = (math.radians(90), 0.0, e.z)
        prop_roots.style(root)
        for child in root.children:
            child.hide_select = True
        fixed += 1
    bpy.context.view_layer.update()
    return fixed


def _hide_prop_variants(coll=None):
    """Hide every tagged variant mesh in the viewport (eye icon only).

    Destroyed/duplicate/alternate meshes stay hidden by default; reveal
    individual ones with the Outliner eye icon or H/Alt+H.
    """
    from .props import hide_variant_viewport
    if coll is None:
        coll = bpy.data.collections.get("MGR_Props")
    if coll is None:
        return 0
    objs = [o for o in coll.all_objects if o.get("mgr_variant")]
    for ob in objs:
        ob.hide_render = False
        hide_variant_viewport(ob, True)
    return len(objs)


def _marker_material(kind):
    """Return the shared material for a marker kind, restyled in place."""
    style = MARKER_STYLES[kind]
    color = tuple(style["color"])
    name = f"MGR_{kind}"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.metallic = 0.0
    mat.roughness = 0.7
    mat.use_backface_culling = False
    tree = mat.node_tree
    if tree is None:
        mat.use_nodes = True
        tree = mat.node_tree
    if tree is not None:
        tree.nodes.clear()
        out = tree.nodes.new("ShaderNodeOutputMaterial")
        out.location = (320, 0)
        bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (0, 0)
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = 0.0
        bsdf.inputs["Roughness"].default_value = 0.7
        for socket_name in ("Specular IOR Level", "Specular"):
            socket = bsdf.inputs.get(socket_name)
            if socket is not None:
                socket.default_value = 0.0
        for socket_name in ("Emission Color", "Emission"):
            socket = bsdf.inputs.get(socket_name)
            if socket is not None:
                socket.default_value = color
                break
        strength = bsdf.inputs.get("Emission Strength")
        if strength is not None:
            strength.default_value = style["emission"]
        tree.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat["mgr_marker_kind"] = kind
    mat["mgr_marker_color"] = list(color)
    return mat


def _apply_marker_style(ob, style_kind=None):
    """Force a phase marker object to its palette color in every viewport mode."""
    style_kind = style_kind or ob.get("mgr_marker_style") or ob.get("mgr_kind")
    style = MARKER_STYLES.get(style_kind)
    if style is None:
        return False
    mat = _marker_material(style_kind)
    if ob.data is not None:
        if ob.data.materials:
            ob.data.materials[0] = mat
        else:
            ob.data.materials.append(mat)
    ob.color = style["color"]
    ob.display_type = "SOLID"
    ob.show_name = True
    ob.show_wire = True
    return True


def _restyle_markers():
    count = 0
    for ob in bpy.data.objects:
        if ob.type == "MESH" and ob.get("mgr_kind") in MARKER_STYLES:
            if _apply_marker_style(ob):
                count += 1
    return count


def _import_phase_markers(enemy_path, sub_path, trig_path):
    """Create the MGR_Phase collection from the edited phase BXM files.

    Existing markers are restyled first so a re-import in the same scene
    keeps the shared palette colors.
    """
    from .phase import read_enemies, read_spawns, read_triggers
    _restyle_markers()
    coll = bpy.data.collections.new("MGR_Phase")
    bpy.context.scene.collection.children.link(coll)

    cubes = {}

    def cube_mesh(kind):
        if kind in cubes:
            return cubes[kind]
        me = bpy.data.meshes.new(f"MGR_{kind}")
        v = [(-.5, -.5, -.5), (.5, -.5, -.5), (.5, .5, -.5), (-.5, .5, -.5),
             (-.5, -.5, .5), (.5, -.5, .5), (.5, .5, .5), (-.5, .5, .5),
             # forward arrow along +Y
             (-.08, .5, -.08), (.08, .5, -.08), (.08, 1.1, -.08), (-.08, 1.1, -.08),
             (-.08, .5, .08), (.08, .5, .08), (.08, 1.1, .08), (-.08, 1.1, .08),
             (-.3, 1.1, -.3), (.3, 1.1, -.3), (.3, 1.1, .3), (-.3, 1.1, .3),
             (0, 1.6, 0)]
        f = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
             (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
             (8, 9, 10, 11), (9, 13, 14, 10),
             (13, 12, 15, 14), (12, 8, 11, 15),
             (16, 17, 20), (17, 18, 20), (18, 19, 20), (19, 16, 20),
             (16, 19, 18, 17)]
        me.from_pydata(v, [], f)
        me.update()
        me.materials.append(_marker_material(kind))
        cubes[kind] = me
        return me

    def add(name, kind, idx, pos, ident, style_kind=None, props=None, yaw=0.0):
        style_kind = style_kind or kind
        ob = bpy.data.objects.new(name, cube_mesh(style_kind))
        ob.scale = (MARKER_STYLES[style_kind]["size"],) * 3
        ob.location = (pos[0], -pos[2], pos[1])
        # The marker arrow points along local +Y (Blender), which is game -Z
        # at zero rotation. Game actors face +Z at yaw 0 with forward
        # (sin(yaw), 0, cos(yaw)), so the Blender Z rotation is yaw + pi.
        ob.rotation_euler = (0.0, 0.0, float(yaw) + math.pi)
        coll.objects.link(ob)
        ob["mgr_kind"] = kind
        ob["mgr_marker_style"] = style_kind
        ob["mgr_index"] = idx
        ob["mgr_id"] = str(ident)
        ob["mgr_yaw"] = float(yaw)
        for key, value in (props or {}).items():
            ob[key] = value
        _apply_marker_style(ob, style_kind)

    n = 0
    for e in read_enemies(open(enemy_path, "rb").read()):
        wave = e.get("group_index") == 1
        add(f'Enemy_{e["index"]}_{e["id"]}', "enemy", e["index"], e["pos"], e["id"],
            style_kind="enemy_wave" if wave else "enemy", yaw=e.get("rot", 0.0),
            props={"mgr_enemy_group": e.get("group", ""),
                   "mgr_enemy_group_index": e.get("group_index", -1),
                   "mgr_enemy_corps": e.get("corps", -1),
                   "mgr_enemy_src": e.get("src", e.get("index", -1)),
                   "mgr_enemy_id": str(e.get("id", "")),
                   "mgr_enemy_type": str(e.get("type", "")),
                   "mgr_enemy_hp": int(str(e.get("hp", "-1")) or -1),
                   "mgr_enemy_set_no": e.get("set_no", -1),
                   "mgr_enemy_set_flag": str(e.get("set_flag", "0")),
                   "mgr_enemy_model": e.get("model", ""),
                   "mgr_preview_model": e.get("model", ""),
                   "mgr_enemy_label": e.get("label", ""),
                   "mgr_enemy_orig_x": float(e.get("pos", [0, 0, 0])[0]),
                   "mgr_enemy_orig_y": float(e.get("pos", [0, 0, 0])[1]),
                   "mgr_enemy_orig_z": float(e.get("pos", [0, 0, 0])[2]),
                   "mgr_enemy_orig_rot": float(e.get("rot", 0.0)),
                   "mgr_enemy_orig_id": str(e.get("id", "")),
                   "mgr_enemy_orig_type": str(e.get("type", "")),
                   "mgr_enemy_orig_hp": int(str(e.get("hp", "-1")) or -1)})
        # Visual helper: show what this spawn actually spawns (never exported).
        try:
            from . import enemy_preview
            marker = bpy.data.objects[f'Enemy_{e["index"]}_{e["id"]}']
            enemy_preview.build_preview(marker, e.get("model", ""))
        except Exception as exc:
            print(f"MGR enemy preview failed for {e.get('id')}: {exc}")
        n += 1
    for s in read_spawns(open(sub_path, "rb").read()):
        add(f'Spawn_{s["index"]}_{s["name"]}', "spawn", s["index"], s["pos"], s["name"],
            yaw=math.radians(s.get("yaw", 0.0)),
            props={"mgr_enemy_model": "", "mgr_preview_model": ""})
        n += 1
    for t in read_triggers(open(trig_path, "rb").read()):
        add(f'Trigger_{t["index"]}_{t["id"]}', "trigger", t["index"], t["pos"], t["id"],
            yaw=t.get("yaw", 0.0))
        n += 1
    return n


class MGR_OT_export_phase(bpy.types.Operator):
    bl_idname = "mgr.export_phase"
    bl_label = "Export Phase Markers"

    sub_path: bpy.props.StringProperty(
        subtype="FILE_PATH", default=str(WORK / "editor/phase_edited/pe01_sub.bxm"))
    trig_path: bpy.props.StringProperty(
        subtype="FILE_PATH", default=str(WORK / "editor/phase_edited/pe01_pos.bxm"))
    enemy_base: bpy.props.StringProperty(
        subtype="FILE_PATH", default=str(WORK / "phase_current/pe01.dat"),
        description="Pristine phase DAT/EnemySet used as the enemy export base")
    out_dir: bpy.props.StringProperty(
        subtype="DIR_PATH", default=str(WORK / "editor/phase_edited"))

    def execute(self, context):
        from pathlib import Path
        from .phase import read_spawns, read_triggers, write_spawns, write_triggers
        coll = bpy.data.collections.get("MGR_Phase")
        if coll is None:
            return {"CANCELLED"}
        originals = {
            "spawn": {s["index"]: s["pos"] for s in read_spawns(open(self.sub_path, "rb").read())},
            "trigger": {t["index"]: t["pos"] for t in read_triggers(open(self.trig_path, "rb").read())},
        }
        groups = {"spawn": {}, "trigger": {}}
        for ob in coll.objects:
            kind = ob.get("mgr_kind")
            if kind not in groups:
                continue
            idx = int(ob["mgr_index"])
            loc = ob.location
            pos = (loc.x, loc.z, -loc.y)
            old = originals[kind].get(idx)
            if old is not None and all(abs(a - b) < 1e-4 for a, b in zip(pos, old)):
                continue
            groups[kind][idx] = pos
        out = Path(self.out_dir)
        out.mkdir(parents=True, exist_ok=True)
        (out / "pe01_sub.bxm").write_bytes(
            write_spawns(open(self.sub_path, "rb").read(), groups["spawn"]))
        (out / "pe01_pos.bxm").write_bytes(
            write_triggers(open(self.trig_path, "rb").read(), groups["trigger"]))
        from . import enemies as enemies_mod
        try:
            enemy_blob = enemies_mod.export_enemy_set(self.enemy_base)
        except Exception as exc:
            self.report({"ERROR"}, f"enemy export: {exc}")
            return {"CANCELLED"}
        (out / "pe01_EnemySet.bxm").write_bytes(enemy_blob)
        self.report({"INFO"}, f"exported phase markers to {out}")
        return {"FINISHED"}


class MGR_OT_stamp_material(bpy.types.Operator):
    bl_idname = "mgr.stamp_material"
    bl_label = "Stamp Texture On Active Mesh Materials"
    bl_description = ("Set mgr_tex_hash/mgr_shader/mgr_tint on every material "
                      "of the active mesh (room WTB index or explicit hash)")

    tex_index: bpy.props.IntProperty(
        name="Texture index", default=7, min=0, max=10000,
        description="Index into the room texture bank (see tex_preview/catalog.json)")
    tex_hash: bpy.props.StringProperty(
        name="Hash override", default="",
        description="Hex hash like 69E5767A; overrides the index when set")
    shader: bpy.props.EnumProperty(
        name="Shader", items=[
            ("cnm00_SxvXX", "Vertex-lit opaque", ""),
            ("cnm00_SxfXX", "Vertex-lit, fog?", ""),
            ("cnm00_SxXXX", "Specular variant", ""),
            ("cnm10_SxXXX", "Second family", ""),
            ("cnm10_SxfXX", "Second family, fog?", ""),
        ], default="cnm00_SxvXX")
    emissive: bpy.props.FloatProperty(name="Emissive", default=0.0, min=0.0)
    use_tint: bpy.props.BoolProperty(
        name="Tint from diffuse color", default=True,
        description="Use each material's diffuse color as the WMB tint")

    def execute(self, context):
        ob = context.active_object
        if ob is None or ob.type != "MESH":
            self.report({"ERROR"}, "select a mesh object")
            return {"CANCELLED"}
        mats = [m for m in ob.data.materials if m is not None]
        if not mats:
            self.report({"ERROR"}, "active mesh has no materials")
            return {"CANCELLED"}
        text = self.tex_hash.strip()
        if text:
            try:
                tex_hash = int(text, 16)
            except ValueError:
                self.report({"ERROR"}, f"bad hash override {text!r}")
                return {"CANCELLED"}
        else:
            catalog = WORK / "editor/tex_preview/catalog.json"
            try:
                entries = json.loads(catalog.read_text(encoding="utf-8"))
                rec = next(e for e in entries if e["index"] == self.tex_index)
                tex_hash = int(rec["hash"], 16)
            except Exception as exc:
                self.report({"ERROR"}, f"texture index {self.tex_index}: {exc}")
                return {"CANCELLED"}
        for m in mats:
            m["mgr_tex_hash"] = tex_hash
            m["mgr_shader"] = self.shader
            m["mgr_emissive"] = float(self.emissive)
            if self.use_tint:
                m["mgr_tint"] = [float(c) for c in m.diffuse_color]
            else:
                m["mgr_tint"] = [1.0, 1.0, 1.0, 1.0]
        self.report({"INFO"}, f"stamped {len(mats)} materials with "
                              f"0x{tex_hash:08X} ({self.shader})")
        return {"FINISHED"}


class MGR_OT_check_project(bpy.types.Operator):
    bl_idname = "mgr.check_project"
    bl_label = "Check Project"
    bl_description = "Validate mgr_ids, prop instances and model files"

    template: bpy.props.StringProperty(
        name="Template LY2", subtype="FILE_PATH",
        default=str(WORK / "rooms/clean_r301/r301.ly2"))

    def execute(self, context):
        from . import project
        manifest = project.load(PROJECT)
        groups = None
        if Path(self.template).exists():
            groups = project.ly2_group_counts(self.template)
        report = project.validate(manifest, groups)
        for line in report["warnings"]:
            print("MGR WARN", line)
        for line in report["errors"]:
            print("MGR ERROR", line)
        s = report["stats"]
        summary = (f'{s["props"]} props, {s["models"]} models, '
                   f'{len(report["warnings"])} warnings')
        if report["errors"]:
            self.report({"ERROR"}, f'{len(report["errors"])} errors, {summary}')
            return {"CANCELLED"}
        self.report({"INFO"}, f"ok: {summary}")
        return {"FINISHED"}


class MGR_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    havok_exe: bpy.props.StringProperty(
        name="HavokAssetCc.exe",
        subtype="FILE_PATH",
        default=str(WORK / "havok/HavokAssetCc.exe"),
        description="Havok XML->tagfile compiler used when building collision")

    def draw(self, context):
        layout = self.layout
        layout.prop(self, "havok_exe")
        path = Path(self.havok_exe)
        if path.exists():
            layout.label(text=f"found: {path.name}", icon="CHECKMARK")
        else:
            layout.label(text="not found; collision builds will stop",
                         icon="ERROR")


def havok_exe():
    prefs = getattr(bpy.context.preferences.addons.get(__package__),
                    "preferences", None)
    raw = getattr(prefs, "havok_exe", "") if prefs is not None else ""
    return Path(raw) if raw else WORK / "havok/HavokAssetCc.exe"


def _import_custom_boxes(boxes, collection_name="CustomBoxes"):
    """Recreate the build's CustomBoxes as editable unit-cube colliders."""
    from .collision import style_collision_object
    coll = bpy.data.collections.get(collection_name)
    if coll is None:
        coll = bpy.data.collections.new(collection_name)
        bpy.context.scene.collection.children.link(coll)
    existing = {o.name for o in coll.all_objects}
    made = 0
    for box in boxes:
        name = str(box["name"])
        if name in existing:
            continue
        mesh = bpy.data.meshes.new(f"box_{name}")
        bm = bmesh.new()
        try:
            bmesh.ops.create_cube(bm, size=2.0)
        finally:
            bm.to_mesh(mesh)
            bm.free()
        mesh.update()
        ob = bpy.data.objects.new(name, mesh)
        coll.objects.link(ob)
        cx, cy, cz = box["center"]
        hx, hy, hz = box["half"]
        ob.location = (cx, -cz, cy)
        ob.scale = (hx, hz, hy)
        ob["hk_name"] = box.get("hk_name") or f"_hvk_{name}"
        style_collision_object(ob, "box")
        made += 1
    return made


class MGR_OT_import_all(bpy.types.Operator):
    bl_idname = "mgr.import_all"
    bl_label = "Import Level"
    bl_description = ("Import the page's room meshes, LY2 props (grouped and "
                      "yaw-fixed, variants hidden), phase markers, area "
                      "volumes, collision and pickups from the installed "
                      "build. Stages whose collection already exists are "
                      "skipped")

    source: bpy.props.EnumProperty(
        name="Source",
        items=[
            ("INSTALLED", "Installed build",
             "Read the level the game loads: loose st3/r301.dat and the "
             "phe/pe01.dat phase row in data001.cpk"),
            ("WORKSPACE", "Workspace snapshots",
             "Read the extracted copies under level-structure/work (legacy, "
             "may be stale)"),
        ],
        default="INSTALLED")
    trigger_ids: bpy.props.StringProperty(
        name="Trigger area ids", default="14",
        description="Comma-separated psca area ids to highlight as custom triggers")

    def execute(self, context):
        from . import game_source
        from . import items as items_mod
        try:
            plan = game_source.resolve(self.source, converter=havok_exe())
        except Exception as exc:
            self.report({"ERROR"}, f"cannot read level source: {exc}")
            return {"CANCELLED"}
        paths = plan["paths"]
        for line in plan.get("report") or []:
            print("MGR IMPORT SOURCE", line)

        done = []
        errors = []

        def stage(label, fn):
            try:
                text = fn()
            except Exception as exc:
                errors.append(f"{label}: {exc}")
                print(f"MGR IMPORT ERROR {label}: {exc}")
                return
            if text:
                done.append(text)

        if bpy.data.collections.get("MGR_Level") is None:
            def room_stage():
                from .importer import import_room
                info = import_room(paths["scr"], wtb_path=paths["wtb"])
                return (f'room {info["objects"]} objects '
                        f'from {info["models"]} models')
            stage("room", room_stage)
        else:
            done.append("room skipped (already imported)")

        if bpy.data.collections.get("MGR_Props") is None:
            def props_stage():
                from .props import import_props
                info = import_props(paths["ly2"], str(GAME_DIR),
                                    str(PROPS_DIR), project_path=str(PROJECT))
                bpy.context.view_layer.update()
                grouped = _group_prop_instances()
                bpy.context.view_layer.update()
                fixed = _normalize_prop_handles()
                hidden = _hide_prop_variants()
                extra = (f', {info["missing"]} models without a mesh'
                         if info.get("missing") else "")
                return (f'props {info["objects"]} objects in '
                        f'{info["groups"]} groups ({grouped} grouped, '
                        f'{fixed} yaw-fixed, {hidden} variants hidden{extra})')
            stage("props", props_stage)
        else:
            from . import prop_roots
            converted = prop_roots.upgrade_all()
            extra = f", {converted} handles converted" if converted else ""
            done.append(f"props skipped (already imported{extra})")

        if bpy.data.collections.get("MGR_Phase") is None:
            def phase_stage():
                n = _import_phase_markers(paths["enemies"], paths["sub"],
                                          paths["trig"])
                from . import enemies as enemies_mod
                enemies_mod.backfill_markers(paths["enemies"])
                bpy.context.scene[enemies_mod.IMPORTED_KEY] = 1
                return f"phase {n} markers"
            stage("phase", phase_stage)
        else:
            # Previews are automatic on import: (re)build them for an
            # already-imported phase, e.g. a scene saved before they existed.
            try:
                from . import enemy_preview
                p_markers, p_meshes = enemy_preview.refresh_all()
                extra = (f", {p_meshes} enemy preview meshes on "
                         f"{p_markers} markers" if p_meshes else "")
            except Exception as exc:
                extra = f", enemy previews failed ({exc})"
                print(f"MGR IMPORT ERROR enemy previews: {exc}")
            try:
                from . import enemies as enemies_mod
                filled = enemies_mod.backfill_markers(paths["enemies"])
                if filled:
                    extra += f", {filled} enemy markers backfilled"
            except Exception as exc:
                extra += f", enemy backfill failed ({exc})"
                print(f"MGR IMPORT ERROR enemy backfill: {exc}")
            done.append(f"phase skipped (already imported{extra})")

        if bpy.data.collections.get("MGR_Areas") is None:
            def areas_stage():
                from .areas import build_area_preview
                try:
                    ids = [int(x) for x in self.trigger_ids.replace(";", ",").split(",")
                           if x.strip()]
                except ValueError:
                    raise ValueError(
                        "trigger area ids must be comma-separated integers")
                data = open(paths["psca"], "rb").read()
                info = build_area_preview(data, trigger_ids=ids)
                return (f'area volumes {info["areas"]} '
                        f'({info["triggers"]} custom trigger)')
            stage("areas", areas_stage)
        else:
            done.append("areas skipped (already imported)")

        if bpy.data.collections.get("Collision") is None:
            def collision_stage():
                result = _import_collision_stage(paths["collision"])
                count = result["objects"] if result else 0
                return f"collision {count} volumes"
            stage("collision", collision_stage)
        else:
            done.append("collision skipped (already imported)")

        if bpy.data.collections.get(items_mod.COLLECTION) is None:
            def items_stage():
                made = items_mod.import_items(path=paths["items"], replace=True)
                return f"pickups {len(made)} markers"
            stage("pickups", items_stage)
        else:
            done.append("pickups skipped (already imported)")

        boxes = (plan.get("boxes") or {}).get("boxes") or []
        if boxes:
            def boxes_stage():
                made = _import_custom_boxes(boxes)
                return f"custom boxes {made}"
            stage("boxes", boxes_stage)

        summary = "; ".join(done)
        source = plan.get("report", ["source: " + self.source])
        print(f"MGR IMPORT {summary}")
        if errors:
            self.report({"ERROR"},
                        f'import errors: {"; ".join(errors)} | done: {summary}')
            return {"CANCELLED"}
        self.report({"INFO"}, f'imported {self.source.lower()} level '
                              f'({source[0]}): {summary}')
        return {"FINISHED"}


class MGR_OT_build_install(bpy.types.Operator):
    bl_idname = "mgr.build_install"
    bl_label = "Build & Install"
    bl_description = ("Export the scene, rebuild collision, stage the room and "
                      "phase, and launch the game")

    def execute(self, context):
        import subprocess
        # Save first so a failed export never loses newly placed props.
        if bpy.data.filepath:
            bpy.ops.wm.save_as_mainfile(filepath=bpy.data.filepath)
        has_collision = (bpy.data.collections.get("Collision") is not None
                         or bpy.data.collections.get("CustomBoxes") is not None)
        exe = havok_exe()
        if has_collision and not exe.exists():
            self.report({"ERROR"},
                        f"HavokAssetCc.exe not found: {exe}; set it in the "
                        "MGR Level Editor addon preferences")
            return {"CANCELLED"}
        from . import newmesh_batch
        try:
            batch = newmesh_batch.export_tagged(
                WORK / "editor/newmesh", WORK / "editor/road4.wmb", PROJECT)
        except Exception as exc:
            self.report({"ERROR"}, f"new mesh export: {exc}")
            return {"CANCELLED"}
        if batch and (batch["count"] or batch["removed"]):
            self.report({"INFO"},
                        f'new meshes: {batch["count"]} exported, '
                        f'{len(batch["removed"])} removed')
        ops = ["export_ly2", "export_phase"]
        if bpy.data.collections.get("WMB") is not None:
            ops.insert(0, "export_wmb")
        if bpy.data.collections.get("MGR_Items") is not None:
            ops.append("export_items")
        if has_collision:
            ops.append("export_collision")
        for op in ops:
            try:
                getattr(bpy.ops.mgr, op)()
            except Exception as exc:
                self.report({"ERROR"}, f"{op}: {exc}")
                return {"CANCELLED"}
        try:
            cmd = [PY, str(TOOLS / "build_scene.py"),
                   "--havok-exe", str(exe)]
            proc = subprocess.run(cmd, capture_output=True, text=True,
                                  cwd=str(ROOT))
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        if proc.returncode != 0:
            self.report({"ERROR"}, (proc.stderr or proc.stdout)[-500:])
            return {"CANCELLED"}
        self.report({"INFO"}, "build installed; game launching")
        return {"FINISHED"}


def _import_collision_stage(path=None):
    """Run the collision JSON importer script; returns its result dict."""
    import os
    added = False
    if path is not None:
        os.environ["MGR_COLLISION_JSON"] = str(path)
        added = True
    try:
        namespace = {"__name__": "__main__"}
        exec(compile((ADDON_TOOLS / "blender_import_collision.py").read_text(),
                     "blender_import_collision.py", "exec"), namespace)
    finally:
        if added:
            os.environ.pop("MGR_COLLISION_JSON", None)
    return namespace.get("result")


class MGR_OT_export_collision(bpy.types.Operator):
    bl_idname = "mgr.export_collision"
    bl_label = "Export Collision Edits"

    def execute(self, context):
        exec(compile((ADDON_TOOLS / "blender_export_collision.py").read_text(), "blender_export_collision.py", "exec"),
             {"__name__": "__main__"})
        self.report({"INFO"}, "collision edits exported")
        return {"FINISHED"}


class MGR_OT_export_wmb(bpy.types.Operator):
    bl_idname = "mgr.export_wmb"
    bl_label = "Export WMB Vertex Edits"

    def execute(self, context):
        exec(compile((ADDON_TOOLS / "blender_export_wmb.py").read_text(), "blender_export_wmb.py", "exec"),
             {"__name__": "__main__"})
        self.report({"INFO"}, "WMB edits exported")
        return {"FINISHED"}


class MGR_OT_add_box(bpy.types.Operator):
    bl_idname = "mgr.add_box"
    bl_label = "Add Collision Box"

    def execute(self, context):
        col = bpy.data.collections.get("CustomBoxes")
        if col is None:
            col = bpy.data.collections.new("CustomBoxes")
            context.scene.collection.children.link(col)
        bpy.ops.mesh.primitive_cube_add(size=2, location=(0, 0, 1))
        ob = context.active_object
        ob.name = "collision_box"
        ob["hk_name"] = "_hvk_custom_box"
        from .collision import style_collision_object
        style_collision_object(ob, "box")
        for c in list(ob.users_collection):
            c.objects.unlink(ob)
        col.objects.link(ob)
        return {"FINISHED"}


class MGR_PropCatalogItem(bpy.types.PropertyGroup):
    ident: bpy.props.StringProperty()
    label: bpy.props.StringProperty()
    category: bpy.props.StringProperty()
    status: bpy.props.StringProperty()
    search: bpy.props.StringProperty()
    addable: bpy.props.BoolProperty()
    thumb: bpy.props.StringProperty()


def _invalidate_catalog_index():
    global _CATALOG_INDEX_VERSION
    _CATALOG_INDEX_VERSION += 1
    _CATALOG_INDEX["key"] = None
    _CATALOG_INDEX["groups"] = {}
    _CATALOG_FILTER["key"] = None
    _CATALOG_FILTER["matched"] = []
    _CATALOG_FILTER["count"] = 0


def _catalog_previews():
    global _PREVIEWS
    if _PREVIEWS is None:
        _PREVIEWS = bpy.utils.previews.new()
    return _PREVIEWS


def _thumbnail_icon(item):
    key = None
    try:
        key = "prop_" + str(item.ident)
        cached = _THUMB_ICONS.get(key)
        if cached is not None:
            return cached
        previews = _catalog_previews()
        if key in previews:
            icon = previews[key].icon_id
        else:
            path = CATALOG_DIR / f"thumbs/{item.ident}.png"
            if not path.exists():
                icon = 0
            else:
                icon = previews.load(key, str(path), "IMAGE").icon_id
        _THUMB_ICONS[key] = icon
        return icon
    except Exception as exc:
        print(f"MGR thumbnail error for {getattr(item, 'ident', item)}: {exc}")
        if key is not None:
            _THUMB_ICONS[key] = 0
        return 0


def _item_matches(item, terms, category):
    # Entries that cannot be placed are always hidden from the catalog.
    if not item.addable:
        return False
    cat = item.category
    if category == "stage":
        if cat not in ("ba", "bh", "bm"):
            return False
    elif category == "char":
        if cat not in ("em", "pl"):
            return False
    elif category == "weapon":
        if cat != "wp":
            return False
    elif category == "other":
        if cat not in ("it", "et"):
            return False
    elif category and category != "ALL" and cat != category:
        return False
    text = item.search or f"{item.ident} {item.label}".lower()
    return all(term in text for term in terms)


def _query_terms(scene):
    return [t for t in scene.mgr_catalog_query.lower().replace("_", " ").split()
            if t]


def _catalog_groups(scene):
    """Plain-Python (index, category, search) rows for placeable items.

    Built once per scene/catalog version; filtering then runs over these
    tuples instead of touching Blender RNA properties for every row on every
    redraw.
    """
    items = scene.mgr_catalog_items
    key = (scene.name, len(items), _CATALOG_INDEX_VERSION)
    if _CATALOG_INDEX["key"] == key:
        return _CATALOG_INDEX["groups"]
    rows = []
    for idx, item in enumerate(items):
        if not item.addable:
            continue
        text = item.search or f"{item.ident} {item.label}".lower()
        rows.append((idx, item.category, text))
    groups = {
        "ALL": rows,
        "stage": [r for r in rows if r[1] in ("ba", "bh", "bm")],
        "char": [r for r in rows if r[1] in ("em", "pl")],
        "weapon": [r for r in rows if r[1] == "wp"],
        "other": [r for r in rows if r[1] in ("it", "et")],
    }
    for cat in {r[1] for r in rows}:
        groups.setdefault(cat, [r for r in rows if r[1] == cat])
    _CATALOG_INDEX["key"] = key
    _CATALOG_INDEX["groups"] = groups
    return groups


def _catalog_match_state(scene):
    """(matched_flags, count) for the current query/category, cached."""
    items = scene.mgr_catalog_items
    terms = tuple(_query_terms(scene))
    category = scene.mgr_catalog_category
    key = (scene.name, len(items), _CATALOG_INDEX_VERSION, terms, category)
    if _CATALOG_FILTER["key"] == key:
        return _CATALOG_FILTER["matched"], _CATALOG_FILTER["count"]
    groups = _catalog_groups(scene)
    matched = [False] * len(items)
    ordered = sorted(set(terms), key=len, reverse=True)
    count = 0
    for idx, _cat, text in groups.get(category, ()):
        if all(term in text for term in ordered):
            matched[idx] = True
            count += 1
    _CATALOG_FILTER["key"] = key
    _CATALOG_FILTER["matched"] = matched
    _CATALOG_FILTER["count"] = count
    return matched, count


def _selected_catalog_item(scene):
    idx = scene.mgr_catalog_index
    items = scene.mgr_catalog_items
    matched, _count = _catalog_match_state(scene)
    if not (0 <= idx < len(matched)) or not matched[idx]:
        return None
    return items[idx]


def _write_panel_error(text):
    try:
        path = CATALOG_DIR / "panel_error.txt"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    except Exception:
        pass


class MGR_UL_prop_catalog(bpy.types.UIList):
    bl_idname = "MGR_UL_prop_catalog"

    def filter_items(self, context, data, propname):
        try:
            scene = context.scene
            items = getattr(data, propname)
            matched, _count = _catalog_match_state(scene)
            bit = self.bitflag_filter_item
            if len(matched) != len(items):
                terms = _query_terms(scene)
                category = scene.mgr_catalog_category
                return [bit if _item_matches(item, terms, category) else 0
                        for item in items], []
            return [bit if hit else 0 for hit in matched], []
        except Exception as exc:
            import traceback
            traceback.print_exc()
            _write_panel_error("filter_items:\n" + traceback.format_exc())
            return [], []

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index, *extra):
        try:
            if item is None:
                return
            row = layout.row(align=True)
            icon_value = _thumbnail_icon(item)
            if icon_value:
                row.label(text=item.label or item.ident, icon_value=icon_value)
            else:
                row.label(text=item.label or item.ident, icon="MESH_DATA")
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            sub.label(text=item.ident)
            if not item.addable:
                sub.label(text=item.status, icon="INFO")
        except Exception:
            import traceback
            traceback.print_exc()
            _write_panel_error("draw_item:\n" + traceback.format_exc())
            layout.label(text="catalog row draw error", icon="ERROR")


class MGR_OT_catalog_reload(bpy.types.Operator):
    bl_idname = "mgr.catalog_reload"
    bl_label = "Reload Prop Catalog"
    bl_description = "Reload catalog.json and refresh thumbnails"

    def execute(self, context):
        from . import catalog
        global _PREVIEWS, _POPULATE_ERROR
        if _PREVIEWS is not None:
            bpy.utils.previews.remove(_PREVIEWS)
            _PREVIEWS = None
            _THUMB_ICONS.clear()
        try:
            catalog.load_catalog(force=True)
            count = catalog.populate_scene(context.scene)
            _invalidate_catalog_index()
            context.scene.mgr_catalog_loaded = bool(count)
            context.scene.mgr_catalog_index = 0
            _POPULATE_ERROR = None if count else "catalog.json has no entries"
        except Exception:
            import traceback
            traceback.print_exc()
            _write_panel_error("reload:\n" + traceback.format_exc())
            _POPULATE_ERROR = "catalog load failed (see console)"
            self.report({"ERROR"}, _POPULATE_ERROR)
            return {"CANCELLED"}
        self.report({"INFO"}, f"catalog: {count} props")
        return {"FINISHED"}


class MGR_OT_catalog_add(bpy.types.Operator):
    bl_idname = "mgr.catalog_add"
    bl_label = "Add Selected Prop To Level"
    bl_description = ("Create a new LY2 prop instance at the 3D cursor and "
                      "register it in the project manifest")

    def execute(self, context):
        from . import catalog
        scene = context.scene
        if context.object is not None and context.object.mode != "OBJECT":
            try:
                bpy.ops.object.mode_set(mode="OBJECT")
            except RuntimeError:
                pass
        item = _selected_catalog_item(scene)
        if item is None:
            self.report({"ERROR"}, "select a catalog prop first")
            return {"CANCELLED"}
        entry = catalog.entry_by_id(item.ident)
        if entry is None:
            self.report({"ERROR"}, f"{item.ident} is not in the catalog")
            return {"CANCELLED"}
        try:
            info = catalog.add_prop(
                entry, location=scene.cursor.location,
                yaw=math.degrees(scene.mgr_catalog_yaw),
                drop_floor=scene.mgr_catalog_drop_floor,
                project_path=str(PROJECT))
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        self.report({"INFO"},
                    f'added {entry["id"]} as {info["group"]}'
                    f'[{info["instance"]}] ({info["id"] or "untracked"})')
        return {"FINISHED"}


class MGR_OT_catalog_rename(bpy.types.Operator):
    bl_idname = "mgr.catalog_rename"
    bl_label = "Rename Catalog Prop"
    bl_description = "Save a friendlier search name for this catalog entry"

    name: bpy.props.StringProperty(name="Display name", default="")

    def invoke(self, context, event):
        from . import catalog
        item = _selected_catalog_item(context.scene)
        if item is None:
            self.report({"ERROR"}, "select a catalog prop first")
            return {"CANCELLED"}
        entry = catalog.entry_by_id(item.ident)
        self.name = entry.get("name", "") if entry else item.label
        return context.window_manager.invoke_props_dialog(self, width=420)

    def execute(self, context):
        from . import catalog
        item = _selected_catalog_item(context.scene)
        if item is None:
            return {"CANCELLED"}
        try:
            name = catalog.save_name(item.ident, self.name)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        item.label = name
        entry = catalog.entry_by_id(item.ident)
        if entry is not None:
            entry["name"] = name
            catalog.refresh_search(entry)
            item.search = entry["search"]
        _invalidate_catalog_index()
        self.report({"INFO"}, f"renamed {item.ident} to {name!r}")
        return {"FINISHED"}


class MGR_PT_prop_catalog(bpy.types.Panel):
    bl_label = "MGR Prop Catalog"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MGR"

    def draw(self, context):
        try:
            self._draw_body(context)
        except Exception:
            import traceback
            traceback.print_exc()
            _write_panel_error("panel draw:\n" + traceback.format_exc())
            self.layout.label(text="Catalog panel error (see console)",
                              icon="ERROR")

    def _draw_body(self, context):
        layout = self.layout
        scene = context.scene
        from . import catalog
        if (not scene.mgr_catalog_loaded
                or len(scene.mgr_catalog_items) == 0):
            if not catalog.CATALOG.exists():
                layout.label(text="No catalog yet", icon="INFO")
                layout.label(text=str(catalog.CATALOG))
                layout.operator("mgr.catalog_reload", icon="FILE_REFRESH")
                return
            if _POPULATE_ERROR:
                layout.label(text=_POPULATE_ERROR, icon="ERROR")
            else:
                layout.label(text="Loading prop catalog...", icon="SORTTIME")
            layout.operator("mgr.catalog_reload", icon="FILE_REFRESH")
            if not _POPULATE_ERROR:
                _schedule_catalog_populate(scene)
            return

        row = layout.row(align=True)
        row.prop(scene, "mgr_catalog_query", text="", icon="VIEWZOOM")
        row.operator("mgr.catalog_reload", text="", icon="FILE_REFRESH")
        row = layout.row(align=True)
        row.prop(scene, "mgr_catalog_category", text="")

        _matched, matches = _catalog_match_state(scene)
        layout.label(text=f"{matches} / {len(scene.mgr_catalog_items)} props")
        layout.template_list("MGR_UL_prop_catalog", "",
                             scene, "mgr_catalog_items",
                             scene, "mgr_catalog_index", rows=9)

        item = _selected_catalog_item(scene)
        if item is None:
            return
        entry = catalog.entry_by_id(item.ident)
        if entry is None:
            return
        box = layout.box()
        split = box.split(factor=0.36)
        left = split.column()
        icon_value = _thumbnail_icon(item)
        if icon_value:
            left.template_icon(icon_value=icon_value, scale=4.0)
        else:
            left.label(text="(no thumbnail)", icon="IMAGE_DATA")
        info = split.column()
        info.label(text=entry.get("name", entry["id"]), icon="PROPERTIES")
        info.label(text=entry["id"])
        info.label(text=f'{entry["category"]} / {entry["source"]}')
        if entry.get("status") == "ok":
            info.label(text=f'{entry["verts"]:,} verts  '
                            f'{entry["tris"]:,} tris')
            dims = entry.get("dims") or [0, 0, 0]
            info.label(text=f"{dims[0]:.2f} x {dims[1]:.2f} x {dims[2]:.2f} m")
        else:
            info.label(text=entry.get("status", "unavailable"), icon="ERROR")
        if entry.get("skinned"):
            info.label(text="Rigged (preview is static pose)", icon="ARMATURE_DATA")
        if entry.get("in_room"):
            info.label(text=f'in room {entry["in_room"]}x', icon="CHECKMARK")
        # Prop details for the list selection (cuttable lives in the
        # model's _DRInfo.bxm; see prop_info). Scene prop selection does
        # not drive this panel.
        from . import prop_info
        info.label(text=prop_info.cuttable_status(entry, entry["id"]))
        _dat_names = prop_info.model_dat_entries(entry["id"])
        _mot = [n for n in _dat_names if n.lower().endswith(".mot")]
        if _mot:
            info.label(text=f"Animation: {', '.join(_mot)}")
        if any(n.lower().endswith("_col.hkx") for n in _dat_names):
            info.label(text="Collision: model-side (_col.hkx)")
        row = box.row(align=True)
        row.prop(scene, "mgr_catalog_yaw", text="Yaw")
        row.prop(scene, "mgr_catalog_drop_floor", text="Drop to floor")
        box.operator("mgr.catalog_add", icon="ADD")
        box.operator("mgr.catalog_rename", icon="FONT_DATA")
        if not entry.get("addable"):
            box.label(text="No static mesh; cannot be placed", icon="ERROR")


class MGR_OT_add_item(bpy.types.Operator):
    bl_idname = "mgr.add_item"
    bl_label = "Add Pickup At Cursor"
    bl_description = "Create a new ItemInsta pickup marker at the 3D cursor"

    def execute(self, context):
        from . import items
        scene = context.scene
        if not hasattr(scene, "mgr_item_preset"):
            self.report({"ERROR"},
                        "pickup properties missing; reload the addon")
            return {"CANCELLED"}
        raw = (scene.mgr_item_alias if scene.mgr_item_preset == "CUSTOM"
               else scene.mgr_item_preset)
        try:
            alias = int(str(raw), 0)
        except Exception as exc:
            self.report({"ERROR"}, f"bad alias: {exc}")
            return {"CANCELLED"}
        if items.alias_risky(alias) and not scene.mgr_item_allow_unused:
            self.report({"ERROR"},
                        f"{items.alias_label(alias)} is {items.alias_tag(alias)} "
                        "in shipped levels; enable 'Allow risky item' to add it")
            return {"CANCELLED"}
        try:
            ob = items.add_item(
                alias, room=scene.mgr_item_room,
                box_type=getattr(scene, "mgr_item_box_type", "NONE"))
        except Exception as exc:
            self.report({"ERROR"}, f"add pickup failed: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"}, f"added {ob.name}: {items.alias_label(alias)}")
        return {"FINISHED"}


class MGR_OT_export_items(bpy.types.Operator):
    bl_idname = "mgr.export_items"
    bl_label = "Export Pickups"
    bl_description = "Write edited/new ItemInsta units for the phase merge"

    def execute(self, context):
        from . import items
        if bpy.data.collections.get(items.COLLECTION) is None:
            self.report({"WARNING"}, "no MGR_Items collection")
            return {"CANCELLED"}
        try:
            info = items.export_items()
        except Exception as exc:
            self.report({"ERROR"}, f"item export failed: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"},
                    f'pickups: {info["count"]} units ({info["new"]} new) -> '
                    f'{info["out"]}')
        return {"FINISHED"}


def _item_marker(ob):
    """Walk up from a pickup gizmo (or the marker itself) to its marker."""
    while ob is not None:
        if ob.type == "EMPTY" and "mgr_item_alias" in ob:
            return ob
        ob = ob.parent
    return None


def _delete_item_markers(objects):
    """Delete markers for the given objects; returns removed marker names."""
    markers = {}
    for ob in objects:
        marker = _item_marker(ob)
        if marker is not None:
            markers[marker.name] = marker
    names = []
    for name in list(markers):
        ob = bpy.data.objects.get(name)
        if ob is None:
            continue
        for child in list(ob.children):
            bpy.data.objects.remove(child, do_unlink=True)
        bpy.data.objects.remove(ob, do_unlink=True)
        names.append(name)
    return names


class MGR_OT_delete_item(bpy.types.Operator):
    bl_idname = "mgr.delete_item"
    bl_label = "Delete Selected Pickups"
    bl_description = ("Remove every selected pickup marker and its preview "
                      "gizmo (multi-select supported)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        targets = list(context.selected_objects)
        active = context.active_object
        if active is not None:
            targets.append(active)
        removed = _delete_item_markers(targets)
        if not removed:
            self.report({"ERROR"}, "select one or more pickup markers first")
            return {"CANCELLED"}
        if len(removed) == 1:
            self.report({"INFO"}, f"removed {removed[0]}")
        else:
            self.report({"INFO"},
                        f"removed {len(removed)} pickups: "
                        f"{', '.join(removed)}")
        return {"FINISHED"}


class MGR_PT_items(bpy.types.Panel):
    bl_label = "MGR Pickups"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MGR"

    def draw(self, context):
        try:
            self._draw_body(context)
        except Exception:
            import traceback
            traceback.print_exc()
            self.layout.label(text="Pickups panel error (see console)",
                              icon="ERROR")

    def _draw_body(self, context):
        layout = self.layout
        scene = context.scene
        try:
            from . import items
        except Exception as exc:
            layout.label(text=f"item module error: {exc}", icon="ERROR")
            return
        coll = bpy.data.collections.get(items.COLLECTION)
        count = len([o for o in (coll.objects if coll else [])
                     if o.type == "EMPTY" and "mgr_item_alias" in o])
        layout.label(text=f"{count} pickup markers")
        if not hasattr(scene, "mgr_item_preset"):
            layout.label(text="Pickup properties are not registered",
                         icon="ERROR")
            layout.label(text="Reload the addon or restart Blender")
            return
        box = layout.box()
        box.prop(scene, "mgr_item_preset", text="Alias")
        if scene.mgr_item_preset == "CUSTOM":
            box.prop(scene, "mgr_item_alias", text="Alias id")
        room = scene.mgr_item_room
        box.prop(scene, "mgr_item_room", text=f"Room {room} (r{room:03x})")
        raw_alias = (scene.mgr_item_alias if scene.mgr_item_preset == "CUSTOM"
                     else scene.mgr_item_preset)
        risky = False
        tag = ""
        alias_risky = getattr(items, "alias_risky", None)
        alias_tag = getattr(items, "alias_tag", None)
        if alias_risky and alias_tag:
            try:
                value = int(str(raw_alias), 0)
                risky = alias_risky(value)
                tag = alias_tag(value)
            except (TypeError, ValueError):
                pass
        if risky:
            box.prop(scene, "mgr_item_allow_unused", text="Allow risky item")
            box.label(text=f"{tag}: not safe in this phase", icon="ERROR")
        # Spawn settings for the next new pickup only. Already-placed
        # pickups keep the box they were imported/spawned with; there is
        # deliberately no box selection for selected pickups.
        if hasattr(scene, "mgr_item_box_type"):
            box.prop(scene, "mgr_item_box_type", text="Breakable box")
        box.operator("mgr.add_item", icon="ADD")
        layout.operator("mgr.delete_item", icon="TRASH")
        marker_for = getattr(items, "marker_for", None)
        if marker_for is None:
            layout.label(text="addon code is stale: reload or restart Blender",
                         icon="ERROR")
        else:
            selected = {m.name for m in (marker_for(o)
                                         for o in context.selected_objects)
                        if m is not None}
            if selected:
                layout.label(text=f"{len(selected)} pickup marker(s) selected",
                             icon="INFO")


ENEMY_CATEGORIES = (
    ("ALL", "All", "Every spawnable enemy type"),
    ("infantry", "Infantry", "Soldiers, cyborgs, Gekkos and walkers"),
    ("vehicle", "Vehicles", "GRADs, APCs, Sliders, Hammerheads"),
    ("boss", "Bosses", "Boss and named-character records"),
    ("npc", "NPCs", "Non-hostile actors"),
    ("gimmick", "Gimmicks", "Cameras, VR cubes and test models"),
)


def _enemy_group_items(self, context):
    """Dynamic enum: groups that already own SetInfo records."""
    try:
        from . import enemies
        return enemies.group_choices()
    except Exception as exc:
        print(f"MGR enemy group list error: {exc}")
        return [("0:0", "GROUP_00", "fallback")]


def _enemy_match_state(scene):
    """(matched flags, count) for the enemy list; 49 rows so no cache."""
    items = scene.mgr_enemy_items
    terms = [t for t in scene.mgr_enemy_query.lower()
             .replace("_", " ").split() if t]
    category = scene.mgr_enemy_category
    matched = []
    count = 0
    for item in items:
        text = item.search or f"{item.ident} {item.label}".lower()
        hit = all(term in text for term in terms)
        if category != "ALL" and item.category != category:
            hit = False
        matched.append(hit)
        if hit:
            count += 1
    return matched, count


def _selected_enemy_item(scene):
    idx = scene.mgr_enemy_index
    items = scene.mgr_enemy_items
    matched, _count = _enemy_match_state(scene)
    if not (0 <= idx < len(matched)) or not matched[idx]:
        return None
    return items[idx]


class MGR_UL_enemy_catalog(bpy.types.UIList):
    bl_idname = "MGR_UL_enemy_catalog"

    def filter_items(self, context, data, propname):
        try:
            scene = context.scene
            items = getattr(data, propname)
            matched, _count = _enemy_match_state(scene)
            if len(matched) != len(items):
                terms = [t for t in scene.mgr_enemy_query.lower()
                         .replace("_", " ").split() if t]
                category = scene.mgr_enemy_category
                return [self.bitflag_filter_item
                        if (all(t in (it.search or
                                      f"{it.ident} {it.label}".lower())
                                for t in terms)
                            and (category == "ALL" or it.category == category))
                        else 0 for it in items], []
            bit = self.bitflag_filter_item
            return [bit if hit else 0 for hit in matched], []
        except Exception:
            import traceback
            traceback.print_exc()
            return [], []

    def draw_item(self, context, layout, data, item, icon, active_data,
                  active_propname, index, *extra):
        try:
            if item is None:
                return
            row = layout.row(align=True)
            icon_value = _thumbnail_icon(item)
            if icon_value:
                row.label(text=item.label or item.ident, icon_value=icon_value)
            else:
                row.label(text=item.label or item.ident, icon="MESH_DATA")
            sub = row.row(align=True)
            sub.alignment = "RIGHT"
            sub.label(text=item.ident)
        except Exception:
            import traceback
            traceback.print_exc()
            layout.label(text="enemy row draw error", icon="ERROR")


class MGR_OT_enemy_add(bpy.types.Operator):
    bl_idname = "mgr.enemy_add"
    bl_label = "Add Enemy At Cursor"
    bl_description = ("Create a new EnemySet spawn marker at the 3D cursor "
                      "with its model preview")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import enemies
        scene = context.scene
        if not hasattr(scene, "mgr_enemy_items"):
            self.report({"ERROR"}, "enemy properties missing; reload the addon")
            return {"CANCELLED"}
        item = _selected_enemy_item(scene)
        if item is None:
            self.report({"ERROR"}, "select an enemy type first")
            return {"CANCELLED"}
        entry = enemies.entry_by_model(item.ident)
        if entry is None:
            self.report({"ERROR"}, f"{item.ident} is not in the enemy catalog")
            return {"CANCELLED"}
        try:
            marker = enemies.add_enemy(
                entry["id"], entry["model"],
                set_type=int(scene.mgr_enemy_set_type),
                group_key=str(scene.mgr_enemy_group),
                yaw=float(scene.mgr_enemy_yaw),
                drop_floor=bool(scene.mgr_enemy_drop_floor),
                hp=int(scene.mgr_enemy_hp))
        except Exception as exc:
            self.report({"ERROR"}, f"add enemy failed: {exc}")
            return {"CANCELLED"}
        self.report({"INFO"},
                    f'added {item.label or entry["model"]} to '
                    f'{marker.get("mgr_enemy_group", "?")} ({marker.name})')
        return {"FINISHED"}


class MGR_OT_enemy_delete(bpy.types.Operator):
    bl_idname = "mgr.enemy_delete"
    bl_label = "Delete Selected Enemies"
    bl_description = ("Remove selected enemy spawn markers and their previews "
                      "(multi-select supported)")
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        from . import enemies
        targets = list(context.selected_objects)
        if context.active_object is not None:
            targets.append(context.active_object)
        names = enemies.delete_markers(targets)
        if not names:
            self.report({"ERROR"}, "select one or more enemy markers first")
            return {"CANCELLED"}
        if len(names) == 1:
            self.report({"INFO"}, f"removed {names[0]}")
        else:
            self.report({"INFO"},
                        f"removed {len(names)} enemies: {', '.join(names)}")
        return {"FINISHED"}


class MGR_PT_enemies(bpy.types.Panel):
    bl_label = "MGR Enemies"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MGR"

    def draw(self, context):
        try:
            self._draw_body(context)
        except Exception:
            import traceback
            traceback.print_exc()
            _write_panel_error("enemies panel draw:\n" + traceback.format_exc())
            self.layout.label(text="Enemies panel error (see console)",
                              icon="ERROR")

    def _draw_body(self, context):
        layout = self.layout
        scene = context.scene
        from . import enemies
        coll = bpy.data.collections.get("MGR_Phase")
        count = len([o for o in (coll.objects if coll else [])
                     if o.get("mgr_kind") == "enemy"])
        layout.label(text=f"{count} enemy markers")
        if not hasattr(scene, "mgr_enemy_items"):
            layout.label(text="Enemy properties are not registered", icon="ERROR")
            layout.label(text="Reload the addon or restart Blender")
            return
        if not enemies.catalog_exists():
            layout.label(text="No enemy catalog", icon="INFO")
            layout.label(text=str(enemies.ENEMIES_JSON))
            return
        if not scene.mgr_enemy_loaded or len(scene.mgr_enemy_items) == 0:
            layout.label(text="Loading enemy catalog...", icon="SORTTIME")
            _schedule_enemy_populate(scene)
            return
        row = layout.row(align=True)
        row.prop(scene, "mgr_enemy_query", text="", icon="VIEWZOOM")
        row = layout.row(align=True)
        row.prop(scene, "mgr_enemy_category", text="")
        _matched, matches = _enemy_match_state(scene)
        layout.label(text=f"{matches} / {len(scene.mgr_enemy_items)} enemy types")
        layout.template_list("MGR_UL_enemy_catalog", "", scene,
                             "mgr_enemy_items", scene, "mgr_enemy_index",
                             rows=9)

        item = _selected_enemy_item(scene)
        if item is None:
            return
        entry = enemies.entry_by_model(item.ident)
        if entry is None:
            return
        box = layout.box()
        split = box.split(factor=0.36)
        left = split.column()
        icon_value = _thumbnail_icon(item)
        if icon_value:
            left.template_icon(icon_value=icon_value, scale=4.0)
        else:
            left.label(text="(no thumbnail)", icon="IMAGE_DATA")
        info = split.column()
        info.label(text=item.label or entry.get("name") or item.ident,
                   icon="PROPERTIES")
        info.label(text=f'{entry.get("model", item.ident)}  '
                        f'{entry.get("hex", "")}')
        info.label(text=f'Id {entry.get("id", "?")} · '
                        f'{entry.get("category", "")}')
        info.label(text=f'Used {entry.get("usage", 0)}× in shipped levels')
        types = ", ".join(str(t) for t in entry.get("settypes", []))
        if types:
            info.label(text=f"SetTypes: {types}")

        spawn = layout.box()
        spawn.label(text="Spawn settings (next enemy only)")
        spawn.prop(scene, "mgr_enemy_set_type", text="SetType")
        spawn.prop(scene, "mgr_enemy_group", text="Group / wave")
        spawn.prop(scene, "mgr_enemy_yaw", text="Yaw")
        spawn.prop(scene, "mgr_enemy_drop_floor", text="Drop to floor")
        spawn.prop(scene, "mgr_enemy_hp", text="HP (-1 = default)")
        spawn.operator("mgr.enemy_add", icon="ADD")
        layout.operator("mgr.enemy_delete", icon="TRASH")
        layout.label(text="GROUP_00 spawns at mission start; GROUP_01 is the wave.",
                     icon="INFO")


_ENEMY_LOAD_TIMER = None


def _populate_enemy_job(scene_name=None):
    global _ENEMY_LOAD_TIMER
    _ENEMY_LOAD_TIMER = None
    if not hasattr(bpy.types.Scene, "mgr_enemy_items"):
        return None
    scene = None
    try:
        scene = bpy.context.scene
    except Exception:
        scene = None
    if scene is None and scene_name:
        scene = bpy.data.scenes.get(scene_name)
    if scene is None and bpy.data.scenes:
        scene = bpy.data.scenes[0]
    if scene is None:
        return None
    from . import enemies
    try:
        count = enemies.populate_scene(scene)
        scene.mgr_enemy_loaded = bool(count)
        if scene.mgr_enemy_index >= count:
            scene.mgr_enemy_index = 0
    except Exception:
        import traceback
        traceback.print_exc()
        _write_panel_error("enemy populate:\n" + traceback.format_exc())
        scene.mgr_enemy_loaded = False
    _tag_catalog_redraw()
    return None


def _schedule_enemy_populate(scene=None):
    global _ENEMY_LOAD_TIMER
    if _ENEMY_LOAD_TIMER is not None:
        return
    scene_name = None
    try:
        target = scene or bpy.context.scene
        scene_name = target.name
        if getattr(target, "mgr_enemy_loaded", False):
            return
    except Exception:
        pass
    try:
        _ENEMY_LOAD_TIMER = bpy.app.timers.register(
            lambda: _populate_enemy_job(scene_name), first_interval=0.05)
    except Exception as exc:
        print(f"MGR enemy catalog timer failed: {exc}")
        _ENEMY_LOAD_TIMER = None


class MGR_PT_panel(bpy.types.Panel):
    bl_label = "MGR Level Editor"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "MGR"

    def draw(self, context):
        layout = self.layout
        layout.operator("mgr.build_install")
        layout.operator("mgr.check_project")
        geometry = bpy.data.collections.get("MGR_CustomGeometry")
        if geometry is not None:
            count = len([o for o in geometry.all_objects if o.type == "MESH"])
            layout.label(text=f"{count} custom mesh(es)", icon="MESH_DATA")
        layout.separator()
        layout.operator("mgr.import_all", icon="IMPORT")
        layout.operator("mgr.stamp_material")
        layout.operator("mgr.duplicate_prop")
        layout.operator("mgr.delete_prop")
        layout.separator()
        layout.operator("mgr.add_box")
        try:
            _draw_selected_sections(layout, context)
        except Exception:
            import traceback
            traceback.print_exc()
            layout.label(text="details draw failed (see console)",
                         icon="ERROR")

def _draw_selected_sections(layout, context):
    # Only the enemy/spawn model preview lives in this panel. Prop
    # details belong to the MGR Prop Catalog panel (list selection),
    # and the breakable-box setting belongs to the MGR Pickups panel
    # (selected pickup markers there) -- neither shows here.
    # --- Enemy / spawn model preview --------------------------------
    marker = _selected_phase_marker(context)
    if marker is not None:
        from . import enemy_preview as _ep  # noqa: F401
        from .phase import enemy_label as _enemy_label
        box = layout.box()
        kind = str(marker.get("mgr_kind", "marker"))
        box.label(text=f"{kind.title()} Model Preview", icon="GHOST")
        if kind == "enemy":
            box.label(text=f"Spawns: {_enemy_label(marker.get('mgr_enemy_id', marker.get('mgr_id', '')), marker.get('mgr_enemy_type', ''))} "
                           f"(Id {marker.get('mgr_enemy_id', marker.get('mgr_id', '-'))}, "
                           f"SetType {marker.get('mgr_enemy_type', '-')})")
        model = str(marker.get("mgr_enemy_model")
                    or marker.get("mgr_preview_model") or "")
        if model:
            from . import catalog as _catalog
            entry = _catalog.entry_by_id(model)
            shown = (entry or {}).get("name") or model
            box.label(text=f"Model: {model} ({shown})")
        else:
            box.label(text="Model: none set")
        if "mgr_preview_model" in marker:
            box.prop(marker, '["mgr_preview_model"]', text="Model ID")
        else:
            box.label(text="No model set")
        row = box.row(align=True)
        row.operator("mgr.apply_enemy_preview", text="Apply", icon="ADD")
        row.operator("mgr.toggle_enemy_preview", text="Show/Hide",
                     icon="HIDE_OFF")


CLASSES = (MGR_AddonPreferences, MGR_PropCatalogItem, MGR_UL_prop_catalog,
           MGR_OT_catalog_reload,
           MGR_OT_catalog_add, MGR_OT_catalog_rename,
           MGR_OT_stamp_material, MGR_OT_check_project,
           MGR_OT_import_all, MGR_OT_build_install,
           MGR_OT_export_collision, MGR_OT_export_wmb,
           MGR_OT_export_ly2, MGR_OT_export_phase,
           MGR_OT_duplicate_prop, MGR_OT_delete_prop,
           MGR_OT_convert_prop_roots,
           MGR_OT_refresh_enemy_previews, MGR_OT_apply_enemy_preview,
           MGR_OT_toggle_enemy_preview,
           MGR_OT_add_box, MGR_PT_panel, MGR_PT_prop_catalog,
           MGR_OT_add_item, MGR_OT_export_items,
           MGR_OT_delete_item, MGR_PT_items,
            MGR_UL_enemy_catalog, MGR_OT_enemy_add, MGR_OT_enemy_delete,
            MGR_PT_enemies)


def _select_prop_parent(scene, depsgraph=None):
    for ob in list(bpy.context.selected_objects):
        if ob.type != "MESH" or "mgr_prop" not in ob:
            continue
        parent = ob.parent
        if parent is None or "mgr_prop" not in parent:
            continue
        ob.select_set(False)
        parent.select_set(True)
        bpy.context.view_layer.objects.active = parent


def _redraw(self, context):
    if context.area is not None:
        context.area.tag_redraw()


def _tag_catalog_redraw():
    try:
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
    except Exception:
        pass


def _populate_catalog_job(scene_name=None):
    """Populate the per-scene catalog items outside of a draw callback.

    Blender forbids writing to ID data-blocks while a panel is drawing; this
    runs from a timer/operator/load handler instead.
    """
    global _LOAD_TIMER, _POPULATE_ERROR
    _LOAD_TIMER = None
    if not hasattr(bpy.types.Scene, "mgr_catalog_items"):
        return None
    scene = None
    try:
        scene = bpy.context.scene
    except Exception:
        scene = None
    if scene is None and scene_name:
        scene = bpy.data.scenes.get(scene_name)
    if scene is None and bpy.data.scenes:
        scene = bpy.data.scenes[0]
    if scene is None or not hasattr(scene, "mgr_catalog_items"):
        return None
    from . import catalog
    try:
        entries = catalog.entries()
        if not entries:
            scene.mgr_catalog_items.clear()
            _invalidate_catalog_index()
            scene.mgr_catalog_loaded = False
            _POPULATE_ERROR = "catalog.json has no entries"
            _tag_catalog_redraw()
            return None
        catalog.populate_scene(scene)
        _invalidate_catalog_index()
        scene.mgr_catalog_loaded = True
        _POPULATE_ERROR = None
        if scene.mgr_catalog_index >= len(scene.mgr_catalog_items):
            scene.mgr_catalog_index = 0
    except Exception:
        import traceback
        traceback.print_exc()
        _write_panel_error("populate:\n" + traceback.format_exc())
        _POPULATE_ERROR = "catalog load failed (see console)"
    _tag_catalog_redraw()
    return None


def _schedule_catalog_populate(scene=None):
    global _LOAD_TIMER
    if _LOAD_TIMER is not None:
        return
    scene_name = None
    try:
        scene_name = (scene or bpy.context.scene).name
    except Exception:
        pass
    try:
        _LOAD_TIMER = bpy.app.timers.register(
            lambda: _populate_catalog_job(scene_name), first_interval=0.05)
    except Exception as exc:
        print(f"MGR catalog timer failed: {exc}")
        _LOAD_TIMER = None


def _load_catalog_after_load(*_args):
    try:
        from . import items as _items
        _items.clear_cache()
    except Exception:
        pass
    try:
        _populate_catalog_job()
    except Exception:
        _schedule_catalog_populate()
    try:
        _schedule_box_sync()
    except Exception:
        pass
    try:
        from . import enemy_preview as _enemy_preview
        _enemy_preview.clear_cache()
    except Exception:
        pass
    try:
        from . import enemies as _enemies
        _enemies.clear_cache()
    except Exception:
        pass
    try:
        _schedule_enemy_populate()
    except Exception:
        pass


def _ensure_item_props():
    """Create the pickup Scene properties if they are missing.

    Addon reloads can leave the panel class registered while the new Scene
    properties were never added. This is idempotent and safe to call anytime.
    """
    try:
        from . import items as _items
        presets = _items.presets()
        default = "598144365"
        if not any(item[0] == default for item in presets):
            default = presets[0][0] if presets else "CUSTOM"
    except Exception as exc:
        print(f"MGR item preset build failed: {exc}")
        presets = [("598144365", "LifePack", "health recovery"),
                   ("CUSTOM", "Custom alias...", "")]
        default = "598144365"
    scene = bpy.types.Scene
    if not hasattr(scene, "mgr_item_preset"):
        scene.mgr_item_preset = bpy.props.EnumProperty(
            name="Pickup alias", items=presets, default=default,
            update=_redraw)
    if not hasattr(scene, "mgr_item_alias"):
        scene.mgr_item_alias = bpy.props.StringProperty(
            name="Custom alias", default=default,
            description="Decimal or 0x eAlias value")
    if not hasattr(scene, "mgr_item_room"):
        scene.mgr_item_room = bpy.props.IntProperty(
            name="Room", default=769, min=0, max=65535,
            description="eRoom: numeric room name (r301 = 769, r302 = 770)")
    if not hasattr(scene, "mgr_item_allow_unused"):
        scene.mgr_item_allow_unused = bpy.props.BoolProperty(
            name="Allow risky items", default=False,
            description="Allow items not used by base phases or DLC-only items")
    if not hasattr(scene, "mgr_item_box_type"):
        scene.mgr_item_box_type = bpy.props.EnumProperty(
            name="Breakable box", items=BOX_TYPE_ITEMS, default="NONE",
            description="Box for the next pickup added with Add Pickup "
                        "At Cursor (None / red = attack / blue = precise cut)")


def _ensure_enemy_props():
    """Create the enemy-panel Scene properties if they are missing.

    The collection type (MGR_PropCatalogItem) must be registered first, so
    this runs after the CLASSES loop and from the repair timer.
    """
    scene = bpy.types.Scene
    if not hasattr(scene, "mgr_enemy_items"):
        scene.mgr_enemy_items = bpy.props.CollectionProperty(
            type=MGR_PropCatalogItem)
    if not hasattr(scene, "mgr_enemy_index"):
        scene.mgr_enemy_index = bpy.props.IntProperty(default=0)
    if not hasattr(scene, "mgr_enemy_loaded"):
        scene.mgr_enemy_loaded = bpy.props.BoolProperty(default=False)
    if not hasattr(scene, "mgr_enemy_query"):
        scene.mgr_enemy_query = bpy.props.StringProperty(
            name="Search", default="", update=_redraw)
    if not hasattr(scene, "mgr_enemy_category"):
        scene.mgr_enemy_category = bpy.props.EnumProperty(
            name="Category", items=ENEMY_CATEGORIES, default="ALL",
            update=_redraw)
    if not hasattr(scene, "mgr_enemy_set_type"):
        scene.mgr_enemy_set_type = bpy.props.IntProperty(
            name="SetType", default=0, min=0, max=255,
            description="SetInfo SetType (cyborgs: 1 = gun; 0 = default)")
    if not hasattr(scene, "mgr_enemy_group"):
        scene.mgr_enemy_group = bpy.props.EnumProperty(
            name="Group", items=_enemy_group_items,
            description="GroupList that receives the new enemy")
    if not hasattr(scene, "mgr_enemy_yaw"):
        scene.mgr_enemy_yaw = bpy.props.FloatProperty(
            name="Yaw", default=0.0, subtype="ANGLE",
            min=-math.tau, max=math.tau,
            description="Game yaw applied to the new enemy (radians)")
    if not hasattr(scene, "mgr_enemy_drop_floor"):
        scene.mgr_enemy_drop_floor = bpy.props.BoolProperty(
            name="Drop to floor", default=False,
            description="Align the model's feet with world Z=0")
    if not hasattr(scene, "mgr_enemy_hp"):
        scene.mgr_enemy_hp = bpy.props.IntProperty(
            name="HP", default=-1,
            description="SetInfo Hp; -1 keeps the game default")
    return True


_ENSURE_TIMER = None


def _ensure_props_job():
    global _ENSURE_TIMER
    _ENSURE_TIMER = None
    try:
        _ensure_item_props()
    except Exception as exc:
        print(f"MGR item property repair failed: {exc}")
    try:
        _ensure_enemy_props()
    except Exception as exc:
        print(f"MGR enemy property repair failed: {exc}")
    return None


def _schedule_ensure_props():
    global _ENSURE_TIMER
    if _ENSURE_TIMER is not None:
        return
    if hasattr(bpy.types.Scene, "mgr_item_preset"):
        return
    try:
        _ENSURE_TIMER = bpy.app.timers.register(_ensure_props_job,
                                                first_interval=0.1)
    except Exception as exc:
        print(f"MGR item property timer failed: {exc}")
        _ENSURE_TIMER = None


# Repair a partial addon reload (new panel code, old Scene properties).
_schedule_ensure_props()


def _drop_stale_submodules():
    """Forget cached submodules so an addon reload picks up edited files.

    Blender re-executes this package's __init__ on enable but keeps already
    imported submodules in sys.modules (and as package attributes). Without
    this, a re-enabled addon runs new UI code against old helper modules.
    """
    package = __package__
    module = sys.modules.get(package)
    for name in [n for n in list(sys.modules)
                 if n.startswith(package + ".")]:
        sys.modules.pop(name, None)
        if module is not None:
            attr = name[len(package) + 1:].split(".")[0]
            if attr in module.__dict__:
                delattr(module, attr)


BOX_TYPE_ITEMS = (
    ("NONE", "None", "Ordinary prop, no breakable item box"),
    ("RED", "Red box", "Breakable box opened by simply attacking it"),
    ("BLUE", "Blue box", "Breakable box opened only by a precise cut"),
)


def _on_box_type_update(obj, context):
    # Mirror the RNA enum into a custom property so export (and older saved
    # scenes) can read one canonical value.
    try:
        obj["mgr_box_type_value"] = str(obj.mgr_box_type)
    except Exception:
        pass


def _ensure_object_props():
    """Object RNA props for the prop panel (idempotent, reload-safe)."""
    obj_type = bpy.types.Object
    if not hasattr(obj_type, "mgr_box_type"):
        obj_type.mgr_box_type = bpy.props.EnumProperty(
            name="Breakable box", items=BOX_TYPE_ITEMS, default="NONE",
            update=_on_box_type_update,
            description="Treasure box behaviour for this prop "
                        "(None / red = attack / blue = precise cut)")


_BOX_SYNC_TIMER = None


def _sync_box_values_job():
    global _BOX_SYNC_TIMER
    _BOX_SYNC_TIMER = None
    try:
        for ob in bpy.data.objects:
            value = ob.get("mgr_box_type_value")
            if value and str(value) != str(getattr(ob, "mgr_box_type", "")):
                ob.mgr_box_type = str(value)
    except Exception as exc:
        print(f"MGR box-type sync failed: {exc}")
    return None


def _schedule_box_sync():
    global _BOX_SYNC_TIMER
    if _BOX_SYNC_TIMER is not None:
        return
    try:
        _BOX_SYNC_TIMER = bpy.app.timers.register(
            _sync_box_values_job, first_interval=0.5)
    except Exception:
        _BOX_SYNC_TIMER = None


def register():
    _drop_stale_submodules()
    _ensure_item_props()
    _ensure_object_props()
    _schedule_box_sync()
    for c in CLASSES:
        bpy.utils.register_class(c)
    scene = bpy.types.Scene
    scene.mgr_catalog_items = bpy.props.CollectionProperty(
        type=MGR_PropCatalogItem)
    scene.mgr_catalog_index = bpy.props.IntProperty(default=0)
    scene.mgr_catalog_loaded = bpy.props.BoolProperty(default=False)
    scene.mgr_catalog_query = bpy.props.StringProperty(
        name="Search", default="", update=_redraw)
    scene.mgr_catalog_category = bpy.props.EnumProperty(
        name="Category", items=CATALOG_CATEGORIES, default="ALL",
        update=_redraw)
    scene.mgr_catalog_yaw = bpy.props.FloatProperty(
        name="Yaw", default=0.0, min=-360.0, max=360.0, subtype="ANGLE",
        description="Yaw applied to the new prop (degrees)")
    scene.mgr_catalog_drop_floor = bpy.props.BoolProperty(
        name="Drop to floor", default=True)
    _ensure_enemy_props()
    if _select_prop_parent not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_select_prop_parent)
    if _load_catalog_after_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_load_catalog_after_load)
    _schedule_catalog_populate()
    _schedule_enemy_populate()


def unregister():
    global _PREVIEWS, _LOAD_TIMER, _POPULATE_ERROR, _ENSURE_TIMER
    global _ENEMY_LOAD_TIMER
    if _ENSURE_TIMER is not None:
        try:
            bpy.app.timers.unregister(_ENSURE_TIMER)
        except Exception:
            pass
        _ENSURE_TIMER = None
    if _LOAD_TIMER is not None:
        try:
            bpy.app.timers.unregister(_LOAD_TIMER)
        except Exception:
            pass
        _LOAD_TIMER = None
    if _ENEMY_LOAD_TIMER is not None:
        try:
            bpy.app.timers.unregister(_ENEMY_LOAD_TIMER)
        except Exception:
            pass
        _ENEMY_LOAD_TIMER = None
    _POPULATE_ERROR = None
    if _select_prop_parent in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_select_prop_parent)
    if _load_catalog_after_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_load_catalog_after_load)
    if _PREVIEWS is not None:
        bpy.utils.previews.remove(_PREVIEWS)
        _PREVIEWS = None
    _THUMB_ICONS.clear()
    _invalidate_catalog_index()
    for attr in ("mgr_catalog_items", "mgr_catalog_index",
                 "mgr_catalog_loaded", "mgr_catalog_query",
                 "mgr_catalog_category",
                 "mgr_catalog_yaw", "mgr_catalog_drop_floor",
                 "mgr_item_preset", "mgr_item_alias", "mgr_item_room",
                 "mgr_item_allow_unused", "mgr_item_box_type",
                 "mgr_enemy_items", "mgr_enemy_index", "mgr_enemy_loaded",
                 "mgr_enemy_query", "mgr_enemy_category",
                 "mgr_enemy_set_type", "mgr_enemy_group", "mgr_enemy_yaw",
                 "mgr_enemy_drop_floor", "mgr_enemy_hp"):
        try:
            delattr(bpy.types.Scene, attr)
        except AttributeError:
            pass
    try:
        from . import enemies as _enemies
        _enemies.clear_cache()
    except Exception:
        pass
    try:
        delattr(bpy.types.Object, "mgr_box_type")
    except AttributeError:
        pass
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)


if __name__ == "__main__":
    register()
