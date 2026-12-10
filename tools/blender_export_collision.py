"""Run inside Blender to export collision edits to JSON.

    exec(open(r".../tools/blender_export_collision.py", encoding="utf-8").read())

Any collision hull whose object transform changed is exported with its new
world-space vertices/AABB/planes (including hulls inside Mopp trees). Cubes in
a `CustomBoxes` collection are exported as new axis-aligned collision boxes.
"""
import bpy
import json
from mathutils import Vector, Matrix
from pathlib import Path

OUT = r"D:/Games/Metal Gear Rising - Revengeance/reversing/level-structure/work/editor/collision_edits.json"


def game_point(p):
    """Blender (x, y, z) -> Havok (x, y_up, z)."""
    return (p[0], p[2], -p[1])


def is_identity(mat):
    return all(abs(mat[i][j] - (1.0 if i == j else 0.0)) < 1e-4
               for i in range(4) for j in range(4))


def main(out=OUT):
    bpy.context.view_layer.update()
    edits = {"hulls": [], "boxes": []}

    coll = bpy.data.collections.get("Collision")
    if coll:
        for ob in coll.objects:
            if ob.type != "MESH":
                continue
            mat = ob.matrix_world
            if is_identity(mat):
                continue
            pts = [game_point(mat @ v.co) for v in ob.data.vertices]
            if len(pts) < 4:
                continue
            center = [sum(p[i] for p in pts) / len(pts) for i in range(3)]
            half = [max(abs(p[i] - center[i]) for p in pts) for i in range(3)]
            planes = []
            # translation-only moves keep face normals unchanged
            for poly in ob.data.polygons:
                n = game_point(poly.normal)
                p = game_point(mat @ ob.data.vertices[poly.vertices[0]].co)
                planes.append([n[0], n[1], n[2], -sum(n[i] * p[i] for i in range(3))])
            edits["hulls"].append({
                "id": ob.get("hk_id"),
                "body": ob.get("hk_body"),
                "direct": bool(ob.get("hk_direct")),
                "vertices": [[round(v, 6) for v in p] for p in pts],
                "center": [round(v, 6) for v in center],
                "half": [round(v, 6) for v in half],
                "planes": [[round(v, 6) for v in p] for p in planes],
            })

    boxes = bpy.data.collections.get("CustomBoxes")
    if boxes:
        for ob in boxes.objects:
            if ob.type != "MESH":
                continue
            corners = [game_point(ob.matrix_world @ Vector(c)) for c in ob.bound_box]
            lo = [min(c[i] for c in corners) for i in range(3)]
            hi = [max(c[i] for c in corners) for i in range(3)]
            center = [(lo[i] + hi[i]) / 2 for i in range(3)]
            half = [(hi[i] - lo[i]) / 2 for i in range(3)]
            edits["boxes"].append({
                "name": ob.get("hk_name") or ob.name,
                "center": [round(v, 6) for v in center],
                "half": [round(v, 6) for v in half],
            })

    Path(out).write_text(json.dumps(edits, indent=1) + "\n", encoding="utf-8")
    print(f"exported {len(edits['hulls'])} hulls, {len(edits['boxes'])} boxes -> {out}")
    return edits


edits = main()
result = edits
