"""Searchable prop catalog + LY2 instance registration.

The catalog is built offline by
``reversing/addon/tools/build_prop_catalog.py``.  This module
keeps only the Blender-facing parts: loading/filtering entries, loading cached
thumbnails, and adding one catalog prop to the MGR_Props collection as a new
LY2 instance.
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path

import bpy
from mathutils import Matrix, Vector

from . import project
from . import props as prop_import
from .ly2 import parse_ly2

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
ADDON = ROOT / "reversing/addon"
WORK = ROOT / "reversing/level-structure/work"
CATALOG_DIR = ADDON / "catalog"
CATALOG = CATALOG_DIR / "catalog.json"
NAMES_USER = CATALOG_DIR / "names_user.json"
THUMBS = CATALOG_DIR / "thumbs"
PROPS_DIR = CATALOG_DIR / "props"
GAME_DIR = Path("D:/Games/MGR_ModCopy")
LY2_TEMPLATE = WORK / "rooms/clean_r301/r301.ly2"

_cache = {"mtime": None, "data": None, "by_id": {}, "search_groups": None}


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _search_text(entry):
    text = _norm(" ".join([
        str(entry.get("id", "")),
        str(entry.get("name", "")),
        str(entry.get("category", "")),
        " ".join(entry.get("tags", []) or []),
        str(entry.get("source", "")),
    ]))
    cat = entry.get("category", "")
    if cat in ("ba", "bh", "bm"):
        text += " stage"
    elif cat in ("em", "pl"):
        text += " char character"
    elif cat == "wp":
        text += " weapon"
    else:
        text += " other"
    return text.strip()


def refresh_search(entry):
    entry["search"] = _search_text(entry)
    _cache["search_groups"] = None  # rebuilt lazily by query_entries()
    return entry


def _rebuild_indexes(data):
    """Plain-Python lookup/search indexes over the loaded catalog data."""
    by_id = {}
    rows = []
    for entry in data.get("entries", []):
        ident = str(entry.get("id", "")).lower()
        if ident:
            by_id[ident] = entry
        if entry.get("addable"):
            text = entry.get("search") or (
                f"{entry.get('id', '')} {entry.get('name', '')}").lower()
            rows.append((entry, str(entry.get("category", "")), text))
    groups = {
        "ALL": rows,
        "stage": [r for r in rows if r[1] in ("ba", "bh", "bm")],
        "char": [r for r in rows if r[1] in ("em", "pl")],
        "weapon": [r for r in rows if r[1] == "wp"],
        "other": [r for r in rows if r[1] in ("it", "et")],
    }
    for cat in {r[1] for r in rows}:
        groups.setdefault(cat, [r for r in rows if r[1] == cat])
    _cache["by_id"] = by_id
    _cache["search_groups"] = groups


def _index_groups():
    if _cache.get("search_groups") is not None:
        return _cache["search_groups"]
    data = load_catalog()
    if data is None:
        return {"ALL": []}
    if _cache.get("search_groups") is None or _cache.get("data") is not data:
        _rebuild_indexes(data)
    return _cache["search_groups"]


def _matches(entry, terms, category):
    """Single-entry predicate matching query_entries() semantics."""
    if not entry.get("addable"):
        return False
    cat = entry.get("category", "")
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
    text = entry.get("search") or (
        f"{entry.get('id', '')} {entry.get('name', '')}").lower()
    return all(term in text for term in terms)


def load_catalog(path=CATALOG, force=False):
    path = Path(path)
    if not path.exists():
        _cache.update(mtime=None, data=None, by_id={}, search_groups=None)
        return None
    mtime = path.stat().st_mtime_ns
    if not force and _cache["mtime"] == mtime:
        return _cache["data"]
    data = json.loads(path.read_text(encoding="utf-8"))
    # User renames are stored separately so they survive catalog rebuilds.
    overrides = {}
    if NAMES_USER.exists():
        try:
            overrides = json.loads(NAMES_USER.read_text(encoding="utf-8"))
        except Exception:
            overrides = {}
    for entry in data.get("entries", []):
        ident = str(entry.get("id", "")).lower()
        name = overrides.get(ident)
        if name:
            entry["name"] = str(name)
            entry["search"] = _search_text(entry)
    _cache.update(mtime=mtime, data=data)
    _rebuild_indexes(data)
    return data


def entries():
    data = load_catalog()
    return data.get("entries", []) if data else []


def thumb_path(entry):
    rel = entry.get("thumb") or ""
    return ROOT / rel if rel else None


def template_counts():
    if not LY2_TEMPLATE.exists():
        return {}
    try:
        parsed = parse_ly2(LY2_TEMPLATE.read_bytes())
    except Exception:
        return {}
    return {g["name"].lower(): len(g["instances"]) for g in parsed["groups"]}


def query_entries(text="", category="ALL"):
    """Placeable entries matching the search text/category (indexed)."""
    terms = [t for t in text.lower().replace("_", " ").split() if t]
    # Longest terms first: they fail fastest, so most rows short-circuit.
    ordered = sorted(set(terms), key=len, reverse=True)
    rows = _index_groups().get(category, ())
    return [entry for entry, _cat, search in rows
            if all(term in search for term in ordered)]


def entry_by_id(ident):
    # Hot path in panel draws: use the indexed cache without statting the
    # catalog file on every redraw (reload/populate still force a refresh).
    if _cache.get("data") is None:
        load_catalog()
    return _cache.get("by_id", {}).get(str(ident).lower())


def _catalog_item_values(entry):
    return {
        "ident": entry.get("id", ""),
        "label": entry.get("name", ""),
        "category": entry.get("category", ""),
        "status": entry.get("status", ""),
        "search": _search_text(entry),
        "addable": bool(entry.get("addable")),
        "thumb": entry.get("thumb", ""),
    }


def populate_scene(scene):
    scene.mgr_catalog_items.clear()
    for entry in entries():
        item = scene.mgr_catalog_items.add()
        for key, value in _catalog_item_values(entry).items():
            setattr(item, key, value)
    return len(scene.mgr_catalog_items)


def _next_instance(group, scene):
    used = template_counts().get(group.lower(), 0)
    coll = bpy.data.collections.get("MGR_Props")
    if coll is not None:
        for ob in coll.all_objects:
            if ((ob.get("mgr_prop_root") or ob.type == "EMPTY")
                    and "mgr_prop" in ob
                    and str(ob["mgr_prop"]).lower() == group.lower()
                    and "mgr_instance" in ob):
                used = max(used, int(ob["mgr_instance"]) + 1)
    return used


def _world_bounds(objects):
    pts = []
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in objects:
        if ob.type != "MESH":
            continue
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            mw = ob.matrix_world
            pts.extend(mw @ v.co for v in me.vertices)
        finally:
            ev.to_mesh_clear()
    if not pts:
        return None
    return (Vector((min(p.x for p in pts), min(p.y for p in pts),
                    min(p.z for p in pts))),
            Vector((max(p.x for p in pts), max(p.y for p in pts),
                    max(p.z for p in pts))))


def add_prop(entry, location=None, yaw=0.0, drop_floor=True, scale=1.0,
             project_path=None):
    """Build one catalog model as a new MGR_Props LY2 instance.

    Returns {"id", "group", "instance", "objects"} or raises ValueError.
    """
    if not entry:
        raise ValueError("no catalog entry selected")
    if not entry.get("addable"):
        raise ValueError(f"{entry.get('id')} is not a renderable static model")
    model_name = entry.get("id") or entry.get("group")
    wmb = prop_import._load_wmb(GAME_DIR, model_name, PROPS_DIR)
    if wmb is None:
        # Fall back to the canonical 6-character LY2 group name.
        model_name = entry.get("group") or entry.get("id", "")
        wmb = prop_import._load_wmb(GAME_DIR, model_name, PROPS_DIR)
    if wmb is None:
        raise ValueError(f"{entry.get('id')}: extracted WMB not found; "
                         "rebuild the catalog with --extract")
    chunks = prop_import._load_dds_chunks(GAME_DIR, model_name, PROPS_DIR)
    built = prop_import._build_meshes(wmb, model_name, chunks)
    if not built:
        raise ValueError(f"{entry.get('id')}: model has no renderable meshes")

    coll = bpy.data.collections.get("MGR_Props")
    if coll is None:
        coll = bpy.data.collections.new("MGR_Props")
        bpy.context.scene.collection.children.link(coll)
    scene = bpy.context.scene
    group = entry.get("group") or model_name[:6].upper()
    instance = _next_instance(group, scene)
    loc = Vector(location) if location is not None else scene.cursor.location.copy()

    emp = bpy.data.objects.new(f"{group}_{instance}", None)
    coll.objects.link(emp)
    emp.empty_display_type = "PLAIN_AXES"
    emp.empty_display_size = 0.6
    emp.show_name = True
    emp.location = loc
    emp.rotation_mode = "XYZ"
    emp.rotation_euler = (math.radians(90), 0.0, math.radians(yaw))
    emp.scale = (scale, scale, scale)
    emp["mgr_prop"] = group
    emp["mgr_instance"] = instance
    emp["mgr_catalog_id"] = entry.get("id", "")
    emp["mgr_catalog_name"] = entry.get("name", "")
    emp["mgr_catalog_source"] = entry.get("source", "")

    manifest = project.load(project_path) if project_path else None
    ident = project.mint(manifest, "prop") if manifest is not None else None
    if ident:
        emp["mgr_id"] = ident

    objects = [emp]
    for mi, (me, bidx, mesh_name, vmeta) in enumerate(built):
        ob = bpy.data.objects.new(f"{group}_{instance}_{mi}", me)
        coll.objects.link(ob)
        ob.parent = emp
        ob.matrix_parent_inverse = Matrix.Identity(4)
        ob.location = (0, 0, 0)
        ob.rotation_euler = (0, 0, 0)
        ob["mgr_prop"] = group
        ob["mgr_instance"] = instance
        ob["mgr_batch"] = bidx
        ob["mgr_meshname"] = mesh_name
        if ident:
            ob["mgr_id"] = ident
        if vmeta:
            ob["mgr_variant"] = True
            ob["mgr_variant_kind"] = vmeta["kind"]
            ob["mgr_variant_group"] = str(vmeta["group"])
            prop_import.hide_variant_viewport(ob, True)
        ob.hide_select = True
        objects.append(ob)

    bpy.context.view_layer.update()
    if drop_floor:
        bounds = _world_bounds([ob for ob in objects if ob.type == "MESH"])
        if bounds is not None:
            emp.location.z -= bounds[0].z
            bpy.context.view_layer.update()

    if manifest is not None:
        project.bind(manifest, ident,
                     {"kind": "prop", "group": group, "instance": instance,
                      "catalog_id": entry.get("id", ""), "present": True})
        project.save(project_path, manifest)

    # Replace the axis empty with an invisible box root spanning the model.
    from . import prop_roots
    root = prop_roots.upgrade(emp)
    objects[0] = root
    for ob in bpy.context.selected_objects:
        ob.select_set(False)
    root.select_set(True)
    bpy.context.view_layer.objects.active = root
    return {"id": ident, "group": group, "instance": instance,
            "objects": objects}


def save_name(ident, name):
    name = str(name).strip()
    if not name:
        raise ValueError("name cannot be empty")
    data = {}
    if NAMES_USER.exists():
        try:
            data = json.loads(NAMES_USER.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[str(ident).lower()] = name
    NAMES_USER.parent.mkdir(parents=True, exist_ok=True)
    NAMES_USER.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n",
                          encoding="utf-8")
    return name
