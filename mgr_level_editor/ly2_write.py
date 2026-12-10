"""LY2 writer: build prop placement from a template and the Blender scene."""
import math
import struct

from .ly2 import parse_ly2


def _rot_byte(rot):
    return int(round(rot * 0x80 / math.pi)) & 0xFF


def build_ly2(template: bytes, scene):
    """scene: {(group_name, instance_index): (pos, scale, rot_y)}

    Template groups define order/metadata; instances present in `scene` are
    written. Missing template instances are deleted; extra ones are appended.
    """
    tpl = parse_ly2(template)
    flags = struct.unpack_from("<I", template, 4)[0]
    mystery_ptr, mystery_count = struct.unpack_from("<II", template, 12)
    mystery = template[mystery_ptr:mystery_ptr + 12 * mystery_count]

    scene_keys = set(scene)
    out_groups = []
    known = set()
    for g in tpl["groups"]:
        name = g["name"]
        known.add(name)
        defaults = g["instances"][0] if g["instances"] else None
        instances = []
        tpl_count = len(g["instances"])
        extra = sorted(i for (n, i) in scene_keys if n == name and i >= tpl_count)
        for inst in g["instances"]:
            key = (name, inst["index"])
            if key not in scene:
                continue
            pos, scale, rot = scene[key]
            instances.append((pos, scale, rot, inst))
        for idx in extra:
            pos, scale, rot = scene[(name, idx)]
            instances.append((pos, scale, rot, None))
        if not instances:
            if defaults is None:
                continue
        out_groups.append({"name": name, "category": g["category"],
                           "flags_a": g["flags_a"], "flags_b": g["flags_b"],
                           "instances": instances, "defaults": defaults})

    for name in sorted({n for (n, i) in scene_keys if n not in known}):
        entries = sorted((i, scene[(n, i)]) for (n, i) in scene_keys if n == name)
        instances = [(pos, scale, rot, None) for _, (pos, scale, rot) in entries]
        out_groups.append({"name": name, "category": name[:2],
                           "flags_a": 0, "flags_b": 0,
                           "instances": instances, "defaults": None})

    table_end = 0x14 + 0x14 * len(out_groups)
    inst_count = sum(len(g["instances"]) for g in out_groups)
    inst_ptr = table_end
    mystery_out_ptr = inst_ptr + 0x28 * inst_count

    out = bytearray(0x14 + 0x14 * len(out_groups))
    struct.pack_into("<4sIIII", out, 0, b"LY2\0", flags, len(out_groups), mystery_out_ptr, mystery_count)
    cursor = inst_ptr
    for gi, g in enumerate(out_groups):
        base = 0x14 + 0x14 * gi
        struct.pack_into("<II", out, base, g["flags_a"], g["flags_b"])
        out[base + 8:base + 10] = g["category"].encode("ascii")[:2].ljust(2, b"\0")
        prop_id = int(g["name"][2:6], 16)
        struct.pack_into("<H", out, base + 10, prop_id)
        struct.pack_into("<II", out, base + 12, cursor, len(g["instances"]))
        for pos, scale, rot, meta in g["instances"]:
            if len(out) < cursor + 0x28:
                out.extend(b"\0" * (cursor + 0x28 - len(out)))
            if meta is not None:
                unknown, flags_v = meta["unknown"], meta["flags"]
                ihash, zero = meta["hash"], meta["zero"]
            elif g["defaults"] is not None:
                unknown, flags_v = g["defaults"]["unknown"], g["defaults"]["flags"]
                ihash, zero = g["defaults"]["hash"], g["defaults"]["zero"]
            else:
                unknown, flags_v, ihash, zero = 0, 0, 0, 0xFFFFFFFF
            flags_v = (flags_v & ~0xFF) | _rot_byte(rot)
            struct.pack_into("<3f3fIIII", out, cursor, *pos, *scale,
                             unknown, flags_v, ihash, zero)
            cursor += 0x28
    while len(out) < mystery_out_ptr:
        out.append(0)
    out.extend(mystery)
    return bytes(out)


def write_ly2(template: bytes, edits):
    """Backward-compatible patch of existing instances only."""
    ly2 = parse_ly2(template)
    scene = {}
    for g in ly2["groups"]:
        for inst in g["instances"]:
            key = (g["name"], inst["index"])
            scene[key] = (inst["pos"], inst["scale"], inst["rot"])
    scene.update(edits)
    return build_ly2(template, scene), len(edits)
