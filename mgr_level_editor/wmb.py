"""Minimal static-mesh WMB4 parser (geometry, batches, materials, textures)."""
import struct

STRIDES = {0x10337: 32, 0x10137: 32, 0x00337: 32, 0x00137: 32,
           0x10307: 32, 0x10107: 28, 0x00107: 24}


def _cstr(data, off):
    end = data.find(b"\0", off)
    if end < 0:
        end = len(data)
    return data[off:end].decode("ascii", "replace")


def _halfs(data, off):
    return struct.unpack_from("<2e", data, off)


def parse_wmb(data: bytes):
    if data[:4] != b"WMB4":
        raise ValueError("not a WMB4 blob")
    version, vfmt = struct.unpack_from("<II", data, 4)
    fields = struct.unpack_from("<18I", data, 0x28)
    (vg_ptr, vg_count, batch_ptr, batch_count, desc_ptr,
     bone_ptr, bone_count, trans_ptr, trans_size,
     boneset_ptr, boneset_count, mat_ptr, mat_count,
     tex_ptr, tex_count, mesh_ptr, mesh_count, unknown_ptr) = fields

    stride = STRIDES.get(vfmt)
    if stride is None:
        raise ValueError(f"unsupported vertex format 0x{vfmt:X}")

    groups = []
    for i in range(vg_count):
        vp, ep, up, uc, vc, fp, fc = struct.unpack_from("<7I", data, vg_ptr + i * 28)
        positions = []
        uvs = []
        for v in range(vc):
            off = vp + v * stride
            positions.append(struct.unpack_from("<3f", data, off))
            uvs.append(_halfs(data, off + 12))
        faces = list(struct.unpack_from(f"<{fc}H", data, fp)) if fc else []
        groups.append({"positions": positions, "uvs": uvs, "faces": faces,
                       "vertex_ptr": vp, "face_ptr": fp, "vertex_count": vc})

    batches = []
    for i in range(batch_count):
        vg, vs, istart, nv, ni = struct.unpack_from("<IiiII", data, batch_ptr + i * 20)
        batches.append({"vg": vg, "vertex_start": vs, "index_start": istart,
                        "num_vertexes": nv, "num_indexes": ni})

    batch_data = []
    if desc_ptr:
        for g in range(4):
            p, c = struct.unpack_from("<II", data, desc_ptr + g * 8)
            items = []
            for j in range(c):
                bi, mi, mati, boneset, unk = struct.unpack_from("<IIHhI", data, p + j * 16)
                items.append({"batch": bi, "mesh": mi, "material": mati,
                              "boneset": boneset})
            batch_data.append(items)

    materials = []
    for i in range(mat_count):
        shader_ptr, textures_ptr, unk08, params_ptr, tcount, ttrue, unk14, pcount = \
            struct.unpack_from("<4I4H", data, mat_ptr + i * 24)
        materials.append({
            "name": _cstr(data, shader_ptr),
            "textures": list(struct.unpack_from(f"<{ttrue * 2}I", data, textures_ptr))
            if textures_ptr and ttrue else [],
            "params": list(struct.unpack_from(f"<{pcount}f", data, params_ptr))
            if params_ptr and pcount else [],
        })

    textures = []
    for i in range(tex_count):
        flags, tid = struct.unpack_from("<II", data, tex_ptr + i * 8)
        textures.append({"flags": flags, "id": str(tid)})

    meshes = []
    for i in range(mesh_count):
        off = mesh_ptr + i * 68
        name_ptr = struct.unpack_from("<I", data, off)[0]
        bbox = struct.unpack_from("<6f", data, off + 4)
        bp0, bc0, bp1, bc1, bp2, bc2, bp3, bc3, mp, mc = \
            struct.unpack_from("<10I", data, off + 28)
        batch_lists = []
        for bp, bc in ((bp0, bc0), (bp1, bc1), (bp2, bc2), (bp3, bc3)):
            batch_lists.append(list(struct.unpack_from(f"<{bc}H", data, bp)) if bc else [])
        mat_list = list(struct.unpack_from(f"<{mc}H", data, mp)) if mc else []
        meshes.append({"name": _cstr(data, name_ptr), "bbox": bbox,
                       "batch_lists": batch_lists, "materials": mat_list})

    return {"version": version, "vfmt": vfmt, "groups": groups,
            "batches": batches, "batch_data": batch_data,
            "materials": materials, "textures": textures, "meshes": meshes}


def diffuse_binding(material, textures):
    """(flags, hash, table_index) of the slot-0 texture pair, or None."""
    pairs = material.get("textures") or []
    for i in range(0, len(pairs) - 1, 2):
        if pairs[i] == 0:
            ti = pairs[i + 1]
            if 0 <= ti < len(textures):
                return (textures[ti]["flags"], int(textures[ti]["id"]), ti)
            return (0, None, ti)
    return None


def primary_group(batch_data):
    """First non-empty batch-data group (LOD 0); later groups are LOD copies."""
    for group in batch_data:
        if group:
            return group
    return []
