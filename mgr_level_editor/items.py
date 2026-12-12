"""ItemInsta pickups: import, visualize and author phase item instances.

Static level props are LY2 groups. Pickups (health, ammo, weapons, grenades)
are separate ``InstaUnit`` records in ``pNNN_ItemInsta.bxm`` inside
``phe/pNNN.dat``. This module:

* reads the current custom phase's ItemInsta,
* imports each unit as a visible marker under ``MGR_Items``,
* lets new pickups be placed at the 3D cursor,
* exports edited/new units back to ``phase_edited/pe01_ItemInsta.bxm`` for the
  Build & Install phase merge.

Aliases come from ``catalog/items.json`` (built by
``tools/build_item_aliases.py`` from ``core.dat`` -> ``itemlist.bxm``). Unknown
values are shown by number.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
from mathutils import Matrix

from . import bxm
from .dat import parse_inner_dat

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
ADDON = ROOT / "reversing/addon"
WORK = ROOT / "reversing/level-structure/work"
GAME_DIR = Path("D:/Games/MGR_ModCopy")
PROPS_DIR = ADDON / "catalog/props"
PHASE = WORK / "phase_current/pe01.dat"
BUILD_PHASE = WORK / "enemyset/pe01.dat.decompressed"
EDIT_DIR = WORK / "editor"
OUT = EDIT_DIR / "phase_edited/pe01_ItemInsta.bxm"
ALIASES_PATH = ADDON / "catalog/items.json"
USAGE_PATH = ADDON / "catalog/item_usage.json"
COLLECTION = "MGR_Items"
DEFAULT_ROOM = 769  # r301 -> 0x301
ITEM_SUFFIX = "_iteminsta.bxm"

# Fallback if items.json has not been built yet.
FALLBACK_ALIASES = {
    598144365: {"disp": "LifePack", "type_name": "consumable",
                "name": "ライフ回復", "obj": "it0060"},
    227719951: {"disp": "EnergyPack", "type_name": "consumable",
                "name": "エネルギー回復", "obj": "it0060"},
    939576182: {"disp": "RPG", "type_name": "weapon", "name": "RPG",
                "obj": "it0020"},
    1888087404: {"disp": "Stinger", "type_name": "weapon",
                "name": "スティンガー", "obj": "it0030"},
    1260451758: {"disp": "Grenade", "type_name": "grenade",
                "name": "グレネード", "obj": "it0130"},
    550416642: {"disp": "SmokeGranade", "type_name": "grenade",
                "name": "スモークグレネード", "obj": "it0131"},
    309329083: {"disp": "ChaffGranade", "type_name": "grenade",
                "name": "チャフグレネード", "obj": "it0132"},
    1893524688: {"disp": "EMPGranade", "type_name": "grenade",
                "name": "EMPグレネード", "obj": "it0133"},
    506665947: {"disp": "InfoChip(M)", "type_name": "money",
                "name": "お金（中）", "obj": "it0011"},
    1977049061: {"disp": "HddDrive", "type_name": "upgrade", "name": "HDD",
                "obj": "it0200"},
    367591894: {"disp": "VRPda", "type_name": "vr", "name": "VR用端末",
                "obj": "bm0700"},
    575669821: {"disp": "3D Photograph", "type_name": "collectible",
                "name": "雑誌", "obj": "it0000"},
}

# User-facing names that intentionally differ from the game's DispName.
DISPLAY_OVERRIDES = {
    575669821: "3D Photograph",  # game DispName: Freepaper
}

# Short explanations for the common pickups.
NOTES = {
    598144365: "health recovery",
    227719951: "energy recovery",
    939576182: "rocket launcher",
    1888087404: "homing missile launcher",
    1260451758: "grenade",
    550416642: "smoke grenade",
    309329083: "chaff grenade",
    1893524688: "EMP grenade",
    506665947: "money",
    1977049061: "HDD upgrade",
    367591894: "VR terminal",
}

_ALIASES = None
_USAGE = None
_MESHES = {}
_MODEL_MESHES = {}


def model_id(alias):
    """Game model id used by an item alias (None when it has no mesh)."""
    entry = alias_entry(alias)
    obj = (entry or {}).get("obj") or ""
    if obj in ("itf000", "itf001"):  # DLC-only items absent from base archives
        return None
    return obj or None


def _model_meshes(model):
    """Build (and cache) the real WMB meshes for an item's ObjId."""
    from . import props as prop_import
    cached = _MODEL_MESHES.get(model)
    if cached:
        try:
            if all(bpy.data.meshes.get(me.name) is me for me, *_ in cached):
                return cached
        except (ReferenceError, RuntimeError, AttributeError):
            pass
        _MODEL_MESHES.pop(model, None)
    wmb = prop_import._load_wmb(GAME_DIR, model, PROPS_DIR)
    if wmb is None:
        return []
    chunks = prop_import._load_dds_chunks(GAME_DIR, model, PROPS_DIR)
    built = prop_import._build_meshes(wmb, model, chunks)
    _MODEL_MESHES[model] = built
    return built


