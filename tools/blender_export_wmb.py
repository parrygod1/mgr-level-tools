"""Run inside Blender: export mesh vertices into WMB patch JSON.

Only edits vertices that already exist; it preserves the WMB structure by
writing positions back by their original vertex indices.
"""
import bpy
import json
from pathlib import Path

OUT = r"D:/Games/Metal Gear Rising - Revengeance/reversing/level-structure/work/editor/wmb_edits.json"


def main(out=OUT):
    doc = {"models": {}}
    from collections import Counter
    from mathutils import Matrix

    wmb = bpy.data.collections.get("WMB")
    if wmb is None:
        print("no WMB collection in this scene; skipping WMB vertex export")
        return doc
    for c in bpy.data.collections:
        if c.name not in wmb.children:
            continue
        obs = [ob for ob in c.all_objects
               if ob.type == "MESH" and "VertexIndexStart" in ob]
        if not obs:
            continue
        # the SCR model transform is the dominant object transform in a model
        keys = [tuple(round(v, 3) for v in ob.matrix_world.translation) for ob in obs]
        base_key = Counter(keys).most_common(1)[0][0]
        base_ob = next(ob for ob in obs
                       if tuple(round(v, 3) for v in ob.matrix_world.translation) == base_key)
        base = base_ob.matrix_world.copy()
        verts = []
        for ob in obs:
            start = int(ob["VertexIndexStart"])
            mapping = ob.get("mgr_indices")
            off = ob.matrix_world.translation - base.translation
            use_delta = any(abs(v) > 1e-4 for v in off)
            delta = base.inverted() @ ob.matrix_world if use_delta else None
            for i, v in enumerate(ob.data.vertices):
                p = delta @ v.co if delta is not None else v.co
                index = int(mapping[i]) if mapping is not None and i < len(mapping) else start + i
                verts.append({"index": index,
                              "pos": [float(x) for x in p]})
        if verts:
            doc["models"][c.name] = verts
    Path(out).write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"exported {sum(len(v) for v in doc['models'].values())} vertices "
          f"across {len(doc['models'])} models -> {out}")
    return doc


exported = main()
result = {"models": len(exported["models"])}
