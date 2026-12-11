"""LY2 prop mesh importer."""
import math
import struct
from pathlib import Path

import bpy

from .dat import parse_inner_dat
from .importer import CACHE
from .ly2 import parse_ly2
from .wmb import diffuse_binding, parse_wmb, primary_group
from . import project


def _dds_total_size(blob, start):
    """Exact DDS file size from its header, or None if not a DXT header."""
    if start + 128 > len(blob):
        return None
    height, width = struct.unpack_from("<II", blob, start + 0x0C)
    mips = struct.unpack_from("<I", blob, start + 0x1C)[0]
    fourcc = blob[start + 0x54:start + 0x58]
    if not width or not height or fourcc not in (b"DXT1", b"DXT3", b"DXT5"):
        return None
    block = 8 if fourcc == b"DXT1" else 16
    total = 128
    for m in range(max(1, mips)):
        mw, mh = max(1, width >> m), max(1, height >> m)
        total += ((mw + 3) // 4) * ((mh + 3) // 4) * block
    return total


def _dds_chunks(blob):
    """Split a .wtp blob into DDS files by walking headers (exact sizes)."""
    chunks = []
    pos = 0
    while pos < len(blob):
        start = blob.find(b"DDS ", pos)
        if start < 0:
            break
        size = _dds_total_size(blob, start)
        if size is None:
            nxt = blob.find(b"DDS ", start + 4)
            end = nxt if nxt >= 0 else len(blob)
            chunks.append(blob[start:end])
            pos = end
            continue
        chunks.append(blob[start:start + size])
        pos = start + size
    return chunks


_BRIDGE_FLAGS = (0x7, 0x1, 0x7, 0x7, 0x0, 0x4)
_BRIDGE_CHUNK_ORDER = (0, 2, 1, 4, 5, 3)


def _local_rank_map(textures, chunks=None, name=""):
    """Tex-table index -> .wtp chunk rank for local (non-0x63) entries.

    Most props store chunks in tex-table order. The bridge family has one
    extra chunk and a different, verified order (E45): stone walkway, curb,
    railing atlas, glass/cubemap, asphalt, debris map.
    """
    local = [(i, t) for i, t in enumerate(textures) if t["flags"] != 0x63]
    if (chunks and len(chunks) == 7 and len(local) == 6
            and tuple(int(t["flags"]) for _, t in local) == _BRIDGE_FLAGS):
        return {local[j][0]: _BRIDGE_CHUNK_ORDER[j] for j in range(6)}
    return {i: rank for rank, (i, _t) in enumerate(local)}


def _mesh_bbox(wmb, items, mesh_idx):
    pts = []
    for bd in items:
        if bd["mesh"] != mesh_idx:
            continue
        bch = wmb["batches"][bd["batch"]]
        vg = wmb["groups"][bch["vg"]]
        pts.extend(vg["positions"][bch["vertex_start"]:
                                    bch["vertex_start"] + bch["num_vertexes"]])
    if not pts:
        return None, 0
    mins = [min(p[i] for p in pts) for i in range(3)]
    maxs = [max(p[i] for p in pts) for i in range(3)]
    return (mins, maxs), len(pts)


def _overlap_ratio(a, b):
    if a is None or b is None:
        return 0.0
    inter = va = vb = 1.0
    for i in range(3):
        inter *= max(0.0, min(a[1][i], b[1][i]) - max(a[0][i], b[0][i]))
        va *= (a[1][i] - a[0][i])
        vb *= (b[1][i] - b[0][i])
    return inter / max(1e-9, min(va, vb))


def _mesh_profile(wmb, items, mesh_idx):
    """Geometry + material signature used to tell parts from variants."""
    bbox, nv = _mesh_bbox(wmb, items, mesh_idx)
    if bbox is None:
        return None
    dims = tuple(bbox[1][i] - bbox[0][i] for i in range(3))
    center = tuple((bbox[0][i] + bbox[1][i]) / 2 for i in range(3))
    shaders = set()
    hashes = set()
    batches = []
    for bd in items:
        if bd["mesh"] != mesh_idx:
            continue
        batches.append(bd["batch"])
        mt = wmb["materials"][bd["material"]]
        shaders.add(mt["name"])
        for j in range(0, len(mt["textures"]) - 1, 2):
            ti = mt["textures"][j + 1]
            if 0 <= ti < len(wmb["textures"]):
                hashes.add(int(wmb["textures"][ti]["id"]))
    return {"verts": nv, "bbox": bbox, "dims": dims, "center": center,
            "shaders": shaders, "hashes": hashes, "batches": batches}


def _relative_delta(a, b):
    return abs(a - b) / max(1e-9, abs(a), abs(b))


def _center_distance(a, b):
    return sum((a[i] - b[i]) ** 2 for i in range(3)) ** 0.5


def _same_model(a, b):
    """Exact duplicate mesh (some props ship the same body twice)."""
    if a["verts"] != b["verts"]:
        return False
    if a["shaders"] != b["shaders"] or a["hashes"] != b["hashes"]:
        return False
    if any(_relative_delta(a["dims"][i], b["dims"][i]) > 0.08 for i in range(3)):
        return False
    scale = max(max(a["dims"]), 1e-6)
    return _center_distance(a["center"], b["center"]) <= 0.05 * scale


def _pair_candidates(a, b, max_verts):
    """Two full-body alternates occupying the same volume."""
    if a is None or b is None:
        return False
    if min(a["verts"], b["verts"]) < 0.4 * max_verts:
        return False
    if _overlap_ratio(a["bbox"], b["bbox"]) < 0.90:
        return False
    if any(_relative_delta(a["dims"][i], b["dims"][i]) > 0.35 for i in range(3)):
        return False
    return min(a["verts"], b["verts"]) / max(1, max(a["verts"], b["verts"])) >= 0.40


def _has_damage_shader(profile):
    """Destroyed bodies carry the dirt/burn shader pair (E44)."""
    return any(name.startswith(("siv20_sxmex", "siv20_sxmfx"))
               for name in profile["shaders"])


def classify_variants(wmb):
    """Classify meshes as visible parts vs hidden prop variants.

    E44: overlapping meshes are usually complementary parts (wheels, glass,
    canopy, trim), not variants. Only hide:
      - explicit destruction meshes (break/debris/-soff names),
      - exact duplicate models,
      - damaged body counterparts (damage shader vs clean body of same size),
      - non-primary intact alternatives of a whole object.
    """
    items = primary_group(wmb["batch_data"])
    profiles = {mi: _mesh_profile(wmb, items, mi)
                for mi in range(len(wmb["meshes"]))}
    profiles = {mi: p for mi, p in profiles.items() if p is not None}
    max_verts = max((p["verts"] for p in profiles.values()), default=0)
    hidden = {}

    for mi, mesh in enumerate(wmb["meshes"]):
        name = mesh["name"].lower()
        if mi in profiles and any(marker in name for marker in
                                  ("break", "_deb", "debris", "-soff")):
            hidden[mi] = {"kind": "destroyed", "group": mi}

    # Exact duplicates: keep the first, hide the later copy.
    for i in sorted(profiles):
        if i in hidden:
            continue
        for j in sorted(profiles):
            if j <= i or j in hidden:
                continue
            if _same_model(profiles[i], profiles[j]):
                hidden[j] = {"kind": "duplicate", "group": i}

    # Damaged vs clean body counterparts.
    for i in sorted(profiles):
        if i in hidden:
            continue
        for j in sorted(profiles):
            if j <= i or j in hidden:
                continue
            if not _pair_candidates(profiles[i], profiles[j], max_verts):
                continue
            di = _has_damage_shader(profiles[i])
            dj = _has_damage_shader(profiles[j])
            if di != dj:
                bad, good = (i, j) if di else (j, i)
                hidden[bad] = {"kind": "destroyed", "group": good}
                break

    # Intact alternatives of a whole object (e.g. two bin/barrel models).
    for i in sorted(profiles):
        if i in hidden:
            continue
        for j in sorted(profiles):
            if j <= i or j in hidden:
                continue
            if not _pair_candidates(profiles[i], profiles[j], max_verts):
                continue
            if _has_damage_shader(profiles[i]) or _has_damage_shader(profiles[j]):
                continue
            if (profiles[i]["hashes"] == profiles[j]["hashes"]
                    and profiles[i]["shaders"] == profiles[j]["shaders"]):
                continue
            hidden[j] = {"kind": "intact", "group": i}

    hidden_batches = set()
    for mi in hidden:
        hidden_batches.update(profiles[mi]["batches"])
    return {"meshes": hidden, "hidden_batches": hidden_batches}


def variant_batches(wmb):
    """Batch indices hidden by default (destroyed/duplicate/intact alt)."""
    return classify_variants(wmb)["hidden_batches"]


def _load_dds_chunks(game_dir, name, props_dir):
    cat = name[:2].lower()
    for base in (Path(game_dir) / "GameData", Path(props_dir)):
        path = base / cat / f"{name}.dtt"
        if not path.exists() or path.stat().st_size == 0:
            continue
        data = path.read_bytes()
        try:
            entries = parse_inner_dat(data)
        except ValueError:
            continue
        chunks = []
        for e in entries:
            blob = data[e["offset"]:e["offset"] + e["size"]]
            chunks.extend(_dds_chunks(blob))
        if chunks:
            return chunks
    return []


def _load_wmb(game_dir, name, props_dir):
    cat = name[:2].lower()
    candidates = [
        Path(game_dir) / "GameData" / cat / f"{name}.dat",
        Path(props_dir) / cat / f"{name}.dat",
        Path(game_dir) / "GameData" / cat / f"{name}.dtt",
        Path(props_dir) / cat / f"{name}.dtt",
    ]
    for path in candidates:
        if not path.exists() or path.stat().st_size == 0:
            continue
        data = path.read_bytes()
        try:
            entries = parse_inner_dat(data)
        except ValueError:
            continue
        for e in entries:
            blob = data[e["offset"]:e["offset"] + e["size"]]
            try:
                return parse_wmb(blob)
            except ValueError:
                continue
    return None


def _dds_image(name, index, blob):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{name}_{index}.dds"
    if not path.exists():
        path.write_bytes(blob)
    img = bpy.data.images.get(path.name)
    if img is None:
        try:
            img = bpy.data.images.load(str(path))
        except Exception:
            return None
    return img


def _load_cached_hash(hashval):
    """Image previously extracted from a WTB bank under its hash name."""
    path = CACHE / f"{hashval & 0xFFFFFFFF}.dds"
    if not path.exists():
        return None
    img = bpy.data.images.get(path.name)
    if img is None:
        try:
            img = bpy.data.images.load(str(path))
        except Exception:
            return None
    return img


def _prop_material(name, index, mt, chunks, textures):
    mat = bpy.data.materials.get(f"{name}_{index}")
    if mat is None:
        mat = bpy.data.materials.new(f"{name}_{index}")
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.7
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    # Record the game material for round-trip sync, then bind only the
    # diffuse (slot 0) texture. Prop .wtp storage is positional: chunks follow
    # tex-table order restricted to non-0x63 (local) entries, so resolve the
    # diffuse through that rank map; shared entries fall back to hash banks.
    mat["mgr_shader"] = mt["name"]
    params = mt.get("params") or []
    if len(params) >= 4:
        mat["mgr_tint"] = [float(v) for v in params[:4]]
    if len(params) > 4:
        mat["mgr_emissive"] = float(params[4])
    try:
        mat.use_backface_culling = True
    except Exception:
        pass

    binding = diffuse_binding(mt, textures)
    img = None
    if binding is not None:
        flags, hashval, tidx = binding
        if hashval is not None:
            mat["mgr_tex_hash"] = hashval
            mat["mgr_flags"] = int(flags)
        rank = (_local_rank_map(textures, chunks, name).get(tidx)
                if tidx is not None else None)
        if rank is not None and 0 <= rank < len(chunks):
            img = _dds_image(f"{name}_t{tidx}", rank, chunks[rank])
            if img is not None and hashval is not None:
                # Populate/refresh the hash cache so sibling props sharing
                # this texture (whose own .dtt may be empty) borrow the
                # correctly ordered chunk (E45).
                cache_path = CACHE / f"{hashval & 0xFFFFFFFF}.dds"
                CACHE.mkdir(parents=True, exist_ok=True)
                cache_path.write_bytes(chunks[rank])
        if img is None and hashval is not None:
            img = _load_cached_hash(hashval)
    if img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = img
        nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        # Transparent shaders (glass, decals) carry their cutout/tint in the
        # texture alpha. Without this the HIGHWAY decal atlas renders as an
        # opaque painted window (E43).
        if str(mt.get("name", "")).startswith(
                ("siv01", "siv02", "siv21", "siv22", "siv23")):
            nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"])
            try:
                mat.surface_render_method = 'BLENDED'
            except Exception:
                pass
            mat.use_backface_culling = False
    return mat


def _build_meshes(wmb, name, chunks=None):
    mats = []
    for i, mt in enumerate(wmb["materials"]):
        mats.append(_prop_material(name, i, mt, chunks or [], wmb["textures"]))

    built = []
    variants = classify_variants(wmb)["meshes"]
    # Only the primary (LOD 0) batch group; later groups are LOD copies.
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
            me = bpy.data.meshes.new(f"{name}-{bidx}")
            me.from_pydata(positions, [], faces)
            me.update()
            uv = me.uv_layers.new(name="UVMap")
            # Game UVs are V-down (DirectX); Blender is V-up. This applies to
            # every prop shader, including siv23 glass/decal atlases: the
            # decals are laid out for this V-flip and a rotation or U-flip
            # smears HIGHWAY text across the hood and windows (E43).
            for poly in me.polygons:
                for li in poly.loop_indices:
                    vi = me.loops[li].vertex_index
                    u, v = uvs[vi] if vi < len(uvs) else (0.0, 0.0)
                    uv.data[li].uv = (u, 1.0 - v)
            if bd["material"] < len(mats):
                me.materials.append(mats[bd["material"]])
            mesh_name = (wmb["meshes"][bd["mesh"]]["name"]
                         if bd["mesh"] < len(wmb["meshes"]) else "")
            built.append((me, bidx, mesh_name, variants.get(bd["mesh"])))
    return built


def hide_variant_viewport(ob, hidden=True):
    """Hide a variant with the eye icon (viewport-only), never the monitor icon.

    Monitor hiding (``hide_viewport``) disables the object and cannot be undone
    with H/Alt+H, which made the hidden prop children impossible to reveal from
    the viewport. The eye-icon state can always be toggled by the user.
    """
    if ob.hide_viewport:
        ob.hide_viewport = False
    try:
        ob.hide_set(bool(hidden))
    except RuntimeError:
        # Object is not in the active view layer; nothing viewport-toggleable
        # exists to configure.
        pass


def import_props(ly2_path, game_dir, props_dir, collection_name="MGR_Props",
                 project_path=None):
    data = Path(ly2_path).read_bytes()
    ly2 = parse_ly2(data)
    coll = bpy.data.collections.get(collection_name)
    if coll is None:
        coll = bpy.data.collections.new(collection_name)
        bpy.context.scene.collection.children.link(coll)

    manifest = None
    if project_path is not None:
        manifest = project.load(project_path)
        # This import rebuilds the scene from a build, so old bindings are no
        # longer present; otherwise a later check sees duplicate claims.
        for record in manifest["objects"].values():
            if record.get("kind") == "prop":
                record["present"] = False

    cache = {}
    objects = 0
    missing = 0
    for group in ly2["groups"]:
        name = group["name"]
        meshes = cache.get(name)
        if meshes is None:
            wmb = _load_wmb(game_dir, name, props_dir)
            chunks = _load_dds_chunks(game_dir, name, props_dir) if wmb else []
            meshes = _build_meshes(wmb, name, chunks) if wmb else []
            cache[name] = meshes
            if not meshes:
                missing += 1
        for inst in group["instances"]:
            ident = None
            if manifest is not None:
                ident = project.mint(manifest, "prop")
                project.bind(manifest, ident,
                             {"kind": "prop", "group": name,
                              "instance": inst["index"], "present": True})
            if not meshes:
                ob = bpy.data.objects.new(f"{name}_{inst['index']}", None)
                ob.empty_display_size = 1.0
                coll.objects.link(ob)
                ob["mgr_prop"] = name
                ob["mgr_instance"] = inst["index"]
                if ident:
                    ob["mgr_id"] = ident
                ob.hide_select = False
                objects += 1
                continue
            px, py, pz = inst["pos"]
            sx, sy, sz = inst["scale"]
            for mi, (me, bidx, mesh_name, vmeta) in enumerate(meshes):
                ob = bpy.data.objects.new(f"{name}_{inst['index']}_{mi}", me)
                coll.objects.link(ob)
                ob.location = (px, -pz, py)
                ob.rotation_euler = (math.radians(90), 0, inst["rot"])
                ob.scale = (sx, sz, sy)
                ob["mgr_prop"] = name
                ob["mgr_instance"] = inst["index"]
                ob["mgr_batch"] = bidx
                ob["mgr_meshname"] = mesh_name
                if ident:
                    ob["mgr_id"] = ident
                if vmeta:
                    # Hidden by default: destroyed, duplicate or alternate
                    # intact model. Parts (wheels/glass/canopy) stay visible.
                    ob["mgr_variant"] = True
                    ob["mgr_variant_kind"] = vmeta["kind"]
                    ob["mgr_variant_group"] = str(vmeta["group"])
                    # Viewport-only hide so H/Alt+H and the Outliner eye icon
                    # can reveal it at any time. Hide_render stays off: the
                    # user asked for viewport visibility only.
                    ob.hide_render = False
                    hide_variant_viewport(ob, True)
                ob.hide_select = False
                objects += 1
    if manifest is not None:
        project.save(project_path, manifest)
    return {"groups": ly2["group_count"], "objects": objects,
            "missing": missing}