def aliases():
    """Load alias -> item definition from items.json (cached)."""
    global _ALIASES
    if _ALIASES is not None:
        return _ALIASES
    data = {}
    if ALIASES_PATH.exists():
        try:
            doc = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))
            for item in doc.get("items", []):
                try:
                    data[int(item["alias"])] = item
                except (KeyError, TypeError, ValueError):
                    continue
        except Exception as exc:
            print(f"MGR item alias table error: {exc}")
    if not data:
        data = {alias: dict(value, alias=alias)
                for alias, value in FALLBACK_ALIASES.items()}
    _ALIASES = data
    return data


def alias_entry(alias):
    try:
        return aliases().get(int(alias))
    except (TypeError, ValueError):
        return None


def usage():
    """Load alias usage from shipped phases (cached)."""
    global _USAGE
    if _USAGE is not None:
        return _USAGE
    data = {}
    if USAGE_PATH.exists():
        try:
            doc = json.loads(USAGE_PATH.read_text(encoding="utf-8"))
            for key, rec in doc.get("aliases", {}).items():
                try:
                    data[int(key)] = rec
                except (TypeError, ValueError):
                    continue
        except Exception as exc:
            print(f"MGR item usage table error: {exc}")
    _USAGE = data
    return data


def usage_entry(alias):
    try:
        return usage().get(int(alias))
    except (TypeError, ValueError):
        return None


def alias_used(alias):
    rec = usage_entry(alias)
    return True if rec is None else bool(rec.get("used"))


def alias_dlc_only(alias):
    rec = usage_entry(alias)
    return bool(rec.get("dlc_only")) if rec else False


def alias_risky(alias):
    """True for aliases the shipped base phases never place (or DLC-only)."""
    rec = usage_entry(alias)
    if rec is None:
        return False
    return (not rec.get("used")) or bool(rec.get("dlc_only"))


def alias_tag(alias):
    if not alias_used(alias):
        return "UNUSED"
    if alias_dlc_only(alias):
        return "DLC-only"
    return ""


def display_name(alias, entry=None):
    """User-facing item name, honoring curated display overrides."""
    try:
        alias = int(alias)
    except (TypeError, ValueError):
        return f"Item {alias}"
    if alias in DISPLAY_OVERRIDES:
        return DISPLAY_OVERRIDES[alias]
    entry = entry if entry is not None else alias_entry(alias)
    return (entry or {}).get("disp") or f"Item {alias}"


def alias_label(alias):
    entry = alias_entry(alias)
    if entry is None:
        return f"Item {alias}"
    label = display_name(alias, entry)
    note = NOTES.get(int(alias))
    if note:
        label = f"{label} — {note}"
    tag = alias_tag(alias)
    if tag:
        label = f"{label} [{tag}]"
    return label


def alias_slug(alias):
    slug = "".join(ch for ch in display_name(alias)
                   if ch.isalnum() or ch in "_-")
    return slug or f"Item{alias}"


def is_known(alias):
    return alias_entry(alias) is not None


