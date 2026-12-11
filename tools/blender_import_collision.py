"""Run inside Blender to add Havok collision volumes to the editor scene.

Call from the MCP console with:

    exec(open(r".../tools/blender_import_collision.py", encoding="utf-8").read())

It reads COLLISION_JSON (default: work/editor/collision.json) and creates a
`Collision` collection of solid, colored hulls with HKX ids in custom
properties. The meshes keep a wire edge overlay so individual hulls stay
readable; the display type is SOLID rather than WIRE.
"""
import bmesh
import bpy
import json
import os
import sys
from pathlib import Path

try:
    from mgr_level_editor.collision import (kind_for_volume,
                                             style_collision_object)
except ImportError:
    sys.path.insert(0, r"D:/Games/Metal Gear Rising - Revengeance/reversing/addon")
    from mgr_level_editor.collision import (kind_for_volume,
                                             style_collision_object)

COLLISION_JSON = (os.environ.get("MGR_COLLISION_JSON")
                  or r"D:/Games/Metal Gear Rising - Revengeance/reversing/level-structure/work/editor/collision.json")


def bpos(p):
    """Havok (x, y_up, z) -> Blender (x, -z, y)."""
    return (p[0], -p[2], p[1])


def main(path=COLLISION_JSON):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    scene = bpy.context.scene
    coll = bpy.data.collections.get("Collision")
    if coll is None:
        coll = bpy.data.collections.new("Collision")
        scene.collection.children.link(coll)
    else:
        for ob in list(coll.objects):
            bpy.data.objects.remove(ob, do_unlink=True)

    counts = {"hull": 0, "box": 0}
    for body in data["bodies"]:
        for i, v in enumerate(body["volumes"]):
            pts = [bpos(p) for p in v["vertices"]]
            if len(pts) < 4:
                continue
            me = bpy.data.meshes.new(f"col_{v['id']}_{i}")
            bm = bmesh.new()
            try:
                for p in pts:
                    bm.verts.new(p)
                bm.verts.ensure_lookup_table()
                res = bmesh.ops.convex_hull(bm, input=list(bm.verts),
                                            use_existing_faces=False)
                interior = res.get("geom_interior", [])
                bmesh.ops.delete(bm, geom=interior, context="VERTS")
            except Exception:
                pass
            bm.to_mesh(me)
            bm.free()
            me.update()

            ob = bpy.data.objects.new(f"col_{v['id']}_{i}", me)
            coll.objects.link(ob)
            style_collision_object(ob, kind_for_volume(v))
            ob["hk_id"] = v["id"]
            ob["hk_body"] = v["body"]
            ob["hk_class"] = v["class"]
            ob["hk_direct"] = bool(v["direct"])
            ob["game_center"] = v["center"]
            ob["game_half"] = v["half"]
            counts["box" if v["class"] == "hkpBoxShape" else "hull"] += 1

    result = {"volumes": counts, "objects": len(coll.objects)}
    return result


result = main()
print(result)
