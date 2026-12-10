"""Build Blender meshes from an SCR + embedded WMB4 blobs."""
import math
from pathlib import Path

import bpy

from .dat import parse_inner_dat
from .scr import parse_scr
from .wmb import diffuse_binding, parse_wmb, primary_group
from .wtb import parse_wtb, dds_bytes

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
WORK_ROOT = ROOT / "reversing/level-structure/work"
CACHE = WORK_ROOT / "editor/textures/native"


def _work_dir():
    cands = [WORK_ROOT,
             Path(__file__).resolve().parents[1] / "work"]
    for c in cands:
        if (c / "dtt").exists():
            return c
    return cands[0]


WORK_DIR = _work_dir()


def _mat(name):
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        mat.use_nodes = True
    return mat


def _load_image(wtb_data, entry, hashval):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{hashval}.dds"
    if not path.exists():
        path.write_bytes(dds_bytes(wtb_data, entry))
    img = bpy.data.images.get(path.name)
    if img is None:
        try:
            img = bpy.data.images.load(str(path))
        except Exception:
            return None
    return img


def _collect_banks(wtb_path):
    """WTB banks to resolve hashes against: primary first, then sibling banks.

    The game resolves material textures by hash across every loaded bank, and
    shipped rooms reference textures that live in neighbouring room banks
    (e.g. r301 materials using hashes from r300). Mirrors that by scanning the
    primary bank's directory and work/dtt/*.dtt for any other WTB.
    """
    banks = []

    def add(data):
        try:
            banks.append((data, parse_wtb(data)))
        except ValueError:
            pass

    primary = Path(wtb_path) if wtb_path else None
    dirs = []
    if primary is not None:
        dirs.append(primary.parent)
        if primary.exists():
            raw = primary.read_bytes()
            if raw[:4] == b"WTB\0":
                add(raw)
            else:
                try:
                    entries = parse_inner_dat(raw)
                except ValueError:
                    entries = []
                for e in entries:
                    blob = raw[e["offset"]:e["offset"] + e["size"]]
                    if blob[:4] == b"WTB\0":
                        add(blob)
    extra_dir = WORK_DIR / "dtt"
    if extra_dir not in dirs:
        dirs.append(extra_dir)
    seen = {primary.resolve()} if primary is not None and primary.exists() else set()
    for d in dirs:
        if not d.exists():
            continue
        for f in sorted(d.glob("*.dtt")):
            if f.resolve() in seen:
                continue
            seen.add(f.resolve())
            raw = f.read_bytes()
            try:
                entries = parse_inner_dat(raw)
            except ValueError:
                continue
            for e in entries:
                blob = raw[e["offset"]:e["offset"] + e["size"]]
                if blob[:4] == b"WTB\0":
                    add(blob)
    return banks


def _find_entry(banks, hashval):
    for data, parsed in banks:
        entry = parsed["textures"].get(hashval & 0xFFFFFFFF)
        if entry is not None:
            return data, entry
    return None, None


def _stamp_material_props(mat, mat_info, binding):
    """Record the game material on the Blender material for round-trip sync."""
    mat["mgr_shader"] = mat_info["name"]
    if binding is not None:
        _flags, hashval, _ti = binding
        if hashval is not None:
            mat["mgr_tex_hash"] = hashval
            mat["mgr_flags"] = int(binding[0])
    params = mat_info.get("params") or []
    if len(params) >= 4:
        mat["mgr_tint"] = [float(v) for v in params[:4]]
    if len(params) > 4:
        mat["mgr_emissive"] = float(params[4])
    try:
        mat.use_backface_culling = True
    except Exception:
        pass