def presets():
    out = []
    used = set()
    for alias, entry in aliases().items():
        label = display_name(alias, entry)
        note = NOTES.get(alias)
        if note:
            label = f"{label} — {note}"
        tag = alias_tag(alias)
        if tag:
            label = f"{label} [{tag}]"
        if label in used:
            label = f"{label} [{entry.get('alias_hex', alias)}]"
        used.add(label)
        desc = f'{entry.get("type_name", "item")}: {entry.get("name", "")}'
        if entry.get("obj"):
            desc += f' ({entry["obj"]})'
        if tag:
            desc += f"; {tag} in shipped levels"
        out.append((str(alias), label, desc))
    out.append(("CUSTOM", "Custom alias...", "Enter a decimal or 0x alias"))
    return out


def phase_path():
    return PHASE if PHASE.exists() else BUILD_PHASE


def item_blob(path=None):
    raw = Path(path or phase_path()).read_bytes()
    entries = parse_inner_dat(raw)
    entry = next((e for e in entries
                  if e["name"].lower().endswith(ITEM_SUFFIX)), None)
    if entry is None:
        raise ValueError(f"no *{ITEM_SUFFIX} in {path or phase_path()}")
    return raw[entry["offset"]:entry["offset"] + entry["size"]]


def load(path=None):
    """Return the parsed BXM, logical tree and inner InstaList node."""
    blob = item_blob(path)
    parsed = bxm.parse(blob)
    tree = bxm.build_tree(parsed)
    inner = tree.children[0] if tree.children else None
    if inner is None or inner.name != "InstaList":
        raise ValueError("unexpected ItemInsta tree")
    return {"blob": blob, "parsed": parsed, "tree": tree, "inner": inner}


def fields(unit):
    return {c.name: c.value for c in unit.children}


def units(tree):
    inner = tree.children[0]
    return [c for c in inner.children if c.name == "InstaUnit"]


def game_to_blender(pos):
    """Game (x, y_up, z) -> Blender (x, y, z)."""
    return (pos[0], -pos[2], pos[1])


def blender_to_game(loc):
    """Blender (x, y, z) -> game (x, y_up, z)."""
    return (loc[0], loc[2], -loc[1])


def _vec3(text):
    return [float(v) for v in (text or "").split()[:3]]


def _num(value):
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text if text not in ("-0", "") else "0"


def _set_field(unit, name, value):
    for child in unit.children:
        if child.name == name:
            child.value = str(value)
            return
    node = bxm.Node(name, str(value))
    unit.children.append(node)


def ensure_collection():
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(coll)
    return coll


