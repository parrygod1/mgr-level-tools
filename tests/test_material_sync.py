#!/usr/bin/env python3
"""Offline tests for material sync helpers (importers, no live Blender needed).

Covers: diffuse slot-0 binding selection, primary (LOD0) group choice, exact
.wtp DDS splitting, multi-bank hash resolution (r301 materials whose diffuse
lives in r300's bank), and the prop binding decision for bm0250/bm0251.

Run: python -X utf8 reversing/addon/tests/test_material_sync.py
"""
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "level-structure"
ADDON = ROOT.parent / "addon"
WORK = ROOT / "work"


def install_bpy_stub():
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _test_support import install_bpy_stub as _install
    return _install()


def main():
    install_bpy_stub()
    sys.path.insert(0, str(ADDON))
    sys.path.insert(0, str(ROOT / "tools"))
    sys.path.insert(0, str(ROOT.parent / "general/tools"))
    from mgr_level_editor import importer, props, wmb, markers, collision, areas, phase  # noqa: E402
    from extract_cpk_file import parse_inner_dat  # noqa: E402
    from parse_scr import parse_scr  # noqa: E402

    # EnemySet groups: 3 ambient GROUP_00, 5 requested GROUP_01 wave soldiers
    enemies = phase.read_enemies((WORK / "editor/phase_edited/pe01_EnemySet.bxm").read_bytes())
    assert len(enemies) == 8, len(enemies)
    assert sum(1 for e in enemies if e["group_index"] == 0) == 3
    assert sum(1 for e in enemies if e["group_index"] == 1) == 5
    assert {e["corps"] for e in enemies} == {0}
    print("enemy groups ok")

    # psca area preview: 15 volumes, custom trigger area 14 is a 51.3 x 5 m band
    psca_vols = areas.read_areas((WORK / "editor/phase_edited/pe01_psca.bxm").read_bytes())
    assert len(psca_vols) == 15, len(psca_vols)
    a14 = next(a for a in psca_vols if a["id"] == 14)
    assert a14["trans"] == [0.355507, 11.9026, 13.0], a14["trans"]
    corners = areas.area_corners(a14)
    xs = [p[0] for p in corners]
    ys = [p[1] for p in corners]
    zs = [p[2] for p in corners]
    assert abs(min(xs) - -25.2945) < 0.01 and abs(max(xs) - 26.0055) < 0.01, (min(xs), max(xs))
    assert abs(min(ys) - -15.5) < 0.01 and abs(max(ys) - -10.5) < 0.01, (min(ys), max(ys))
    assert abs(min(zs) - -0.0974) < 0.01 and abs(max(zs) - 23.9026) < 0.01, (min(zs), max(zs))
    print("area volumes ok")

    # collision style: boxes/hulls/direct keep distinct solid colors
    assert set(collision.COLLISION_STYLES) == {"hull", "box", "direct"}
    assert collision.kind_for(False, "hkpBoxShape") == "box"
    assert collision.kind_for(True, "hkpBoxShape") == "direct"
    assert collision.kind_for(False, "hkpConvexShape") == "hull"
    assert len({tuple(v["color"][:3]) for v in collision.COLLISION_STYLES.values()}) == 3
    print("collision palette ok")

    # marker palette: four distinct, non-grey identity colors
    assert set(markers.MARKER_STYLES) == {"enemy", "enemy_wave", "spawn", "trigger"}
    palette = {k: tuple(v["color"]) for k, v in markers.MARKER_STYLES.items()}
    assert len({c[:3] for c in palette.values()}) == 4, palette
    for kind, color in palette.items():
        assert len(color) == 4 and color[3] == 1.0, (kind, color)
        assert max(color[:3]) >= 0.9, (kind, color)
    print("marker palette ok")

    # diffuse_binding: slot 0 only, regardless of pair order
    tex = [{"flags": 7, "id": str(0x69E5767A)},
           {"flags": 99, "id": str(0x31184D4B)},
           {"flags": 1, "id": str(0x1CDFC018)}]
    mt = {"textures": [1, 1, 0, 0, 7, 2]}
    assert wmb.diffuse_binding(mt, tex) == (7, 0x69E5767A, 0)
    assert wmb.diffuse_binding({"textures": [1, 1]}, tex) is None
    assert wmb.diffuse_binding({"textures": [0, 9]}, tex) == (0, None, 9)
    print("diffuse_binding ok")

    # primary_group: first non-empty
    assert wmb.primary_group([[], [1, 2], [3]]) == [1, 2]
    assert wmb.primary_group([[], []]) == []
    print("primary_group ok")

    # .wtp splitting by exact DDS sizes: bm0250 must yield 7 chunks
    raw = (ADDON / "catalog/props/bm/bm0250.dtt").read_bytes()
    entry = next(e for e in parse_inner_dat(raw) if e["name"].endswith(".wtp"))
    blob = raw[entry["offset"]:entry["offset"] + entry["size"]]
    chunks = props._dds_chunks(blob)
    print("wtp chunks:", [len(c) for c in chunks])
    assert len(chunks) == 7, len(chunks)
    assert all(c[:4] == b"DDS " for c in chunks)

    # bm0250 diffuse decisions under the .wtp rank rule: chunks follow table
    # order restricted to non-0x63 entries, so every slot-0 diffuse resolves.
    def load_prop_wmb(name):
        data = (ADDON / f"catalog/props/{name[:2].lower()}/{name}.dat").read_bytes()
        e = parse_inner_dat(data)[0]
        return wmb.parse_wmb(data[e["offset"]:e["offset"] + e["size"]])

    w = load_prop_wmb("bm0250")
    ranks = props._local_rank_map(w["textures"], chunks, "bm0250")
    decisions = []
    for mt in w["materials"]:
        b = wmb.diffuse_binding(mt, w["textures"])
        decisions.append(ranks.get(b[2]) if b else None)
    print("bm0250 diffuse chunk ranks:", decisions)
    assert decisions == [0, 1, 4, 5, 3], decisions
    assert all(d is not None and d < len(chunks) for d in decisions)
    assert wmb.primary_group(w["batch_data"]) == w["batch_data"][0]
    assert len(w["batch_data"][0]) == 8
    assert props.variant_batches(w) == {1, 3, 5, 6}, props.variant_batches(w)

    car = load_prop_wmb("bm017B")
    assert props.variant_batches(car) == {4, 7}, props.variant_batches(car)
    print("variant_batches ok (bm0250 bridge break, bm017B destroyed car)")

    # E44: overlapping meshes are usually parts, not variants. Only hide
    # explicit destruction, exact duplicates, damaged counterparts and
    # non-primary intact alternatives.
    bm0315 = props.classify_variants(load_prop_wmb("bm0315"))["meshes"]
    assert set(bm0315) == {0} and bm0315[0]["kind"] == "destroyed", bm0315
    bm0316 = props.classify_variants(load_prop_wmb("bm0316"))["meshes"]
    assert set(bm0316) == {2} and bm0316[2]["kind"] == "destroyed", bm0316
    assert set(props.classify_variants(load_prop_wmb("bm0317"))["meshes"]) == set()
    bh00c5 = props.classify_variants(load_prop_wmb("bh00C5"))["meshes"]
    assert set(bh00c5) == {1} and bh00c5[1]["kind"] == "intact", bh00c5
    bm00ee = props.classify_variants(load_prop_wmb("bm00EE"))["meshes"]
    assert set(bm00ee) == {2, 3} and all(v["kind"] == "duplicate" for v in bm00ee.values()), bm00ee
    print("variant classifier ok (parts kept, destroyed/duplicate hidden)")

    # multi-bank resolution: roadkinkei2 diffuse hashes live in r300 bank
    banks = importer._collect_banks(str(WORK / "rooms/r301.dtt/r301scr.wtb"))
    print("banks:", [(p["count"]) for _d, p in banks])
    assert len(banks) >= 2, banks
    for h in (0x4D51007C, 0x6A546367, 0x721D4267, 0x7DB12F06):
        data, entry = importer._find_entry(banks, h)
        assert entry is not None, f"hash {h:08X} not resolved"
    print("multi-bank resolution ok")

    # roadkinkei2-12 (material 12) now resolves its diffuse via r300
    scr = (WORK / "rooms/clean_r301/r301.scr").read_bytes()
    models = sorted(parse_scr(scr)["models"], key=lambda m: m["data_offset"])
    m = next(x for x in models if x["name"] == "r301_road_roadkinkei2")
    nxt = [x["data_offset"] for x in models if x["data_offset"] > m["data_offset"]]
    rw = wmb.parse_wmb(scr[m["data_offset"]:(nxt[0] if nxt else len(scr))])
    mt12 = rw["materials"][12]
    b = wmb.diffuse_binding(mt12, rw["textures"])
    assert b[1] == 0x4D51007C, b
    _data, entry = importer._find_entry(banks, b[1])
    assert entry is not None
    print("roadkinkei2 mat12 diffuse resolves:", f"{b[1]:08X}")

    print("ALL OK")


main()