def _textured_material(name, banks, mat_info, tex_array):
    mat = _mat(name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.7
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    # Bind only the diffuse (slot 0) pair. Binding the first pair that happens
    # to resolve picks up detail/mask maps when the diffuse lives in a bank
    # that was not loaded, which is how wrong textures appear in the viewport.
    binding = diffuse_binding(mat_info, tex_array)
    _stamp_material_props(mat, mat_info, binding)
    if binding is not None and binding[1] is not None:
        hashval = binding[1] & 0xFFFFFFFF
        data, entry = _find_entry(banks, hashval)
        if entry is not None:
            img = _load_image(data, entry, hashval)
            if img is not None:
                tex = nt.nodes.new("ShaderNodeTexImage")
                tex.image = img
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    return mat


def import_room(filepath, collection_name="MGR_Level", wtb_path=None):
    data = open(filepath, "rb").read()
    scr = parse_scr(data)
    models = scr["models"]

    banks = _collect_banks(wtb_path) if wtb_path else []
    wtb = banks[0][1] if banks else None

    coll = bpy.data.collections.new(collection_name)
    bpy.context.scene.collection.children.link(coll)

    created = 0
    for i, m in enumerate(models):
        start = m["data_offset"]
        end = models[i + 1]["data_offset"] if i + 1 < len(models) else len(data)
        try:
            wmb = parse_wmb(data[start:end])
        except ValueError:
            continue
        mcoll = bpy.data.collections.new(m["name"])
        coll.children.link(mcoll)

        mats = []
        for k, minfo in enumerate(wmb["materials"]):
            name = f'{m["name"]}_{k}_{minfo["name"]}'
            mats.append(_textured_material(name, banks, minfo, wmb["textures"]))

        px, py, pz = m["pos"]
        rx, ry, rz = m["rot"]
        sx, sy, sz = m["scale"]
        # Only the primary (LOD 0) batch group; later groups are LOD copies
        # of the same meshes and would overlap in the viewport.
        for bd in primary_group(wmb["batch_data"]):
                bidx = bd["batch"]
                if bidx >= len(wmb["batches"]):
                    continue
                batch = wmb["batches"][bidx]
                vg = wmb["groups"][batch["vg"]]
                vs, nv = batch["vertex_start"], batch["num_vertexes"]
                istart, ni = batch["index_start"], batch["num_indexes"]
                if nv <= 0 or ni < 3:
                    continue
                raw = vg["faces"][istart:istart + ni]
                used = sorted(set(raw))
                remap = {v: i for i, v in enumerate(used)}
                positions = [vg["positions"][vs + i] for i in used]
                uvs = [vg["uvs"][vs + i] for i in used]
                faces = [(remap[raw[j + 2]], remap[raw[j + 1]], remap[raw[j]])
                         for j in range(0, len(raw) - 2, 3)]

                mesh_name = wmb["meshes"][bd["mesh"]]["name"] if bd["mesh"] < len(wmb["meshes"]) else m["name"]
                me = bpy.data.meshes.new(f'{m["name"]}-{bidx}-{bd["mesh"]}')
                me.from_pydata(positions, [], faces)
                me.update()
                uv = me.uv_layers.new(name="UVMap")
                for poly in me.polygons:
                    for li in poly.loop_indices:
                        vi = me.loops[li].vertex_index
                        # Game UVs are V-down (DirectX); Blender is V-up.
                        u, v = uvs[vi] if vi < len(uvs) else (0.0, 0.0)
                        uv.data[li].uv = (u, 1.0 - v)

                ob = bpy.data.objects.new(f'{m["name"]}-{bidx}-{bd["mesh"]}', me)
                mcoll.objects.link(ob)
                ob.location = (px, -pz, py)
                ob.rotation_euler = (math.radians(90) + rx, rz, ry)
                ob.scale = (sx, sz, sy)
                ob["mgr_model"] = m["name"]
                ob["mgr_batch"] = bidx
                ob["mgr_indices"] = used
                ob["VertexIndexStart"] = vs
                ob["VertexIndexCount"] = nv

                if bd["material"] < len(mats):
                    me.materials.append(mats[bd["material"]])
                created += 1
    return {"models": len(models), "objects": created,
            "textures": wtb["count"] if wtb else 0}
