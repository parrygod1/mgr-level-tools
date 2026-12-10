"""LY2 prop placement parser."""
import struct


def parse_ly2(data: bytes):
    if data[:4] != b"LY2\0":
        raise ValueError("not LY2")
    flags, group_count, mystery_ptr, mystery_count = struct.unpack_from("<4I", data, 4)
    groups = []
    for i in range(group_count):
        base = 0x14 + 0x14 * i
        flags_a, flags_b = struct.unpack_from("<II", data, base)
        category = data[base + 8:base + 10].decode("ascii", "replace")
        prop_id = struct.unpack_from("<H", data, base + 10)[0]
        inst_off, inst_count = struct.unpack_from("<II", data, base + 12)
        instances = []
        for k in range(inst_count):
            off = inst_off + 0x28 * k
            pos = struct.unpack_from("<3f", data, off)
            scale = struct.unpack_from("<3f", data, off + 12)
            unknown, inst_flags, inst_hash, zero = struct.unpack_from("<4I", data, off + 24)
            instances.append({"index": k, "pos": pos, "scale": scale,
                              "unknown": unknown, "flags": inst_flags,
                              "rot": (inst_flags & 0xFF) * 3.1415926535 / 0x80,
                              "hash": inst_hash, "zero": zero})
        groups.append({"name": f"{category}{prop_id:04X}", "category": category,
                       "flags_a": flags_a, "flags_b": flags_b, "instances": instances})
    return {"group_count": group_count, "groups": groups,
            "mystery_ptr": mystery_ptr, "mystery_count": mystery_count}
