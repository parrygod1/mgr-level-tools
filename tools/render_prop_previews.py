"""Render small catalog thumbnails with Blender (run headless).

  blender --background --factory-startup \
      --python tools/render_prop_previews.py -- --limit 20 --force

The script reads ``reversing/addon/catalog/catalog.json``, builds each prop through the
same WMB/material importer as the addon, and writes 128x128 Workbench PNGs to
``reversing/addon/catalog/thumbs/<id>.png``.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
ADDON = ROOT / "reversing/addon"
ADDON_PARENT = ADDON
CATALOG = ADDON / "catalog/catalog.json"
THUMBS = ADDON / "catalog/thumbs"
PROPS = ADDON / "catalog/props"
GAME = Path("D:/Games/MGR_ModCopy")

sys.path.insert(0, str(ADDON_PARENT))
from mgr_level_editor import props as P  # noqa: E402


def parse_args():
    argv = sys.argv
    argv = argv[argv.index("--") + 1:] if "--" in argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--size", type=int, default=128)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--categories", default="")
    ap.add_argument("--only", default="")
    return ap.parse_args(argv)


def clear_scene():
    for ob in list(bpy.data.objects):
        bpy.data.objects.remove(ob, do_unlink=True)
    for me in list(bpy.data.meshes):
        if me.users == 0:
            bpy.data.meshes.remove(me)
    for mat in list(bpy.data.materials):
        if mat.users == 0:
            bpy.data.materials.remove(mat)


def scene_setup(size):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = size
    scene.render.resolution_y = size
    scene.render.resolution_percentage = 100
    scene.render.film_transparent = False
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.studio_light = "paint.sl"
    scene.display.shading.studiolight_intensity = 1.6
    scene.display.shading.color_type = "TEXTURE"
    scene.display.shading.show_shadows = False
    scene.display.shading.shadow_intensity = 0.25
    scene.display.shading.show_cavity = True
    scene.display.shading.cavity_type = "WORLD"
    scene.display.shading.curvature_ridge_factor = 1.0
    scene.display.shading.curvature_valley_factor = 1.0
    scene.display.shading.background_type = "WORLD"
    scene.world.color = (0.05, 0.055, 0.065)
    scene.view_settings.view_transform = "Standard"
    return scene


def object_bounds(objects):
    pts = []
    dg = bpy.context.evaluated_depsgraph_get()
    for ob in objects:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        try:
            mw = ob.matrix_world
            pts.extend(mw @ v.co for v in me.vertices)
        finally:
            ev.to_mesh_clear()
    if not pts:
        return None, None, None
    mins = Vector((min(p.x for p in pts), min(p.y for p in pts),
                   min(p.z for p in pts)))
    maxs = Vector((max(p.x for p in pts), max(p.y for p in pts),
                   max(p.z for p in pts)))
    center = (mins + maxs) * 0.5
    dims = maxs - mins
    return mins, maxs, center, dims


def add_camera(center, dims):
    cam_data = bpy.data.cameras.new("PreviewCam")
    cam = bpy.data.objects.new("PreviewCam", cam_data)
    bpy.context.scene.collection.objects.link(cam)
    cam_data.type = "ORTHO"
    span = max(dims.x, dims.y, dims.z, 0.15)
    cam_data.ortho_scale = span * 1.22
    cam_data.lens = 50
    direction = Vector((1.0, -0.85, 0.55)).normalized()
    cam.location = center + direction * (span * 4.0 + 2.0)
    # Look at the center, keeping world +Z up.
    track = cam.constraints.new("TRACK_TO")
    empty = bpy.data.objects.new("PreviewTarget", None)
    bpy.context.scene.collection.objects.link(empty)
    empty.location = center
    track.target = empty
    track.track_axis = "TRACK_NEGATIVE_Z"
    track.up_axis = "UP_Y"
    bpy.context.scene.camera = cam
    return cam, empty


def render_one(entry, scene, size):
    name = entry["id"]
    wmb = P._load_wmb(GAME, name, PROPS)
    if wmb is None:
        return False, "no wmb"
    chunks = P._load_dds_chunks(GAME, name, PROPS)
    built = P._build_meshes(wmb, name, chunks)
    if not built:
        return False, "no meshes"
    objects = []
    for me, bidx, mesh_name, vmeta in built:
        ob = bpy.data.objects.new(f"{name}_{bidx}", me)
        scene.collection.objects.link(ob)
        ob.rotation_euler = (math.radians(90), 0, 0)
        bpy.context.view_layer.update()
        objects.append(ob)
    bounds = object_bounds(objects)
    if bounds[0] is None:
        return False, "no vertices"
    mins, maxs, center, dims = bounds
    # Drop the model onto z=0 for a stable framing.
    shift = -mins.z
    for ob in objects:
        ob.location.z += shift
    center.z += shift
    # A small ground card catches the workbench shadow.
    bpy.ops.mesh.primitive_plane_add(size=max(dims.x, dims.y, 1.0) * 4.0,
                                     location=(center.x, center.y, 0))
    floor = bpy.context.active_object
    floor.name = "PreviewFloor"
    mat = bpy.data.materials.new("PreviewFloor")
    mat.diffuse_color = (0.11, 0.12, 0.14, 1.0)
    floor.data.materials.append(mat)
    add_camera(center, dims)
    out = THUMBS / f"{name}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(out)
    bpy.ops.render.render(write_still=True)
    return True, str(out)


def main():
    args = parse_args()
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    entries = catalog["entries"]
    if args.categories:
        wanted = {c.strip().lower() for c in args.categories.split(",") if c.strip()}
        entries = [e for e in entries if e["category"] in wanted]
    if args.only:
        wanted = {c.strip().lower() for c in args.only.split(",") if c.strip()}
        entries = [e for e in entries if e["id"].lower() in wanted]
    entries = [e for e in entries if e.get("addable")]
    if not args.force:
        entries = [e for e in entries
                   if not (THUMBS / f"{e['id']}.png").exists()]
    if args.limit:
        entries = entries[:args.limit]
    print(f"rendering {len(entries)} thumbnails ({args.size}px)")
    scene = scene_setup(args.size)
    done = failed = 0
    for i, entry in enumerate(entries, 1):
        clear_scene()
        try:
            ok, info = render_one(entry, scene, args.size)
        except Exception as exc:
            ok, info = False, f"{type(exc).__name__}: {exc}"
        if ok:
            done += 1
        else:
            failed += 1
            print(f"  FAIL {entry['id']}: {info}")
        if i % 25 == 0 or i == len(entries):
            print(f"  {i}/{len(entries)} ok={done} failed={failed}", flush=True)
    print(f"done: {done} rendered, {failed} failed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
