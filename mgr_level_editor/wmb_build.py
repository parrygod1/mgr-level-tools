#!/usr/bin/env python3
"""Minimal WMB4 builder for new static box geometry, with optional real material."""
import struct


def _half(v):
    return struct.pack("<e", v)


def _normal_bits(nx, ny, nz):
    x = int(round(nx * 1023)) & 0x7FF
    y = int(round(ny * 1023)) & 0x7FF
    z = int(round(nz * 511)) & 0x3FF
    return x | (y << 11) | (z << 22)


def read_material_template(path, index=0):
    data = open(path, "rb").read()
    fields = struct.unpack_from("<18I", data, 0x28)
    mat_ptr, mat_count = fields[11], fields[12]
    tex_ptr, tex_count = fields[13], fields[14]
    shader_ptr, tex_pairs_ptr, unknown08, params_ptr, tcount, ttrue, unk14, pcount = \
        struct.unpack_from("<4I4H", data, mat_ptr + index * 24)
    end = data.find(b"\0", shader_ptr)
    shader = data[shader_ptr:end].decode("ascii", "replace")
    pairs = list(struct.unpack_from(f"<{ttrue * 2}I", data, tex_pairs_ptr)) if ttrue else []
    params = list(struct.unpack_from(f"<{pcount}f", data, params_ptr)) if pcount else []
    tex_table = data[tex_ptr:tex_ptr + 8 * tex_count]
    return {"shader": shader, "unknown08": unknown08, "unk14": unk14,
            "pairs": pairs, "params": params, "tex_table": tex_table,
            "tex_count": tex_count}


def read_material_set(path):
    data = open(path, "rb").read()
    fields = struct.unpack_from("<18I", data, 0x28)
    mat_ptr, mat_count = fields[11], fields[12]
    tex_ptr, tex_count = fields[13], fields[14]
    mats = []
    for i in range(mat_count):
        shader_ptr, pair_ptr, unk08, param_ptr, tcount, ttrue, unk14, pcount = \
            struct.unpack_from("<4I4H", data, mat_ptr + i * 24)
        end = data.find(b"\0", shader_ptr)
        mats.append({
            "shader": data[shader_ptr:end].decode("ascii", "replace"),
            "unknown08": unk08, "unk14": unk14,
            "pairs": list(struct.unpack_from(f"<{ttrue * 2}I", data, pair_ptr)) if ttrue else [],
            "params": list(struct.unpack_from(f"<{pcount}f", data, param_ptr)) if pcount else [],
        })
    return {"mats": mats, "tex_table": data[tex_ptr:tex_ptr + 8 * tex_count],
            "tex_count": tex_count}


def template_materials(path):
    """Convert a template WMB's material set to authored-material dicts."""
    ms = read_material_set(path)
    tex = list(struct.iter_unpack("<II", ms["tex_table"]))
    out = []
    for m in ms["mats"]:
        bindings = []
        pairs = m["pairs"]
        for i in range(0, len(pairs) - 1, 2):
            flags, tid = tex[pairs[i + 1]]
            bindings.append((pairs[i], flags, tid))
        out.append({"shader": m["shader"], "params": m["params"],
                    "bindings": bindings, "unknown08": m["unknown08"],
                    "unk14": m["unk14"]})
    return out


def build_mesh_multi(vertices, faces, face_mats, name, template_wmb):
    """vertices: [(x,y,z,u,v,nx,ny,nz)], faces: [(a,b,c)], face_mats: int per face."""
    ms = read_material_set(template_wmb)
    mats = [{"shader": m["shader"], "params": m["params"],
             "pairs": m["pairs"], "unknown08": m["unknown08"],
             "unk14": m["unk14"]} for m in ms["mats"]]
    tex = list(struct.iter_unpack("<II", ms["tex_table"]))
    return _assemble(vertices, faces, face_mats, name, mats, tex)


def build_mesh_materials(vertices, faces, face_mats, name, materials):
    """Author the material and texture tables instead of copying a template.

    materials: [{"shader": str, "params": [float], "bindings": [(slot, flags,
                hash)]}]. Bindings are deduplicated into one WMB texture table;
    the table entry stores the bank hash the room WTB resolves.
    """
    tex_entries = []
    tex_index = {}
    out_mats = []
    for m in materials:
        pairs = []
        for slot, flags, h in m["bindings"]:
            key = (flags & 0xFFFFFFFF, h & 0xFFFFFFFF)
            idx = tex_index.get(key)
            if idx is None:
                idx = len(tex_entries)
                tex_index[key] = idx
                tex_entries.append(key)
            pairs.extend((slot, idx))
        out_mats.append({"shader": m["shader"],
                         "params": m.get("params") or [],
                         "pairs": pairs,
                         "unknown08": m.get("unknown08", 0),
                         "unk14": m.get("unk14", 0)})
    return _assemble(vertices, faces, face_mats, name, out_mats, tex_entries)


