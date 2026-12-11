"""Import `_hvk_*` collision bodies baked into a Havok XML into CustomBoxes.

One-off migration for builds that used a baked collision chunk: boxes that
exist only inside the XML are recreated as editable cubes, so `export_collision`
re-emits them on every build.

Run inside Blender with the editor scene open:

    exec(open(r".../addon/tools/migrate_custom_boxes.py").read())

or headless:

    blender --background the.blend --python migrate_custom_boxes.py
"""
import argparse
import re
import xml.etree.ElementTree as ET
from pathlib import Path

import bmesh
import bpy

DEFAULT_XML = (r"D:/Games/Metal Gear Rising - Revengeance/reversing/"
               r"level-structure/work/havok/custom_level.xml")
COLLECTION = "CustomBoxes"
MATERIAL = "MGR_collision_box"


def _params(obj):
    return {p.get("name"): (p.text or "").strip() for p in obj.findall("hkparam")}


def _floats(text):
    return [float(v) for v in re.findall(r"-?\d+\.?\d*", text or "")]


def read_boxes(xml_path):
    """Return [{name, center, half}] for every `_hvk_*` box body in the XML."""
    data = ET.parse(xml_path).getroot().find(".//hksection[@name='__data__']")
    objects = {o.get("name"): o for o in data.findall("hkobject")}
    boxes = []
    for obj in data.iter("hkobject"):
        if obj.get("class") != "hkpRigidBody":
            continue
        params = _params(obj)
        name = params.get("name", "")
        if not name.startswith("_hvk_"):
            continue
        shape_id = None
        coll = obj.find("hkparam[@name='collidable']")
        if coll is not None:
            shape = coll.find("hkobject/hkparam[@name='shape']")
            if shape is not None:
                shape_id = (shape.text or "").strip()
        shape = objects.get(shape_id)
        if shape is None:
            continue
        shape_params = _params(shape)
        center = _floats(shape_params.get("aabbCenter"))[:3]
        half = _floats(shape_params.get("aabbHalfExtents"))[:3]
        if len(center) < 3 or len(half) < 3:
            continue
        boxes.append({"name": name, "center": center, "half": half})
    return boxes


def game_to_blender(point):
    """Havok (x, y_up, z) -> Blender (x, -z, y)."""
    return (point[0], -point[2], point[1])


def _collection():
    coll = bpy.data.collections.get(COLLECTION)
    if coll is None:
        coll = bpy.data.collections.new(COLLECTION)
        bpy.context.scene.collection.children.link(coll)
    return coll


def _material():
    mat = bpy.data.materials.get(MATERIAL)
    if mat is None:
        mat = bpy.data.materials.new(MATERIAL)
        mat.diffuse_color = (0.15, 0.95, 0.35, 1.0)
    return mat


def _existing_names(coll):
    names = set()
    for ob in coll.objects:
        names.add(ob.get("hk_name") or ob.name)
        names.add(ob.name)
    return names


def add_box(name, center, half, coll):
    mesh = bpy.data.meshes.new(f"box_{name}")
    bm = bmesh.new()
    try:
        bmesh.ops.create_cube(bm, size=2.0)
    finally:
        bm.to_mesh(mesh)
        bm.free()
    mesh.update()
    mesh.materials.append(_material())
    ob = bpy.data.objects.new(name.lstrip("_"), mesh)
    coll.objects.link(ob)
    ob.location = game_to_blender(center)
    # A unit cube scaled by the half extents reproduces the box exactly.
    ob.scale = (half[0], half[2], half[1])
    ob["hk_name"] = name
    return ob


def migrate(xml_path=DEFAULT_XML, dry_run=False):
    boxes = read_boxes(xml_path)
    coll = _collection()
    existing = _existing_names(coll)
    added = []
    for box in boxes:
        if box["name"] in existing:
            continue
        added.append(box["name"])
        if not dry_run:
            add_box(box["name"], box["center"], box["half"], coll)
    if not dry_run:
        bpy.context.view_layer.update()
    return {"read": len(boxes), "added": added}


def _main():
    argv = []
    if "--" in __import__("sys").argv:
        argv = __import__("sys").argv[__import__("sys").argv.index("--") + 1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--xml", default=DEFAULT_XML)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    info = migrate(args.xml, dry_run=args.dry_run)
    print("custom boxes:", info)


if __name__ == "__main__":
    _main()
