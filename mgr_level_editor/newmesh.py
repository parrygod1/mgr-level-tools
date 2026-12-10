"""Export an arbitrary Blender mesh to a new WMB + SCR model spec.

Materials are authored per Blender material slot: set `mgr_tex_hash` (room WTB
hash, int) on a material and it becomes a real cnm material in the WMB
(`mgr_shader`, `mgr_tint`, `mgr_emissive`, `mgr_flags` optional; tint defaults
to the material diffuse color). Slots without a hash fall back to the template
WMB's material at the same index.
"""
import json
from pathlib import Path

import bpy

from . import wmb_build


def _hash_int(value):
    if isinstance(value, str):
        return int(value.strip(), 0)
    return int(value)


def _material_from_blender(mat):
    if mat is None:
        return None
    raw = mat.get("mgr_tex_hash") if hasattr(mat, "get") else None
    if raw is None:
        return None
    tint = mat.get("mgr_tint")
    if not tint:
        tint = getattr(mat, "diffuse_color", (1.0, 1.0, 1.0, 1.0))
    tint = [float(c) for c in tint]
    tint = (tint + [1.0, 1.0, 1.0, 1.0])[:4]
    return wmb_build.authored_material(
        _hash_int(raw), tint=tuple(tint),
        shader=str(mat.get("mgr_shader") or "cnm00_SxvXX"),
        emissive=float(mat.get("mgr_emissive") or 0.0),
        flags=int(mat.get("mgr_flags") or 0))


def export_object(ob, name, template_wmb, out_dir, project_path=None):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    try:
        me.calc_loop_triangles()
        mat = ob.matrix_world.copy()
        loc = mat.translation.copy()
        rot = mat.to_3x3()
        uv_layer = me.uv_layers.active
        tmpl_mats = (wmb_build.template_materials(template_wmb)
                     if template_wmb else [])
        vertices = []
        faces = []
        face_mats = []
        for tri in me.loop_triangles:
            base = len(vertices)
            for li in tri.loops:
                vi = me.loops[li].vertex_index
                co = mat @ me.vertices[vi].co
                local = co - loc
                uv = uv_layer.data[li].uv if uv_layer else (0.0, 0.0)
                n = (rot @ me.vertices[vi].normal).normalized()
                vertices.append((local.x, local.z, -local.y,
                                 uv[0], 1.0 - uv[1], n.x, n.z, -n.y))
            faces.append((base, base + 1, base + 2))
            face_mats.append(me.polygons[tri.polygon_index].material_index)

        slots = [len(me.materials)]
        if face_mats:
            slots.append(max(face_mats) + 1)
        num_slots = max(slots + [1])
        materials = []
        for i in range(num_slots):
            bm = me.materials[i] if i < len(me.materials) else None
            authored = _material_from_blender(bm)
            if authored is not None:
                materials.append(authored)
            elif tmpl_mats:
                materials.append(tmpl_mats[min(i, len(tmpl_mats) - 1)])
            else:
                raise ValueError(
                    f"material slot {i} has no mgr_tex_hash and no template "
                    "WMB was given; stamp a texture or pass a template")
        face_mats = [min(s, num_slots - 1) for s in face_mats]
        data = wmb_build.build_mesh_materials(vertices, faces, face_mats,
                                              name="SCR_MESH",
                                              materials=materials)
        xs = [v[0] for v in vertices]
        ys = [v[1] for v in vertices]
        zs = [v[2] for v in vertices]
        bbox = [min(xs), min(ys), min(zs), max(xs), max(ys), max(zs)]
    finally:
        ev.to_mesh_clear()

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    wmb_path = out / f"{name}.wmb"
    wmb_path.write_bytes(data)
    spec = {"name": name, "wmb": str(wmb_path),
            "pos": [loc.x, loc.z, -loc.y], "rot": [0.0, 0.0, 0.0],
            "scale": [1.0, 1.0, 1.0],
            "materials": [{"shader": m["shader"],
                           "textures": [f"{b[2]:08X}" for b in m["bindings"]],
                           "tint": list(m["params"][:4])}
                          for m in materials],
            "collision": {
                "center_local": [(bbox[0] + bbox[3]) / 2, (bbox[1] + bbox[4]) / 2,
                                 (bbox[2] + bbox[5]) / 2],
                "half": [(bbox[3] - bbox[0]) / 2, (bbox[4] - bbox[1]) / 2,
                         (bbox[5] - bbox[2]) / 2],
            }}
    if project_path is not None:
        from . import project
        manifest = project.load(project_path)
        prev = ob.get("mgr_id")
        prev = str(prev) if prev else None
        ident = prev
        rec = manifest["objects"].get(ident) if ident else None
        if not rec or rec.get("kind") != "model" or rec.get("name") != name:
            ident = next((i for i, r in sorted(manifest["objects"].items())
                          if r.get("kind") == "model"
                          and r.get("name") == name), None)
        if ident is None:
            ident = project.mint(manifest, "model")
            if prev and prev in manifest["objects"]:
                manifest["objects"][prev]["present"] = False
        project.bind(manifest, ident,
                     {"kind": "model", "name": name, "wmb": str(wmb_path),
                      "present": True})
        project.save(project_path, manifest)
        ob["mgr_id"] = ident
        spec["id"] = ident
    (out / f"{name}.json").write_text(json.dumps(spec, indent=1) + "\n",
                                      encoding="utf-8")
    return {"wmb": str(wmb_path), "vertices": len(vertices),
            "triangles": len(faces), "spec": spec}
