"""Visual style for imported Havok collision hulls.

Collision volumes are shown as filled solids with a wire edge overlay. The
shared materials keep their identity colors in Solid and Material Preview
shading, matching the phase-marker behavior.
"""
import bpy

COLLISION_STYLES = {
    "hull": {
        "color": (0.15, 0.75, 1.0, 1.0),
        "emission": 0.20,
    },
    "box": {
        "color": (0.20, 0.90, 0.40, 1.0),
        "emission": 0.20,
    },
    "direct": {
        "color": (1.0, 0.35, 0.15, 1.0),
        "emission": 0.20,
    },
}


def kind_for(direct=False, cls=""):
    if direct:
        return "direct"
    if cls == "hkpBoxShape":
        return "box"
    return "hull"


def kind_for_volume(volume):
    return kind_for(bool(volume.get("direct")), str(volume.get("class") or ""))


def kind_for_object(ob):
    return kind_for(bool(ob.get("hk_direct")), str(ob.get("hk_class") or ""))


def collision_material(kind):
    style = COLLISION_STYLES[kind]
    color = tuple(style["color"])
    name = f"MGR_collision_{kind}"
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    mat.diffuse_color = color
    mat.metallic = 0.0
    mat.roughness = 0.8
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
        bsdf.inputs["Roughness"].default_value = 0.8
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
    mat["mgr_collision_kind"] = kind
    mat["mgr_collision_color"] = list(color)
    return mat


def style_collision_object(ob, kind=None):
    kind = kind or kind_for_object(ob)
    style = COLLISION_STYLES[kind]
    mat = collision_material(kind)
    if ob.data is not None:
        if ob.data.materials:
            ob.data.materials[0] = mat
        else:
            ob.data.materials.append(mat)
    ob.color = style["color"]
    ob.display_type = "SOLID"
    ob.show_wire = True
    return kind
