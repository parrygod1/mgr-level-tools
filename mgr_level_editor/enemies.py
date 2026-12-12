"""Enemy spawn authoring: catalog, markers and EnemySet export.

Enemy spawns are ``SetInfo`` records in ``pe01_EnemySet.bxm`` inside
``phe/pe01.dat``.  This module:

* loads the spawnable-enemy table built by ``tools/build_enemy_catalog.py``,
* discovers the groups that already hold spawn records (GROUP_00/GROUP_01),
* creates a new enemy marker at the 3D cursor with its merged model preview,
* writes the phase EnemySet from the pristine base plus the blend markers.

Export is idempotent: every build starts from the pristine base, updates the
existing records in place, drops records whose marker was deleted, and appends
new records once.  Previews are never exported.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

from . import phase
from .dat import parse_inner_dat
from .markers import MARKER_STYLES

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
ADDON = ROOT / "reversing/addon"
CATALOG = ADDON / "catalog"
ENEMIES_JSON = CATALOG / "enemies.json"
WORK = ROOT / "reversing/level-structure/work"
BASE_PHASE = WORK / "phase_current/pe01.dat"
FALLBACK_BASE = WORK / "editor/phase/pe01_EnemySet.bxm"
COLLECTION = "MGR_Phase"
IMPORTED_KEY = "mgr_enemies_imported"

_CACHE = {"mtime": None, "entries": [], "by_model": {}, "by_id": {}}
_GROUPS = {"key": None, "data": []}


# ---------------------------------------------------------------------------
# Enemy type table
# ---------------------------------------------------------------------------

def _norm(text):
    return " ".join(str(text or "").lower().replace("_", " ").replace("/", " ")
                    .split())


def catalog_exists():
    return ENEMIES_JSON.exists()


def _load_entries():
    mtime = ENEMIES_JSON.stat().st_mtime_ns if ENEMIES_JSON.exists() else None
    if _CACHE["mtime"] == mtime and _CACHE["entries"]:
        return _CACHE["entries"]
    entries = []
    by_model = {}
    by_id = {}
    if mtime is not None:
        try:
            doc = json.loads(ENEMIES_JSON.read_text(encoding="utf-8"))
            for entry in doc.get("entries", []):
                model = str(entry.get("model", "")).strip().lower()
                if not model:
                    continue
                entries.append(entry)
                by_model[model] = entry
                try:
                    by_id[int(entry["id"])] = entry
                except (KeyError, TypeError, ValueError):
                    pass
        except Exception as exc:
            print(f"MGR enemy catalog error: {exc}")
    _CACHE.update(mtime=mtime, entries=entries, by_model=by_model,
                  by_id=by_id)
    return entries


def entries():
    return list(_load_entries())


def entry_by_model(model):
    _load_entries()
    return _CACHE["by_model"].get(str(model or "").strip().lower())


def entry_by_id(enemy_id):
    _load_entries()
    try:
        return _CACHE["by_id"].get(int(str(enemy_id), 0))
    except (TypeError, ValueError):
        return None


def live_name(model, fallback=""):
    """Catalog name, so renames in the prop catalog stay canonical."""
    try:
        from . import catalog
        entry = catalog.entry_by_id(model)
        if entry and entry.get("name"):
            return str(entry["name"])
    except Exception:
        pass
    return fallback or model


def _search_text(entry, label):
    return _norm(" ".join([
        str(entry.get("id", "")), str(entry.get("hex", "")),
        str(entry.get("model", "")), str(label),
        str(entry.get("category", "")),
    ]))


def populate_scene(scene):
    """Fill scene.mgr_enemy_items from the enemy table (49 rows)."""
    scene.mgr_enemy_items.clear()
    for entry in entries():
        item = scene.mgr_enemy_items.add()
        model = str(entry.get("model", ""))
        label = live_name(model, entry.get("name") or model)
        item.ident = model
        item.label = label
        item.category = str(entry.get("category", ""))
        item.status = f'{entry.get("hex", "")} · {entry.get("usage", 0)}×'
        item.search = _search_text(entry, label)
        item.addable = True
        item.thumb = str(entry.get("thumb", ""))
    scene.mgr_enemy_loaded = bool(len(scene.mgr_enemy_items))
    return len(scene.mgr_enemy_items)


def clear_cache():
    global _GROUPS
    _CACHE.update(mtime=None, entries=[], by_model={}, by_id={})
    _GROUPS = {"key": None, "data": []}


# ---------------------------------------------------------------------------
# Phase base + group choices
# ---------------------------------------------------------------------------

def _blob_from_path(path):
    path = Path(path)
    raw = path.read_bytes()
    if raw[:3] == b"DAT":
        entries_ = parse_inner_dat(raw)
        entry = next((e for e in entries_
                      if e["name"] == "pe01_EnemySet.bxm"), None)
        if entry is None:
            raise ValueError(f"{path} has no pe01_EnemySet.bxm")
        return raw[entry["offset"]:entry["offset"] + entry["size"]]
    if raw[:4] in (b"BXM\x00", b"XML\x00"):
        return raw
    raise ValueError(f"{path} is not a phase DAT or EnemySet BXM")


def base_blob(path=None):
    """Pristine EnemySet used as the export/add template base."""
    if path is not None:
        return _blob_from_path(path)
    if BASE_PHASE.exists():
        return _blob_from_path(BASE_PHASE)
    if FALLBACK_BASE.exists():
        return _blob_from_path(FALLBACK_BASE)
    raise FileNotFoundError(
        "no phase base found (work/phase_current/pe01.dat)")


def _base_key(path=None):
    path = Path(path) if path is not None else (
        BASE_PHASE if BASE_PHASE.exists() else FALLBACK_BASE)
    try:
        return (str(path), path.stat().st_mtime_ns)
    except OSError:
        return (str(path), None)


def groups(path=None):
    key = _base_key(path)
    if _GROUPS["key"] == key:
        return _GROUPS["data"]
    try:
        data = phase.read_enemy_groups(base_blob(path))
    except Exception as exc:
        print(f"MGR enemy groups error: {exc}")
        data = []
    _GROUPS.update(key=key, data=data)
    return data


def group_info(group_key):
    for group in groups():
        if group["key"] == str(group_key):
            return group
    return None


def group_choices():
    """Blender EnumProperty items for the groups that own spawn records."""
    items = []
    for group in groups():
        wave = bool(group.get("flag", 0) & 8)
        label = f'{group["group"]} ({"reinforcement" if wave else "initial"})'
        counts = ", ".join(str(n) for n in group.get("set_nos", []))
        desc = (f'CORPS_{group["corps"]:02d}; {group["count"]} record(s); '
                f'SetNo {counts or "-"}')
        items.append((group["key"], label, desc))
    if not items:
        items.append(("0:0", "GROUP_00", "No phase base found"))
    return items


def default_group_key():
    choices = group_choices()
    return choices[0][0] if choices else "0:0"


# ---------------------------------------------------------------------------
# Markers
# ---------------------------------------------------------------------------

def _ensure_collection():
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(coll)
    return coll


def _marker_mesh(style):
    name = f"MGR_{style}"
    mesh = bpy.data.meshes.get(name)
    if mesh is not None:
        return mesh
    from . import _marker_material
    verts = [(-.5, -.5, -.5), (.5, -.5, -.5), (.5, .5, -.5), (-.5, .5, -.5),
             (-.5, -.5, .5), (.5, -.5, .5), (.5, .5, .5), (-.5, .5, .5),
             (-.08, .5, -.08), (.08, .5, -.08), (.08, 1.1, -.08),
             (-.08, 1.1, -.08), (-.08, .5, .08), (.08, .5, .08),
             (.08, 1.1, .08), (-.08, 1.1, .08), (-.3, 1.1, -.3),
             (.3, 1.1, -.3), (.3, 1.1, .3), (-.3, 1.1, .3), (0, 1.6, 0)]
    faces = [(0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1),
             (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0),
             (8, 9, 10, 11), (9, 13, 14, 10),
             (13, 12, 15, 14), (12, 8, 11, 15),
             (16, 17, 20), (17, 18, 20), (18, 19, 20), (19, 16, 20),
             (16, 19, 18, 17)]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    mesh.materials.append(_marker_material(style))
    return mesh


def _next_seq(coll):
    peak = 0
    for ob in coll.objects:
        if ob.get("mgr_kind") == "enemy":
            try:
                peak = max(peak, int(ob.get("mgr_enemy_seq", 0)))
            except (TypeError, ValueError):
                pass
    return peak + 1


def add_enemy(enemy_id, model="", set_type=0, group_key="0:0", yaw=0.0,
              drop_floor=False, hp=-1, location=None, name=None):
    """Create a new enemy marker at the cursor and build its model preview."""
    from . import enemy_preview

    info = group_info(group_key)
    if info is None:
        choices = groups()
        info = choices[0] if choices else {
            "corps": 0, "group": "GROUP_00", "group_index": 0, "flag": 0}
    style = "enemy_wave" if (info.get("flag", 0) & 8) else "enemy"
    coll = _ensure_collection()
    scene = bpy.context.scene
    loc = Vector(location) if location is not None else scene.cursor.location.copy()
    model = str(model or phase.enemy_model_for(enemy_id) or "").strip().lower()
    label = live_name(model, phase.enemy_label(enemy_id, set_type))
    seq = _next_seq(coll)
    base_name = name or f"Enemy_new_{seq:02d}_{model or enemy_id}"

    ob = bpy.data.objects.new(base_name, _marker_mesh(style))
    coll.objects.link(ob)
    ob.scale = (MARKER_STYLES[style]["size"],) * 3
    ob.location = loc
    ob.rotation_euler = (0.0, 0.0, float(yaw) + math.pi)
    ob.display_type = "SOLID"
    ob.show_name = True
    ob.show_wire = True

    ob["mgr_kind"] = "enemy"
    ob["mgr_marker_style"] = style
    ob["mgr_index"] = -1
    ob["mgr_id"] = str(int(enemy_id))
    ob["mgr_yaw"] = float(yaw)
    ob["mgr_enemy_src"] = -1
    ob["mgr_enemy_new"] = 1
    ob["mgr_enemy_id"] = str(int(enemy_id))
    ob["mgr_enemy_type"] = str(int(set_type))
    ob["mgr_enemy_group"] = str(info.get("group", "GROUP_00"))
    ob["mgr_enemy_group_index"] = int(info.get("group_index", 0))
    ob["mgr_enemy_corps"] = int(info.get("corps", 0))
    ob["mgr_enemy_model"] = model
    ob["mgr_preview_model"] = model
    ob["mgr_enemy_label"] = label
    ob["mgr_enemy_hp"] = int(hp)
    ob["mgr_enemy_seq"] = int(seq)
    ob["mgr_enemy_orig_x"] = float(loc.x)
    ob["mgr_enemy_orig_y"] = float(loc.z)
    ob["mgr_enemy_orig_z"] = float(-loc.y)
    ob["mgr_enemy_orig_rot"] = float(yaw)
    ob["mgr_enemy_orig_id"] = str(int(enemy_id))
    ob["mgr_enemy_orig_type"] = str(int(set_type))
    ob["mgr_enemy_orig_hp"] = int(hp)

    from . import _apply_marker_style
    _apply_marker_style(ob, style)

    if model:
        try:
            enemy_preview.build_preview(ob, model)
        except Exception as exc:
            print(f"MGR enemy preview failed for {model}: {exc}")
    bpy.context.view_layer.update()

    if drop_floor:
        points = []
        for child in ob.children_recursive:
            if not child.get("mgr_enemy_preview"):
                continue
            for corner in child.bound_box:
                points.append(child.matrix_world @ Vector(corner))
        if points:
            ob.location.z -= min(p.z for p in points)
            bpy.context.view_layer.update()

    for other in bpy.context.selected_objects:
        other.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active = ob
    return ob


def marker_for(ob):
    """Resolve an object (marker or preview child) to its enemy marker."""
    while ob is not None:
        if ob.get("mgr_kind") == "enemy":
            return ob
        ob = ob.parent
    return None


def selected_markers(objects):
    markers = {}
    for ob in objects:
        marker = marker_for(ob)
        if marker is not None:
            markers[marker.name] = marker
    return list(markers.values())


def delete_markers(objects):
    """Delete enemy markers and their previews; returns removed names."""
    names = []
    for marker in selected_markers(objects):
        name = marker.name
        for child in list(marker.children):
            bpy.data.objects.remove(child, do_unlink=True)
        bpy.data.objects.remove(marker, do_unlink=True)
        names.append(name)
    return names


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def marker_record(marker):
    """Current spawn record carried by one enemy marker."""
    is_new = bool(marker.get("mgr_enemy_new"))
    if is_new:
        src = -1
    else:
        try:
            src = int(marker.get("mgr_enemy_src",
                                 marker.get("mgr_index", -1)))
        except (TypeError, ValueError):
            src = -1
    loc = marker.location
    pos = (loc.x, loc.z, -loc.y)
    yaw = marker.rotation_euler.z - math.pi
    return {
        "src": src,
        "id": marker.get("mgr_enemy_id") or marker.get("mgr_id"),
        "type": marker.get("mgr_enemy_type"),
        "hp": marker.get("mgr_enemy_hp"),
        "pos": pos,
        "rot": yaw,
        "group": marker.get("mgr_enemy_group", ""),
        "group_index": int(marker.get("mgr_enemy_group_index", -1)),
        "corps": int(marker.get("mgr_enemy_corps", 0)),
        "seq": int(marker.get("mgr_enemy_seq", 0)),
        "name": marker.name,
    }


def export_enemy_set(base_path=None):
    """Return the EnemySet bytes for the current blend markers."""
    blob = base_blob(base_path)
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        return blob
    markers = [ob for ob in coll.objects
               if ob.get("mgr_kind") == "enemy"]
    records = [marker_record(ob) for ob in markers]
    scene = bpy.context.scene
    imported = bool(scene.get(IMPORTED_KEY, False))
    if not imported:
        imported = any(record["src"] >= 0 for record in records)
    if not markers and not scene.get(IMPORTED_KEY, False):
        # Nothing was imported and nothing was added: keep the base intact.
        return blob
    return phase.write_enemy_records(blob, records, drop_missing=imported)


# ---------------------------------------------------------------------------
# Backfill (existing scenes saved before the enemy fields existed)
# ---------------------------------------------------------------------------

def backfill_markers(source_path=None):
    """Fill missing enemy metadata from the installed/source EnemySet.

    Positions, yaw and the preview are left untouched.  Returns how many
    imported markers were matched to a source record.
    """
    blob = None
    for candidate in (source_path, None):
        try:
            blob = base_blob(candidate)
            break
        except Exception:
            continue
    if blob is None:
        return 0
    rows = phase.read_enemies(blob)
    by_src = {row["src"]: row for row in rows}
    coll = bpy.data.collections.get(COLLECTION)
    filled = 0
    imported = False
    if coll is None:
        return 0
    for ob in coll.objects:
        if ob.get("mgr_kind") != "enemy":
            continue
        is_new = bool(ob.get("mgr_enemy_new"))
        try:
            src = int(ob.get("mgr_enemy_src", ob.get("mgr_index", -1)))
        except (TypeError, ValueError):
            src = -1
        if is_new:
            src = -1
        if src >= 0:
            imported = True
            ob["mgr_enemy_src"] = src
            row = by_src.get(src)
            if row is None:
                continue
            filled += 1
            if not ob.get("mgr_enemy_id"):
                ob["mgr_enemy_id"] = str(row["id"])
            if not str(ob.get("mgr_enemy_type", "")).strip():
                ob["mgr_enemy_type"] = str(row["type"])
            if not ob.get("mgr_enemy_group"):
                ob["mgr_enemy_group"] = row["group"]
            if int(ob.get("mgr_enemy_group_index", -1)) < 0:
                ob["mgr_enemy_group_index"] = int(row["group_index"])
            if int(ob.get("mgr_enemy_corps", -1)) < 0:
                ob["mgr_enemy_corps"] = int(row["corps"])
            if not str(ob.get("mgr_enemy_hp", "")).strip():
                ob["mgr_enemy_hp"] = int(str(row["hp"]) or -1)
            if not ob.get("mgr_enemy_model") and row["model"]:
                ob["mgr_enemy_model"] = row["model"]
            if not ob.get("mgr_preview_model") and row["model"]:
                ob["mgr_preview_model"] = row["model"]
            if not ob.get("mgr_enemy_label"):
                ob["mgr_enemy_label"] = row["label"]
            ob["mgr_enemy_orig_x"] = float(row["pos"][0])
            ob["mgr_enemy_orig_y"] = float(row["pos"][1])
            ob["mgr_enemy_orig_z"] = float(row["pos"][2])
            ob["mgr_enemy_orig_rot"] = float(row["rot"])
            ob["mgr_enemy_orig_id"] = str(row["id"])
            ob["mgr_enemy_orig_type"] = str(row["type"])
            ob["mgr_enemy_orig_hp"] = int(str(row["hp"]) or -1)
        else:
            ob["mgr_enemy_src"] = -1
            if not ob.get("mgr_enemy_id") and ob.get("mgr_id"):
                ob["mgr_enemy_id"] = str(ob.get("mgr_id"))
    if imported or bpy.context.scene.get(IMPORTED_KEY, False):
        bpy.context.scene[IMPORTED_KEY] = 1
    return filled
