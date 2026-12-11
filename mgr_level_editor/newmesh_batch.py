"""Export every custom mesh in the `MGR_CustomGeometry` collection for the build.

Collection membership is the whole tag: any MESH object in it is exported,
using the object name as the SCR model name. There is no per-object name
property or prefix check. `mgr_newmesh_template` optionally overrides the
template WMB used for material fallback.

`build_scene.py` merges every JSON in `newmesh/` into the SCR and adds its
collision box, so this runs before the staging step.
"""
import json

import bpy

COLLECTION = "MGR_CustomGeometry"
TEMPLATE_PROP = "mgr_newmesh_template"


def tagged():
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        return []
    return [ob for ob in coll.all_objects if ob.type == "MESH"]


def export_tagged(out_dir, default_template, project_path=None):
    """Write/refresh every level-geometry mesh; None when the collection is absent."""
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        return None
    from .newmesh import export_object

    meshes = {ob.name: ob for ob in tagged()}
    exported = []
    for name, ob in sorted(meshes.items()):
        template = ob.get(TEMPLATE_PROP) or default_template
        info = export_object(ob, name, template, out_dir,
                             project_path=str(project_path)
                             if project_path else None)
        exported.append({"name": name, "triangles": info["triangles"],
                         "wmb": info["wmb"]})

    removed = _prune(out_dir, set(meshes))
    _mark_absent(project_path, set(meshes))
    return {"count": len(exported), "names": sorted(meshes),
            "removed": removed, "models": exported}


def _prune(out_dir, keep):
    """Delete specs for models that are no longer in the collection."""
    out = out_dir
    removed = []
    if not out.exists():
        return removed
    for spec in out.glob("*.json"):
        if spec.stem in keep:
            continue
        try:
            data = json.loads(spec.read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not isinstance(data, dict) or "name" not in data or "wmb" not in data:
            continue
        removed.append(spec.stem)
        spec.unlink()
        wmb = out / f"{spec.stem}.wmb"
        if wmb.exists():
            wmb.unlink()
    return sorted(removed)


def _mark_absent(project_path, keep):
    if not project_path:
        return
    from pathlib import Path

    from . import project
    path = Path(project_path)
    if not path.exists():
        return
    manifest = project.load(path)
    changed = False
    for rec in manifest["objects"].values():
        if rec.get("kind") != "model" or not rec.get("present", False):
            continue
        if rec.get("name") not in keep:
            rec["present"] = False
            changed = True
    if changed:
        project.save(path, manifest)