def clear_items():
    global _MESHES, _MODEL_MESHES
    model_names = {me.name for built in _MODEL_MESHES.values()
                   for me, *_rest in built}
    _MESHES = {}
    _MODEL_MESHES = {}
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        return 0
    count = 0
    for ob in list(coll.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
        count += 1
    # Drop orphaned marker/model meshes from a previous import.
    for me in list(bpy.data.meshes):
        if me.users == 0 and (me.name.startswith("MGR_Item_")
                              or me.name in model_names):
            bpy.data.meshes.remove(me)
    return count


def clear_cache():
    """Forget cached meshes; call after opening another .blend."""
    global _MESHES, _MODEL_MESHES
    _MESHES = {}
    _MODEL_MESHES = {}


def remove_marker(empty):
    """Remove one marker and its gizmo child."""
    name = empty.name
    for child in list(empty.children):
        bpy.data.objects.remove(child, do_unlink=True)
    bpy.data.objects.remove(empty, do_unlink=True)
    return name


def marker_for(ob):
    """Resolve an object (gizmo child or marker) to its pickup marker."""
    while ob is not None:
        if ob.type == "EMPTY" and "mgr_item_alias" in ob:
            return ob
        ob = ob.parent
    return None


def remove_markers(objects):
    """Remove every pickup marker referenced by objects; returns marker names."""
    names = []
    seen = set()
    for ob in objects:
        marker = marker_for(ob)
        if marker is None or marker.name in seen:
            continue
        seen.add(marker.name)
        names.append(marker.name)
    for name in names:
        ob = bpy.data.objects.get(name)
        if ob is not None:
            remove_marker(ob)
    return names


def _material(known):
    name = "MGR_Item_Known" if known else "MGR_Item_Unknown"
    mat = bpy.data.materials.get(name)
    if mat is not None:
        return mat
    color = (1.0, 0.42, 0.05, 1.0) if known else (0.65, 0.68, 0.78, 1.0)
    mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.metallic = 0.0
    mat.roughness = 0.55
    mat.use_nodes = True
    tree = mat.node_tree
    if tree is not None:
        bsdf = tree.nodes.get("Principled BSDF")
        if bsdf is not None:
            bsdf.inputs["Base Color"].default_value = color
            bsdf.inputs["Metallic"].default_value = 0.0
            bsdf.inputs["Roughness"].default_value = 0.55
            for key in ("Emission Color", "Emission"):
                socket = bsdf.inputs.get(key)
                if socket is not None:
                    socket.default_value = color
            socket = bsdf.inputs.get("Emission Strength")
            if socket is not None:
                socket.default_value = 0.35
    return mat


def _item_mesh(known):
    key = bool(known)
    cached = _MESHES.get(key)
    if cached is not None:
        try:
            # A cached Mesh becomes invalid when another .blend is loaded.
            if bpy.data.meshes.get(cached.name) is cached:
                return cached
        except (ReferenceError, RuntimeError, AttributeError):
            pass
        _MESHES.pop(key, None)
    # Small octahedron; cheap and visible in any viewport shading mode.
    r = 0.35
    verts = [(r, 0, 0), (-r, 0, 0), (0, r, 0), (0, -r, 0),
             (0, 0, r), (0, 0, -r)]
    faces = [(0, 2, 4), (2, 1, 4), (1, 3, 4), (3, 0, 4),
             (2, 0, 5), (1, 2, 5), (3, 1, 5), (0, 3, 5)]
    me = bpy.data.meshes.new(f"MGR_Item_{'Known' if known else 'Unknown'}")
    me.from_pydata(verts, [], faces)
    me.update()
    me.materials.append(_material(known))
    _MESHES[key] = me
    return me


# Breakable TreasureBox (contains this pickup) lives in InstaUnit.eFlag:
#   0x40000000             -> box present, attack to break (red)
#   0x40000000 | 0x04000000 -> box present, precise cut first (blue/locked)
# Verified in EXE (FUN_00954e90 spawn gate, FUN_005ebf50 break gate) and in
# 154 vanilla boxed units. Other eFlag bits are preserved untouched.
BOX_BITS = {"NONE": 0, "RED": 0x40000000, "BLUE": 0x44000000}
BOX_MASK = 0x44000000


def box_type_for_eflag(eflag):
    try:
        eflag = int(eflag)
    except (TypeError, ValueError):
        return "NONE"
    if eflag & 0x04000000:
        return "BLUE"
    if eflag & 0x40000000:
        return "RED"
    return "NONE"


def eflag_for_box(orig_eflag, box_type):
    """eFlag with only the two box bits replaced; all other bits preserved."""
    try:
        orig = int(orig_eflag)
    except (TypeError, ValueError):
        orig = 0
    return (orig & ~BOX_MASK & 0xFFFFFFFF) | BOX_BITS.get(
        str(box_type or "NONE").upper(), 0)


def marker_box_type(marker):
    # The custom mirror is canonical: it is what scenes saved before the RNA
    # enum existed carry, and the enum's update callback keeps it in sync.
    value = (marker.get("mgr_box_type_value")
             or getattr(marker, "mgr_box_type", None)
             or marker.get("mgr_box_type") or "NONE")
    return str(value).upper() if str(value).upper() in BOX_BITS else "NONE"


def _make_item(name, alias, room, eid, src, pos, *, radius=0.5,
               top_off=0.5, bottom_off=-0.5, yaw=0.0, erot=None, eflag=0):
    coll = ensure_collection()
    empty = bpy.data.objects.new(name, None)
    coll.objects.link(empty)
    empty.empty_display_type = "SPHERE"
    empty.empty_display_size = 0.45
    empty.show_in_front = True
    empty.location = game_to_blender(pos)
    empty.rotation_mode = "XYZ"
    empty.rotation_euler = (0.0, 0.0, yaw)
    empty.color = ((1.0, 0.42, 0.05, 1.0) if is_known(alias)
                   else (0.65, 0.68, 0.78, 1.0))
    empty["mgr_item"] = 1
    empty["mgr_item_src"] = int(src)
    empty["mgr_item_alias"] = int(alias)
    empty["mgr_item_id"] = int(eid)
    empty["mgr_item_room"] = int(room)
    empty["mgr_item_name"] = alias_label(alias)
    empty["mgr_item_radius"] = float(radius)
    empty["mgr_item_top_off"] = float(top_off)
    empty["mgr_item_bottom_off"] = float(bottom_off)
    empty["mgr_item_yaw0"] = float(yaw)
    empty["mgr_item_orig_x"] = float(pos[0])
    empty["mgr_item_orig_y"] = float(pos[1])
    empty["mgr_item_orig_z"] = float(pos[2])
    empty["mgr_item_orig_top"] = float(pos[1] + top_off)
    empty["mgr_item_orig_bottom"] = float(pos[1] + bottom_off)
    empty["mgr_item_orig_alias"] = int(alias)
    empty["mgr_item_orig_room"] = int(room)
    # Hex string: Blender ID ints cannot hold eFlag values >= 2**31.
    empty["mgr_item_orig_eflag"] = f"0x{int(eflag) & 0xFFFFFFFF:08X}"
    box_type = box_type_for_eflag(eflag)
    empty["mgr_box_type_value"] = box_type
    try:
        empty.mgr_box_type = box_type
    except Exception:
        pass

    mesh_ob = bpy.data.objects.new(name + "_gizmo", _item_mesh(is_known(alias)))
    coll.objects.link(mesh_ob)
    mesh_ob.parent = empty
    mesh_ob.matrix_parent_inverse = Matrix.Identity(4)
    mesh_ob.location = (0.0, 0.0, 0.0)
    mesh_ob.hide_select = True
    mesh_ob["mgr_item"] = 1
    mesh_ob["mgr_item_src"] = int(src)

    # Visual helper: the real item model named by the alias's ObjId. It is
    # never exported and never selectable; the empty remains the handle.
    model = model_id(alias)
    preview = []
    if model:
        try:
            built = _model_meshes(model)
        except Exception as exc:
            print(f"MGR item model {model} could not be loaded: {exc}")
            built = []
        pitch, _myaw, roll = (erot or (0.0, 0.0, 0.0))[:3]
        for mi, (me, bidx, mesh_name, vmeta) in enumerate(built):
            ob = bpy.data.objects.new(f"{name}_model_{mi}", me)
            coll.objects.link(ob)
            ob.parent = empty
            ob.matrix_parent_inverse = Matrix.Identity(4)
            ob.location = (0.0, 0.0, 0.0)
            ob.rotation_mode = "XYZ"
            # Game Y-up model -> Blender Z-up, plus the instance's authored
            # pitch/roll; the marker already carries the yaw.
            ob.rotation_euler = (math.radians(90) + float(pitch), 0.0,
                                 float(roll))
            ob.hide_select = True
            ob.hide_render = True
            ob["mgr_item"] = 1
            ob["mgr_item_src"] = int(src)
            ob["mgr_item_preview"] = 1
            ob["mgr_item_model"] = model
            if vmeta:
                from .props import hide_variant_viewport
                hide_variant_viewport(ob, True)
            preview.append(ob)
    if preview:
        mesh_ob.hide_set(True)
    return empty


def import_items(path=None, replace=True):
    """Import the phase's ItemInsta units into MGR_Items markers."""
    data = load(path)
    if replace:
        clear_items()
    created = []
    for i, unit in enumerate(units(data["tree"])):
        f = fields(unit)
        pos = _vec3(f.get("ePos"))
        top = float(f.get("Top", pos[1] + 0.5))
        bottom = float(f.get("Bottom", pos[1] - 0.5))
        radius = float(f.get("Radius", 0.5))
        alias = int(f.get("eAlias", 0))
        eid = int(f.get("eId", i))
        room = int(f.get("eRoom", DEFAULT_ROOM))
        try:
            erot = [float(v) for v in f.get("eRot", "").split()[:3]]
        except ValueError:
            erot = [0.0, 0.0, 0.0]
        while len(erot) < 3:
            erot.append(0.0)
        name = f"item_{eid:02d}_{alias_slug(alias)}"
        created.append(_make_item(
            name, alias, room, eid, i, pos, radius=radius,
            top_off=top - pos[1], bottom_off=bottom - pos[1],
            yaw=erot[1], erot=erot,
            eflag=int(f.get("eFlag", 0) or 0)))
    return created


def add_item(alias, room=DEFAULT_ROOM, location=None, name=None,
             box_type="NONE"):
    """Create a new pickup marker at the 3D cursor (or ``location``)."""
    alias = int(alias)
    coll = ensure_collection()
    if location is None:
        location = bpy.context.scene.cursor.location
    game = blender_to_game(location)
    existing = [o for o in coll.objects
                if o.type == "EMPTY" and int(o.get("mgr_item_src", 0)) < 0]
    label = name or f"item_new_{len(existing) + 1:02d}_{alias_slug(alias)}"
    return _make_item(label, alias, room, -1, -1, game,
                      eflag=BOX_BITS.get(str(box_type or "NONE").upper(), 0))


def _update_unit(unit, ob):
    f = fields(unit)
    pos = blender_to_game(ob.location)
    old_tail = (f.get("oldTrans", "").split() + ["0"])[3]
    epos_tail = (f.get("ePos", "").split() + ["1"])[3]
    _set_field(unit, "oldTrans",
               f"{_num(pos[0])} {_num(pos[1])} {_num(pos[2])} {old_tail}")
    _set_field(unit, "ePos",
               f"{_num(pos[0])} {_num(pos[1])} {_num(pos[2])} {epos_tail}")
    orig_y = float(ob.get("mgr_item_orig_y", pos[1]))
    orig_top = float(ob.get("mgr_item_orig_top", pos[1] + 0.5))
    orig_bottom = float(ob.get("mgr_item_orig_bottom", pos[1] - 0.5))
    dy = pos[1] - orig_y
    _set_field(unit, "Top", _num(orig_top + dy))
    _set_field(unit, "Bottom", _num(orig_bottom + dy))
    _set_field(unit, "Radius", _num(ob.get("mgr_item_radius", 0.5)))
    _set_field(unit, "eAlias", int(ob.get("mgr_item_alias", f.get("eAlias", 0))))
    _set_field(unit, "eRoom", int(ob.get("mgr_item_room", f.get("eRoom", DEFAULT_ROOM))))
    orig_eflag = int(str(ob.get("mgr_item_orig_eflag", f.get("eFlag", 0) or 0)), 0)
    _set_field(unit, "eFlag", eflag_for_box(orig_eflag, marker_box_type(ob)))
    yaw = float(ob.rotation_euler.z)
    if abs(yaw - float(ob.get("mgr_item_yaw0", 0.0))) > 1e-4:
        _set_field(unit, "eRot", f"0 {_num(yaw)} 0 1")


def _changed(ob):
    """True when the marker differs from the unit it was imported from."""
    loc = blender_to_game(ob.location)
    orig = (float(ob.get("mgr_item_orig_x", loc[0])),
            float(ob.get("mgr_item_orig_y", loc[1])),
            float(ob.get("mgr_item_orig_z", loc[2])))
    if any(abs(loc[i] - orig[i]) > 1e-5 for i in range(3)):
        return True
    if int(ob.get("mgr_item_alias", 0)) != int(ob.get("mgr_item_orig_alias", 0)):
        return True
    if int(ob.get("mgr_item_room", DEFAULT_ROOM)) != int(ob.get("mgr_item_orig_room", DEFAULT_ROOM)):
        return True
    if abs(float(ob.rotation_euler.z) - float(ob.get("mgr_item_yaw0", 0.0))) > 1e-4:
        return True
    orig_eflag = int(str(ob.get("mgr_item_orig_eflag", 0)), 0)
    if eflag_for_box(orig_eflag, marker_box_type(ob)) != orig_eflag:
        return True
    return False


def _fill_new_unit(unit, ob, eid):
    f = fields(unit)
    pos = blender_to_game(ob.location)
    room = int(ob.get("mgr_item_room", f.get("eRoom", DEFAULT_ROOM)))
    _set_field(unit, "eId", eid)
    _set_field(unit, "eAlias", int(ob["mgr_item_alias"]))
    _set_field(unit, "eRoom", room)
    _set_field(unit, "oldTrans", f"{_num(pos[0])} {_num(pos[1])} {_num(pos[2])} 0")
    _set_field(unit, "ePos", f"{_num(pos[0])} {_num(pos[1])} {_num(pos[2])} 1")
    _set_field(unit, "eRot", f"0 {_num(ob.rotation_euler.z)} 0 1")
    _set_field(unit, "Top", _num(pos[1] + 0.5))
    _set_field(unit, "Bottom", _num(pos[1] - 0.5))
    _set_field(unit, "Radius", "0.5")
    _set_field(unit, "Type", "1")
    _set_field(unit, "Flag", "0")
    _set_field(unit, "PreCheckRadiusSqr", "0")
    _set_field(unit, "Trans", "0 0 0 1")
    _set_field(unit, "RoomOffset", "0 0 0 1")
    _set_field(unit, "eAreaOffset", "0 0 0 1")
    _set_field(unit, "eFlag", BOX_BITS.get(marker_box_type(ob), 0))
    _set_field(unit, "eRepop", "0")
    _set_field(unit, "eNextPhase", "4294967295")
    _set_field(unit, "eWork1", "0")
    _set_field(unit, "eWork2", "0")
    _set_field(unit, "eWorkf1", "0")
    _set_field(unit, "eWorkf2", "0")
    _set_field(unit, "eDiff", "4294967295")


def export_items(out_path=OUT, path=None):
    """Apply marker edits and write the phase_edited ItemInsta BXM."""
    data = load(path)
    inner = data["inner"]
    base_units = [c for c in inner.children if c.name == "InstaUnit"]
    coll = bpy.data.collections.get(COLLECTION)
    objects = [o for o in (coll.objects if coll else [])
               if o.type == "EMPTY" and "mgr_item_alias" in o]
    by_src = {}
    new_objects = []
    for ob in objects:
        src = int(ob.get("mgr_item_src", -1))
        if src >= 0:
            by_src[src] = ob
        else:
            new_objects.append(ob)

    max_id = 0
    for unit in base_units:
        try:
            max_id = max(max_id, int(fields(unit).get("eId", 0)))
        except ValueError:
            pass

    has_imported = any(int(ob.get("mgr_item_src", -1)) >= 0 for ob in objects)
    kept = []
    for i, unit in enumerate(base_units):
        if not has_imported:
            # No imported markers: keep every existing unit untouched, then
            # append the newly added ones. Prevents an accidental wipe when
            # the user adds a pickup without importing first.
            kept.append(unit)
            continue
        ob = by_src.get(i)
        if ob is None:
            continue  # user deleted the marker -> drop the unit
        if _changed(ob):
            _update_unit(unit, ob)
        kept.append(unit)

    template = base_units[0] if base_units else None
    if new_objects and template is None:
        raise ValueError("no existing InstaUnit to use as a template")
    for ob in sorted(new_objects, key=lambda o: o.name):
        max_id += 1
        unit = template.clone()
        bxm.clear_orig(unit)
        _fill_new_unit(unit, ob, max_id)
        kept.append(unit)

    inner.children = kept
    blob = bxm.serialize(data["tree"], data["parsed"])
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(blob)
    return {"count": len(kept), "base": len(base_units),
            "new": len(new_objects), "out": str(out), "size": len(blob)}
