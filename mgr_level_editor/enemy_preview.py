"""Visual-only enemy/spawn model previews on phase markers.

Preview meshes are never exported: phase export only reads marker positions
(and yaw), exactly as before.  Each marker gets one merged mesh containing
every non-variant part of the model (damage decals / duplicates excluded), so
the silhouette is complete.  The preview is parented to the marker, and is
unselectable and non-rendering by default (the panel toggle turns rendering
on).
"""
from __future__ import annotations

import math

import bpy
from mathutils import Matrix

from . import phase as phase_mod

GAME_DIR = "D:/Games/MGR_ModCopy"
_BUILT = {}
_MERGED = {}


def _built(model):
    cached = _BUILT.get(model)
    if cached:
        try:
            if all(bpy.data.meshes.get(me.name) is me for me, *_ in cached):
                return cached
        except (ReferenceError, RuntimeError, AttributeError):
            pass
        _BUILT.pop(model, None)
    from . import catalog as catalog_mod
    from . import props as prop_import
    wmb = prop_import._load_wmb(GAME_DIR, model, catalog_mod.PROPS_DIR)
    if wmb is None:
        return []
    chunks = prop_import._load_dds_chunks(GAME_DIR, model, catalog_mod.PROPS_DIR)
    built = prop_import._build_meshes(wmb, model, chunks)
    _BUILT[model] = built
    return built


def merged_mesh(model):
    """One mesh with every visible part of the model (materials + UVs kept)."""
    cached = _MERGED.get(model)
    if cached is not None and bpy.data.meshes.get(cached.name) is cached:
        return cached
    built = _built(model)
    if not built:
        return None
    verts = []
    faces = []
    face_mats = []
    materials = []
    uvs = []
    for me, _bidx, _name, vmeta in built:
        if vmeta:
            continue  # destroyed / duplicate / alternate body
        base = len(verts)
        verts.extend(tuple(v.co) for v in me.vertices)
        mat = me.materials[0] if me.materials else None
        if mat not in materials:
            materials.append(mat)
        mat_index = materials.index(mat)
        src_uv = me.uv_layers.active
        for poly in me.polygons:
            faces.append(tuple(base + i for i in poly.vertices))
            face_mats.append(mat_index)
            if src_uv is not None:
                for li in poly.loop_indices:
                    uvs.append(tuple(src_uv.data[li].uv))
            else:
                uvs.extend([(0.0, 0.0)] * len(poly.vertices))
    if not faces:
        return None
    mesh = bpy.data.meshes.new(f"MGR_Enemy_{model}")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    for mat in materials:
        mesh.materials.append(mat)
    mesh.polygons.foreach_set("material_index", face_mats)
    if uvs and len(uvs) == sum(len(f) for f in faces):
        layer = mesh.uv_layers.new(name="UVMap")
        for i, uv in enumerate(uvs):
            layer.data[i].uv = uv
    mesh.update()
    _MERGED[model] = mesh
    return mesh


def clear_preview(marker):
    """Remove every preview child of a marker; returns how many were removed."""
    removed = 0
    for child in list(marker.children_recursive):
        if child.get("mgr_enemy_preview"):
            bpy.data.objects.remove(child, do_unlink=True)
            removed += 1
    return removed


def marker_model(marker):
    """The model id currently assigned for preview ('' = none)."""
    return (marker.get("mgr_enemy_model")
            or marker.get("mgr_preview_model") or "")


def set_preview_visible(marker, visible):
    marker["mgr_enemy_preview_on"] = 1 if visible else 0
    for child in marker.children_recursive:
        if child.get("mgr_enemy_preview"):
            child.hide_render = not visible
    return visible


def build_preview(marker, model=None):
    """(Re)build the visual model under a phase marker.

    Returns 1 when a preview was created, 0 when the model is empty or has
    no loadable mesh (the marker is left with no preview children).
    """
    model = (model if model is not None else marker_model(marker)) or ""
    model = str(model).strip().lower()
    clear_preview(marker)
    if not model:
        return 0
    try:
        mesh = merged_mesh(model)
    except Exception as exc:
        print(f"MGR enemy preview {model} could not be loaded: {exc}")
        return 0
    if mesh is None:
        return 0
    coll = None
    for c in marker.users_collection:
        coll = c
        break
    own = bpy.data.collections.get("MGR_Phase") or coll
    visible = bool(marker.get("mgr_enemy_preview_on", 0))
    ob = bpy.data.objects.new(f"{marker.name}_preview", mesh)
    (own or bpy.context.scene.collection).objects.link(ob)
    ob.parent = marker
    ob.matrix_parent_inverse = Matrix.Identity(4)
    ob.location = (0.0, 0.0, 0.0)
    ob.rotation_mode = "XYZ"
    # World orientation equals the classic prop base Rz(yaw) @ Rx(90): the
    # marker already carries Rz(yaw + pi), so the child adds Rz(pi) @ Rx(90).
    ob.rotation_euler = (math.radians(90), 0.0, math.pi)
    ob.hide_select = True
    ob.hide_render = not visible
    ob["mgr_enemy_preview"] = 1
    ob["mgr_enemy_preview_model"] = model
    ob["mgr_kind"] = "enemy_preview"
    marker["mgr_enemy_model"] = model
    marker["mgr_preview_model"] = model
    return 1


def refresh_all(collection_name="MGR_Phase"):
    """Attach previews to every enemy marker (and spawn markers with a
    model set). Returns (markers, meshes) counts."""
    coll = bpy.data.collections.get(collection_name)
    if coll is None:
        return 0, 0
    markers = 0
    meshes = 0
    # Resolve markers by name: build_preview deletes old preview children
    # that are also in this collection, invalidating snapshot references.
    names = [ob.name for ob in coll.objects
             if ob.get("mgr_kind") in ("enemy", "spawn")]
    for name in names:
        ob = bpy.data.objects.get(name)
        if ob is None:
            continue
        kind = ob.get("mgr_kind")
        if kind == "enemy":
            model = marker_model(ob) or phase_mod.enemy_model_for(
                ob.get("mgr_enemy_id", ob.get("mgr_id", "")),
                ob.get("mgr_enemy_type", ""))
            if model:
                ob["mgr_enemy_model"] = model
                meshes += build_preview(ob, model)
                markers += 1
        elif kind == "spawn" and marker_model(ob):
            meshes += build_preview(ob, marker_model(ob))
            markers += 1
    return markers, meshes


def clear_cache():
    """Forget cached preview meshes; call after opening another .blend."""
    global _BUILT, _MERGED
    _BUILT = {}
    _MERGED = {}
