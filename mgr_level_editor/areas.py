"""Read psca area volumes and build a Blender preview collection."""
import bmesh
import bpy

from .bxm import build_tree, find, parse

DEFAULT_TRIGGER_AREAS = (14,)

AREA_STYLES = {
    "area": {
        "color": (0.12, 0.55, 1.0, 1.0),
        "emission": 0.10,
        "thickness": 0.12,
    },
    "trigger": {
        "color": (1.0, 0.10, 0.75, 1.0),
        "emission": 0.45,
        "thickness": 0.30,
    },
}


def _floats(text):
    return [float(x) for x in (text or "").split()]


def read_areas(data):
    """Return the hexahedron volumes in a pe01_psca.bxm tree."""
    tree = build_tree(parse(data))
    areas = []
    for node, _ in find(tree, lambda n: n.name == "AtPrim"):
        fields = {c.name: c.value for c in node.children}
        if not all(k in fields for k in ("eId", "Trans", "HeightHalf",
                                         "Point0", "Point1", "Point2", "Point3")):
            continue
        trans = _floats(fields["Trans"])
        points = [_floats(fields[f"Point{i}"]) for i in range(4)]
        if len(trans) < 3 or any(len(p) < 2 for p in points):
            continue
        matrix = []
        for i in range(3):
            row = _floats(fields.get(f"WorldMatrixIm{i}", "1 0 0 0"))
            matrix.append((row + [0.0, 0.0, 0.0])[:3])
        areas.append({
            "id": int(fields["eId"]),
            "work_no": int(fields.get("eWorkNo", "0") or 0),
            "name": fields.get("eAtName", ""),
            "type": int(fields.get("Type", "0") or 0),
            "trans": trans[:3],
            "points": [p[:2] for p in points],
            "height_half": float(fields["HeightHalf"]),
            "matrix": matrix,
        })
    return areas


def area_corners(area):
    """Eight game-space corners -> Blender-space corners.

    Points lie in the game X/Z plane; HeightHalf extends along game Y. The
    stored WorldMatrix rotation is applied before the Havok->Blender flip.
    """
    x, y, z = area["trans"]
    h = area["height_half"]
    r = area["matrix"]
    out = []
    for dz in (-h, h):
        for px, pz in area["points"]:
            gx = r[0][0] * px + r[0][1] * dz + r[0][2] * pz + x
            gy = r[1][0] * px + r[1][1] * dz + r[1][2] * pz + y
            gz = r[2][0] * px + r[2][1] * dz + r[2][2] * pz + z
            out.append((gx, -gz, gy))
    return out


def _material(kind):
    style = AREA_STYLES[kind]
    color = tuple(style["color"])
    name = f"MGR_area_{kind}"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.metallic = 0.0
    mat.roughness = 0.65
    mat.use_backface_culling = False
    tree = mat.node_tree
    if tree is None:
        mat.use_nodes = True
        tree = mat.node_tree
    if tree is not None:
        tree.nodes.clear()
        out = tree.nodes.new("ShaderNodeOutputMaterial")
        out.location = (320, 0)
        bsdf = tree.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.location = (0, 0)
        bsdf.inputs["Base Color"].default_value = color
        bsdf.inputs["Metallic"].default_value = 0.0
        bsdf.inputs["Roughness"].default_value = 0.65
        for socket_name in ("Specular IOR Level", "Specular"):
            socket = bsdf.inputs.get(socket_name)
            if socket is not None:
                socket.default_value = 0.0
        for socket_name in ("Emission Color", "Emission"):
            socket = bsdf.inputs.get(socket_name)
            if socket is not None:
                socket.default_value = color
                break
        strength = bsdf.inputs.get("Emission Strength")
        if strength is not None:
            strength.default_value = style["emission"]
        tree.links.new(bsdf.outputs[0], out.inputs["Surface"])
    mat["mgr_area_kind"] = kind
    return mat


def build_area_preview(data, collection_name="MGR_Areas",
                       trigger_ids=DEFAULT_TRIGGER_AREAS):
    """Create/rebuild the area-cage preview collection in the current scene."""
    areas = read_areas(data)
    trigger_ids = {int(x) for x in trigger_ids}
    coll = bpy.data.collections.get(collection_name)
    if coll is None:
        coll = bpy.data.collections.new(collection_name)
        bpy.context.scene.collection.children.link(coll)
    for ob in list(coll.objects):
        bpy.data.objects.remove(ob, do_unlink=True)

    counts = {"areas": 0, "triggers": 0}
    for area in areas:
        is_trigger = area["id"] in trigger_ids
        kind = "trigger" if is_trigger else "area"
        style = AREA_STYLES[kind]
        me = bpy.data.meshes.new(f"area_{area['id']}_{area['work_no']}")
        bm = bmesh.new()
        try:
            for p in area_corners(area):
                bm.verts.new(p)
            bm.verts.ensure_lookup_table()
            res = bmesh.ops.convex_hull(bm, input=list(bm.verts),
                                        use_existing_faces=False)
            interior = res.get("geom_interior", [])
            if interior:
                bmesh.ops.delete(bm, geom=interior, context="VERTS")
        finally:
            bm.to_mesh(me)
            bm.free()
        me.update()
        me.materials.append(_material(kind))

        base = "TriggerArea" if is_trigger else "Area"
        name = f"{base}_{area['id']}" if is_trigger else f"{base}_{area['id']}_{area['work_no']}"
        ob = bpy.data.objects.new(name, me)
        coll.objects.link(ob)
        ob.display_type = "SOLID"
        ob.show_in_front = is_trigger
        ob.show_name = is_trigger
        ob.color = style["color"]
        ob["mgr_area_id"] = area["id"]
        ob["mgr_area_work_no"] = area["work_no"]
        ob["mgr_area_name"] = area["name"]
        ob["mgr_area_kind"] = kind
        if is_trigger:
            ob["mgr_area_trigger"] = True
            ob["mgr_area_enemy_corps"] = 0
        mod = ob.modifiers.new("AreaCage", "WIREFRAME")
        mod.thickness = style["thickness"]
        mod.use_replace = True
        mod.use_even_offset = True
        counts["areas"] += 1
        counts["triggers"] += int(is_trigger)

    counts["collection"] = collection_name
    return counts