def _assemble(vertices, faces, face_mats, name, materials, tex_entries):
    used = sorted(set(face_mats))
    if not used:
        used = [0]
    vdata = bytearray()
    for x, y, z, u, v, nx, ny, nz in vertices:
        vdata += struct.pack("<3f", x, y, z)
        vdata += _half(u) + _half(v)
        vdata += struct.pack("<I", _normal_bits(nx, ny, nz))
        vdata += bytes((0, 0, 0, 0))
        vdata += struct.pack("<I", 0xFFFFFFFF)
        vdata += _half(0.0) + _half(0.0)

    batches = []
    indices = []
    for mat in used:
        sel = [f for f, m in zip(faces, face_mats) if m == mat]
        start = len(indices)
        for f in sel:
            indices.extend(f)
        batches.append({"mat": mat, "start": start, "count": len(sel) * 3})
    fdata = struct.pack(f"<{len(indices)}H", *indices)

    xs = [v[0] for v in vertices] or [0.0]
    ys = [v[1] for v in vertices] or [0.0]
    zs = [v[2] for v in vertices] or [0.0]
    bbox = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))

    out = bytearray(0x80)

    def put(blob, n=0x10):
        while len(out) % n:
            out.append(0)
        off = len(out)
        out.extend(blob)
        return off

    vg_off = put(bytearray(28))
    v_off = put(bytes(vdata))
    f_off = put(fdata)
    batch_off = put(bytearray(20 * len(batches)))
    desc_off = put(bytearray(32))
    bd_off = put(bytearray(16 * len(batches)))
    mat_off = put(bytearray(24 * len(materials)))
    pair_offs = [put(struct.pack(f"<{len(m['pairs'])}I", *m["pairs"])) if m["pairs"] else 0
                 for m in materials]
    param_offs = [put(struct.pack(f"<{len(m['params'])}f", *m["params"])) if m["params"] else 0
                  for m in materials]
    tex_table = b"".join(struct.pack("<II", flags, tid) for flags, tid in tex_entries)
    tex_off = put(tex_table)
    shader_offs = [put(m["shader"].encode("ascii") + b"\0", 1) for m in materials]
    mesh_off = put(bytearray(68))
    b0_off = put(struct.pack(f"<{len(batches)}H", *range(len(batches))))
    ml_off = put(struct.pack(f"<{len(used)}H", *used))
    name_off = put(name.encode("ascii") + b"\0", 1)

    struct.pack_into("<7I", out, vg_off, v_off, 0, 0, 0, len(vertices), f_off, len(indices))
    for i, b in enumerate(batches):
        struct.pack_into("<IiiII", out, batch_off + i * 20, 0, 0, b["start"],
                         len(vertices), b["count"])
    struct.pack_into("<IIIIIIII", out, desc_off, bd_off, len(batches), 0, 0, 0, 0, 0, 0)
    for i, b in enumerate(batches):
        struct.pack_into("<IIHhI", out, bd_off + i * 16, i, 0, b["mat"], -1, 0x100)
    for i, m in enumerate(materials):
        struct.pack_into("<4I4H", out, mat_off + i * 24,
                         shader_offs[i], pair_offs[i], m["unknown08"], param_offs[i],
                         len(m["pairs"]) // 2, len(m["pairs"]) // 2,
                         m["unk14"], len(m["params"]))
    struct.pack_into("<I6f", out, mesh_off, name_off, *bbox)
    struct.pack_into("<10I", out, mesh_off + 28, b0_off, len(batches), 0, 0, 0, 0, 0, 0,
                     ml_off, len(used))
    struct.pack_into("<4sII", out, 0, b"WMB4", 0, 0x10307)
    struct.pack_into("<HH", out, 0x0C, 0, 0xFFFF)
    struct.pack_into("<6f", out, 0x10, *bbox)
    struct.pack_into("<18I", out, 0x28,
                     vg_off, 1, batch_off, len(batches), desc_off,
                     0, 0, 0, 0, 0, 0,
                     mat_off, len(materials), tex_off, len(tex_entries),
                     mesh_off, 1, 0)
    return bytes(out)


CNM_PARAMS = [0.5, 0.5, 0.5, 1.0, 0.0, 0.0, -1.0, -1.0, 1.0, 1.0, 1.0, 0.0]


