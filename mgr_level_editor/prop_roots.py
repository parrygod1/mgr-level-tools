"""Selectable, non-rendering box root for each LY2 prop instance.

The old handles were 0.5 m axis empties: hard to click when a prop is large.
A root mesh spanning the instance's geometry keeps the exact same transform
(and therefore the same exported position/yaw/scale), but gives the user a
whole-prop click target. It is never rendered or exported: export only reads
its matrix, and the real prop meshes remain its children.
"""
from __future__ import annotations

import bpy
from mathutils import Vector

ROOT_KEY = "mgr_prop_root"


def _material():
    mat = bpy.data.materials.get("MGR_PropRoot")
    if mat is None:
        mat = bpy.data.materials.new("MGR_PropRoot")
    mat.diffuse_color = (0.25, 0.85, 1.0, 0.08)
    mat.use_nodes = True
    mat.use_backface_culling = False
    tree = mat.node_tree
    if tree is not None:
        tree.nodes.clear()
        out = tree.nodes.new("ShaderNodeOutputMaterial")
        bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = (0.25, 0.85, 1.0, 1.0)
        bsdf.inputs["Alpha"].default_value = 0.0
        try:
            mat.surface_render_method = "BLENDED"
        except (AttributeError, TypeError):
            pass
        tree.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def local_bounds(handle, pad=0.02):
    """Axis-aligned bounds of the prop's meshes in the handle's local space."""
    inv = handle.matrix_world.inverted()
    points = []
    for child in handle.children_recursive:
        if child.type != "MESH":
            continue
        for corner in child.bound_box:
            points.append(inv @ (child.matrix_world @ Vector(corner)))
    if not points:
        return None
    mins = [min(p[i] for p in points) for i in range(3)]
    maxs = [max(p[i] for p in points) for i in range(3)]
    span = [max(0.1, hi - lo) for lo, hi in zip(mins, maxs)]
    mins = [lo - pad * s for lo, s in zip(mins, span)]
    maxs = [hi + pad * s for hi, s in zip(maxs, span)]
    return mins, maxs


def box_mesh(name, bounds):
    mins, maxs = bounds
    x0, y0, z0 = mins
    x1, y1, z1 = maxs
    verts = [(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
             (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4),
             (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    me = bpy.data.meshes.new(name + "_RootBox")
    me.from_pydata(verts, [], faces)
    me.update()
    me.materials.append(_material())
    return me


def style(ob):
    """Keep the root usable as a click target but out of render/export."""
    ob.hide_render = True
    ob.hide_select = False
    ob.display_type = "WIRE"
    ob.show_wire = False
    ob.show_in_front = True
    ob.show_name = False
    ob.color = (0.25, 0.85, 1.0, 0.35)
    return ob


def upgrade(handle):
    """Replace an EMPTY prop handle with a box mesh root; return the root.

    The old object's transform, custom properties and children are preserved,
    so export sees the same instance as before. Existing mesh roots are
    restyled and their bounds refreshed instead of being recreated.
    """
    if handle is None:
        return None
    if handle.get(ROOT_KEY):
        bounds = local_bounds(handle)
        if bounds is not None:
            me = box_mesh(handle.name, bounds)
            old = handle.data
            handle.data = me
            if old is not None and old.users == 0:
                bpy.data.meshes.remove(old)
        return style(handle)

    bounds = local_bounds(handle) or ((-0.5, -0.5, -0.5), (0.5, 0.5, 0.5))
    active = bpy.context.view_layer.objects.active
    selected = handle.select_get()
    root = bpy.data.objects.new(handle.name, box_mesh(handle.name, bounds))
    for coll in handle.users_collection:
        coll.objects.link(root)
    root.matrix_world = handle.matrix_world.copy()
    for key in handle.keys():
        if key == "_RNA_UI":
            continue
        try:
            root[key] = handle[key]
        except (TypeError, ValueError):
            pass
    root[ROOT_KEY] = 1
    for child in list(handle.children):
        world = child.matrix_world.copy()
        child.parent = root
        child.matrix_world = world
    if active == handle:
        bpy.context.view_layer.objects.active = root
    if selected:
        root.select_set(True)
    old_name = handle.name
    bpy.data.objects.remove(handle, do_unlink=True)
    root.name = old_name  # keep the familiar bm017B_0-style name
    return style(root)


def upgrade_all(coll_name="MGR_Props"):
    """Convert every legacy empty handle in a collection; return the count."""
    coll = bpy.data.collections.get(coll_name)
    if coll is None:
        return 0
    handles = [ob for ob in coll.objects
               if ob.type == "EMPTY" and "mgr_prop" in ob]
    for ob in handles:
        upgrade(ob)
    return len(handles)