def authored_material(texture_hash, tint=(1.0, 1.0, 1.0, 1.0),
                      shader="cnm00_SxvXX", emissive=0.0, flags=0,
                      uv_scale=None, params=None):
    """A single-texture cnm material referencing a room WTB hash."""
    p = list(params) if params else list(CNM_PARAMS)
    p[0:4] = list(tint)
    p[4] = emissive
    if uv_scale is not None:
        p[8:11] = list(uv_scale)
    return {"shader": shader, "params": p,
            "bindings": [(0, flags, texture_hash)]}


def build_box(center=(0.0, 2.0, 20.0), size=(2.0, 2.0, 2.0), name="SCR_MESH",
              template_wmb=None):
    cx, cy, cz = center
    hx, hy, hz = (s / 2 for s in size)
    faces_def = [
        ((-1, 0, 0), [(cx - hx, cy - hy, cz - hz), (cx - hx, cy - hy, cz + hz),
                      (cx - hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz - hz)]),
        ((1, 0, 0), [(cx + hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz - hz),
                     (cx + hx, cy + hy, cz - hz), (cx + hx, cy + hy, cz + hz)]),
        ((0, -1, 0), [(cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
                      (cx + hx, cy - hy, cz - hz), (cx - hx, cy - hy, cz - hz)]),
        ((0, 1, 0), [(cx - hx, cy + hy, cz - hz), (cx + hx, cy + hy, cz - hz),
                     (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz)]),
        ((0, 0, -1), [(cx + hx, cy - hy, cz - hz), (cx - hx, cy - hy, cz - hz),
                      (cx - hx, cy + hy, cz - hz), (cx + hx, cy + hy, cz - hz)]),
        ((0, 0, 1), [(cx - hx, cy - hy, cz + hz), (cx + hx, cy - hy, cz + hz),
                     (cx + hx, cy + hy, cz + hz), (cx - hx, cy + hy, cz + hz)]),
    ]
    uvs = [(0, 0), (1, 0), (1, 1), (0, 1)]
    vertices = []
    indices = []
    for n, pts in faces_def:
        normal = _normal_bits(*n)
        base = len(vertices)
        for p, uv in zip(pts, uvs):
            v = bytearray()
            v += struct.pack("<3f", *p)
            v += _half(uv[0]) + _half(uv[1])
            v += struct.pack("<I", normal)
            v += bytes((0, 0, 0, 0))
            v += struct.pack("<I", 0xFFFFFFFF)
            v += _half(0.0) + _half(0.0)
            vertices.append(bytes(v))
        indices += [base, base + 1, base + 2, base, base + 2, base + 3]

    vdata = b"".join(vertices)
    fdata = struct.pack(f"<{len(indices)}H", *indices)
    bbox = (cx - hx, cy - hy, cz - hz, cx + hx, cy + hy, cz + hz)
    tmpl = read_material_template(template_wmb) if template_wmb else None

    out = bytearray(0x80)

    def put(blob, n=0x10):
        while len(out) % n:
            out.append(0)
        off = len(out)
        out.extend(blob)
        return off

    vg_off = put(bytearray(28))
    v_off = put(vdata)
    f_off = put(fdata)
    batch_off = put(bytearray(20))
    desc_off = put(bytearray(32))
    bd_off = put(bytearray(16))
    mat_off = put(bytearray(24))
    if tmpl:
        pair_off = put(struct.pack(f"<{len(tmpl['pairs'])}I", *tmpl["pairs"]))
        param_off = put(struct.pack(f"<{len(tmpl['params'])}f", *tmpl["params"]))
        tex_off = put(tmpl["tex_table"])
        shader_off = put(tmpl["shader"].encode("ascii") + b"\0", 1)
    else:
        pair_off = param_off = tex_off = 0
        shader_off = put(b"siv00_sbwfx\0", 1)
    mesh_off = put(bytearray(68))
    b0_off = put(struct.pack("<H", 0))
    ml_off = put(struct.pack("<H", 0))
    name_off = put(name.encode("ascii") + b"\0", 1)

    struct.pack_into("<7I", out, vg_off, v_off, 0, 0, 0, 24, f_off, len(indices))
    struct.pack_into("<IiiII", out, batch_off, 0, 0, 0, 24, len(indices))
    struct.pack_into("<IIIIIIII", out, desc_off, bd_off, 1, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<IIHhI", out, bd_off, 0, 0, 0, -1, 0x100)
    if tmpl:
        struct.pack_into("<4I4H", out, mat_off, shader_off, pair_off,
                         tmpl["unknown08"], param_off,
                         len(tmpl["pairs"]) // 2, len(tmpl["pairs"]) // 2,
                         tmpl["unk14"], len(tmpl["params"]))
    else:
        struct.pack_into("<4I4H", out, mat_off, shader_off, 0, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<I6f", out, mesh_off, name_off, *bbox)
    struct.pack_into("<10I", out, mesh_off + 28, b0_off, 1, 0, 0, 0, 0, 0, 0, ml_off, 1)
    struct.pack_into("<4sII", out, 0, b"WMB4", 0, 0x10307)
    struct.pack_into("<HH", out, 0x0C, 0, 0xFFFF)
    struct.pack_into("<6f", out, 0x10, *bbox)
    struct.pack_into("<18I", out, 0x28,
                     vg_off, 1, batch_off, 1, desc_off,
                     0, 0, 0, 0, 0, 0,
                     mat_off, 1, tex_off, tmpl["tex_count"] if tmpl else 0,
                     mesh_off, 1, 0)
    return bytes(out)


def build_mesh(vertices, faces, name="SCR_MESH", template_wmb=None):
    """vertices: [(x,y,z,u,v,nx,ny,nz)], faces: [(a,b,c)] in game coords."""
    vdata = bytearray()
    for x, y, z, u, v, nx, ny, nz in vertices:
        vdata += struct.pack("<3f", x, y, z)
        vdata += _half(u) + _half(v)
        vdata += struct.pack("<I", _normal_bits(nx, ny, nz))
        vdata += bytes((0, 0, 0, 0))
        vdata += struct.pack("<I", 0xFFFFFFFF)
        vdata += _half(0.0) + _half(0.0)
    indices = [i for f in faces for i in f]
    fdata = struct.pack(f"<{len(indices)}H", *indices)
    xs = [v[0] for v in vertices] or [0.0]
    ys = [v[1] for v in vertices] or [0.0]
    zs = [v[2] for v in vertices] or [0.0]
    bbox = (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))
    tmpl = read_material_template(template_wmb) if template_wmb else None

    out = bytearray(0x80)

    def put(blob, n=0x10):
        while len(out) % n:
            out.append(0)
        off = len(out)
        out.extend(blob)
        return off

    vg_off = put(bytearray(28))
    v_off = put(bytes(vdata))
    f_off = put(fdata)
    batch_off = put(bytearray(20))
    desc_off = put(bytearray(32))
    bd_off = put(bytearray(16))
    mat_off = put(bytearray(24))
    if tmpl:
        pair_off = put(struct.pack(f"<{len(tmpl['pairs'])}I", *tmpl["pairs"]))
        param_off = put(struct.pack(f"<{len(tmpl['params'])}f", *tmpl["params"]))
        tex_off = put(tmpl["tex_table"])
        shader_off = put(tmpl["shader"].encode("ascii") + b"\0", 1)
    else:
        pair_off = param_off = tex_off = 0
        shader_off = put(b"siv00_sbwfx\0", 1)
    mesh_off = put(bytearray(68))
    b0_off = put(struct.pack("<H", 0))
    ml_off = put(struct.pack("<H", 0))
    name_off = put(name.encode("ascii") + b"\0", 1)

    struct.pack_into("<7I", out, vg_off, v_off, 0, 0, 0, len(vertices), f_off, len(indices))
    struct.pack_into("<IiiII", out, batch_off, 0, 0, 0, len(vertices), len(indices))
    struct.pack_into("<IIIIIIII", out, desc_off, bd_off, 1, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<IIHhI", out, bd_off, 0, 0, 0, -1, 0x100)
    if tmpl:
        struct.pack_into("<4I4H", out, mat_off, shader_off, pair_off,
                         tmpl["unknown08"], param_off,
                         len(tmpl["pairs"]) // 2, len(tmpl["pairs"]) // 2,
                         tmpl["unk14"], len(tmpl["params"]))
    else:
        struct.pack_into("<4I4H", out, mat_off, shader_off, 0, 0, 0, 0, 0, 0, 0)
    struct.pack_into("<I6f", out, mesh_off, name_off, *bbox)
    struct.pack_into("<10I", out, mesh_off + 28, b0_off, 1, 0, 0, 0, 0, 0, 0, ml_off, 1)
    struct.pack_into("<4sII", out, 0, b"WMB4", 0, 0x10307)
    struct.pack_into("<HH", out, 0x0C, 0, 0xFFFF)
    struct.pack_into("<6f", out, 0x10, *bbox)
    struct.pack_into("<18I", out, 0x28,
                     vg_off, 1, batch_off, 1, desc_off,
                     0, 0, 0, 0, 0, 0,
                     mat_off, 1, tex_off, tmpl["tex_count"] if tmpl else 0,
                     mesh_off, 1, 0)
    return bytes(out)


if __name__ == "__main__":
    import sys
    from pathlib import Path
    data = build_box(template_wmb=sys.argv[2] if len(sys.argv) > 2 else None)
    Path(sys.argv[1]).write_bytes(data)
    print(f"wrote {sys.argv[1]}: {len(data)} bytes")
