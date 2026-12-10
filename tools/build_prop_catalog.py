#!/usr/bin/env python3
"""Build the searchable prop catalog for the MGR level editor.

The catalog merges:
  * model rows discovered in the game's CPK archives,
  * pure-Python WMB stats from extracted DAT files,
  * the community model-name list (``names_seed.json``),
  * user name overrides (``names_user.json``),
  * r301 LY2 usage badges.

Examples:
  python -X utf8 tools/build_prop_catalog.py --extract
  python -X utf8 tools/build_prop_catalog.py --extract --sources data001
  python -X utf8 tools/build_prop_catalog.py --no-extract

The script never modifies the game or the room; it only writes under
``reversing/addon/catalog/props`` and ``reversing/addon/catalog``.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ADDON = ROOT / "reversing/addon"
WORK = ROOT / "reversing/level-structure/work"
PROPS = ADDON / "catalog/props"
OUTDIR = ADDON / "catalog"
GAME = Path("D:/Games/MGR_ModCopy")
CRI_HOME = ROOT / "reversing/custom-level/work/pydeps_cri"
CRI = CRI_HOME / "bin/cricodecs.exe"

# Standalone pure-python parser modules from the addon.
sys.path.insert(0, str(ADDON / "mgr_level_editor"))
from dat import parse_inner_dat  # noqa: E402
from ly2 import parse_ly2  # noqa: E402
from wmb import parse_wmb  # noqa: E402

# CPK priority: first hit wins.  Stage props live in data001; characters,
# enemies and weapons live in data000; the DLC archives add unique ids.
SOURCES = [
    ("data001", GAME / "GameData/data001.cpk", "stage"),
    ("data000", GAME / "GameData/data000.cpk", "base"),
    ("data107", GAME / "GameData/data107.cpk", "sam-dlc"),
    ("data108", GAME / "GameData/data108.cpk", "wolf-dlc"),
    ("data104", GAME / "GameData/data104.cpk", "grayfox-dlc"),
    ("data105", GAME / "GameData/data105.cpk", "mgs4-dlc"),
]
CATEGORIES = {"ba", "bh", "bm", "em", "pl", "wp", "it", "et"}

TAG_RULES = [
    ("vehicle", r"\b(car|truck|bus|tank|helicopter|apc|forklift|train|plane|"
                r"aircraft|tiltrotor|crane|bulldozer|subway|van|bike|motorcycle)\b"),
    ("tree", r"\b(tree|palm|branch|log|vegetation|grass)\b"),
    ("building", r"\b(building|wall|pillar|tower|dome|bridge|support|stair|"
                  r"escalator|platform|entrance|arena|roof|chimney|elevator)\b"),
    ("furniture", r"\b(chair|couch|table|shelf|cabinet|locker|bench|bed|desk)\b"),
    ("container", r"\b(container|box|crate|barrel|drum|dumpster|bag|bucket|tank)\b"),
    ("weapon", r"\b(gun|rifle|blade|sword|knife|machete|hammer|shield|"
                r"missile|rocket|grenade|baton|chainsaw|railgun|cannon|sai)\b"),
    ("character", r"\b(raiden|sam|armstrong|monsoon|mistral|sundowner|khamsin|"
                   r"wolf|cyborg|soldier|hostage|n'mani|clerk|police officer)\b"),
    ("enemy", r"\b(gekko|ray|excelsus|grad|raptor|mastiff|slider|hammerhead|"
               r"sentinel|fenrir|unmanned)\b"),
    ("prop", r"\b(vending|atm|terminal|computer|lamp|light|sign|fence|gate|"
              r"barricade|hydrant|pump|generator|poster|flag|carpet|fan|vent|"
              r"door|grate|pipe|rock|rubble|debris|watermelon|apple|coconut|"
              r"coffee|food|umbrella|trolley|cable|wire)\b"),
    ("vr", r"\bvr\b"),
    ("destruction", r"\b(broken|wrecked|destroyed|damaged|rubble|debris)\b"),
    ("empty", r"\bempty\b"),
]


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def _run(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def cri_listing(cpk: Path) -> dict[tuple[str, str, str], int]:
    """(category, stem, ext) -> CPK row index."""
    proc = _run([str(CRI), str(cpk), "--list"], env=_cri_env())
    if proc.returncode != 0:
        raise SystemExit(f"{cpk}: listing failed\n{proc.stderr[-1000:]}")
    rows = {}
    pattern = re.compile(r"^(\d+):\s+([^/]+)/(.+)\.([A-Za-z0-9]+)$")
    for line in proc.stdout.splitlines():
        m = pattern.match(line.strip())
        if not m:
            continue
        idx, cat, stem, ext = m.groups()
        cat = cat.lower()
        if cat not in CATEGORIES:
            continue
        rows.setdefault((cat, stem.lower(), ext.lower()), int(idx))
    return rows


def _cri_env():
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CRI_HOME)
    return env


def discover(selected: set[str] | None = None):
    """Return ordered entries keyed by lower model id, first source wins."""
    entries = {}
    source_rows = {}
    for source, cpk, kind in SOURCES:
        if selected and source not in selected:
            continue
        if not cpk.exists():
            print(f"  [{source}] missing {cpk}")
            continue
        print(f"  [{source}] listing {cpk.name} ...", end="", flush=True)
        rows = cri_listing(cpk)
        source_rows[source] = {"cpk": str(cpk), "kind": kind,
                               "rows": len(rows)}
        print(f" {len(rows)} model rows")
        # Build (cat, stem) groups.
        by_model = {}
        for (cat, stem, ext), idx in rows.items():
            by_model.setdefault((cat, stem), {})[ext] = idx
        for (cat, stem), exts in by_model.items():
            if "dat" not in exts:
                continue
            # Most CPK rows already carry their category prefix (bm017B,
            # pl0100).  Only add it when a row is unprefixed.
            ident = stem if stem.lower().startswith(cat) else f"{cat}{stem}"
            ident_l = ident.lower()
            if ident_l in entries:
                continue
            entries[ident_l] = {
                "id": ident,
                "category": cat,
                "source": source,
                "source_kind": kind,
                "dat_index": exts["dat"],
                "dtt_index": exts.get("dtt"),
            }
    return entries, source_rows


def extract(entries, selected: set[str] | None = None):
    """Extract missing DAT/DTT files, batched by source CPK."""
    by_source = {}
    for entry in entries.values():
        if selected and entry["source"] not in selected:
            continue
        by_source.setdefault(entry["source"], []).append(entry)
    total = 0
    for source, cpk, _kind in SOURCES:
        group = by_source.get(source)
        if not group:
            continue
        pending = []
        for entry in group:
            cat = entry["category"]
            for ext in ("dat", "dtt"):
                idx = entry.get(f"{ext}_index")
                if idx is None:
                    continue
                dst = PROPS / cat / f"{entry['id']}.{ext}"
                if dst.exists() and dst.stat().st_size:
                    continue
                pending.append((idx, dst, ext))
        if not pending:
            continue
        print(f"  [{source}] extracting {len(pending)} files ...")
        with tempfile.TemporaryDirectory(prefix="mgr_catalog_") as td:
            tmp = Path(td)
            for start in range(0, len(pending), 80):
                batch = pending[start:start + 80]
                cmd = [str(CRI), str(cpk)]
                for idx, _dst, _ext in batch:
                    cmd += ["--index", str(idx)]
                cmd += ["--raw", "-o", str(tmp / "?e")]
                proc = _run(cmd, env=_cri_env())
                if proc.returncode != 0:
                    raise SystemExit(f"{source}: extraction failed\n"
                                     f"{proc.stderr[-1000:]}")
                for _idx, dst, _ext in batch:
                    src = tmp / dst.name
                    if not src.exists():
                        # cricodecs may lower-case/keep original case; scan.
                        matches = [p for p in tmp.iterdir()
                                   if p.name.lower() == dst.name.lower()]
                        src = matches[0] if matches else None
                    if src is None:
                        continue
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(dst))
                    total += 1
                for p in list(tmp.iterdir()):
                    if p.is_file():
                        p.unlink()
    print(f"  extracted {total} files into {PROPS}")
    return total


def wmb_stats(dat_path: Path):
    """Return status/stats for one model DAT."""
    if not dat_path.exists():
        return {"status": "missing", "note": "DAT not extracted"}
    try:
        data = dat_path.read_bytes()
        inner = parse_inner_dat(data)
    except Exception as exc:
        return {"status": "bad-dat", "note": str(exc)[:200]}
    best = None
    for item in inner:
        blob = data[item["offset"]:item["offset"] + item["size"]]
        if blob[:4] != b"WMB4":
            continue
        try:
            wmb = parse_wmb(blob)
        except Exception:
            continue
        verts = sum(g["vertex_count"] for g in wmb["groups"])
        if best is None or verts > best[0]:
            best = (verts, wmb, blob)
    if best is None:
        return {"status": "no-wmb", "note": "DAT has no static WMB4 mesh"}
    verts, wmb, blob = best
    if verts <= 0:
        return {"status": "empty", "note": "WMB has no vertices"}
    pts = [p for g in wmb["groups"] for p in g["positions"]]
    mins = [min(p[i] for p in pts) for i in range(3)]
    maxs = [max(p[i] for p in pts) for i in range(3)]
    dims = [maxs[i] - mins[i] for i in range(3)]
    faces = sum(len(g["faces"]) for g in wmb["groups"]) // 3
    # Bone counts live in the WMB header; the parser deliberately ignores
    # skeletons, but the counts tell us whether a model is a skinned actor.
    import struct
    bone_count = 0
    try:
        header = struct.unpack_from("<18I", blob, 0x28)
        bone_count = max(header[6], header[10])
    except Exception:
        pass
    return {
        "status": "ok",
        "verts": verts,
        "tris": faces,
        "meshes": len(wmb["meshes"]),
        "materials": len(wmb["materials"]),
        "textures": len(wmb["textures"]),
        "bones": bone_count,
        "skinned": bone_count > 8,
        "bbox_min": [round(v, 3) for v in mins],
        "bbox_max": [round(v, 3) for v in maxs],
        "dims": [round(v, 3) for v in dims],
    }


def _tags(entry):
    text = f"{entry['id']} {entry.get('name', '')}".lower()
    tags = []
    for tag, pattern in TAG_RULES:
        if re.search(pattern, text):
            tags.append(tag)
    return tags


def room_usage():
    ly2 = WORK / "rooms/clean_r301/r301.ly2"
    if not ly2.exists():
        return {}
    try:
        parsed = parse_ly2(ly2.read_bytes())
    except Exception:
        return {}
    used = {}
    for group in parsed["groups"]:
        used[group["name"].lower()] = len(group["instances"])
    return used


def load_names():
    names = {}
    for filename in ("names_seed.json", "names_user.json"):
        path = OUTDIR / filename
        if not path.exists():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            print(f"WARN: {path}: {exc}")
            continue
        for key, value in data.items():
            if isinstance(value, dict):
                value = value.get("name", "")
            if value:
                names[str(key).lower()] = str(value)
    return names


def build(entries, source_rows):
    names = load_names()
    usage = room_usage()
    result = []
    counts = {}
    for key in sorted(entries, key=lambda k: (entries[k]["category"], k)):
        entry = dict(entries[key])
        ident = entry["id"]
        cat = entry["category"]
        dat = PROPS / cat / f"{ident}.dat"
        dtt = PROPS / cat / f"{ident}.dtt"
        stats = wmb_stats(dat)
        entry.update(stats)
        name = names.get(key, "").strip()
        if name in ("???", "empty", "no idea", "unknown"):
            name = ""
        entry["name"] = name or f"{cat.upper()} prop {ident[2:].upper()}"
        entry["group"] = (cat + f"{int(ident[2:6], 16):04X}"
                          if len(ident) >= 6 else ident)
        entry["dat"] = str(dat.relative_to(ROOT)).replace("\\", "/")
        entry["dtt"] = (str(dtt.relative_to(ROOT)).replace("\\", "/")
                        if dtt.exists() else None)
        entry["tags"] = _tags(entry)
        entry["in_room"] = usage.get(entry["group"].lower(), 0)
        entry["search"] = _norm(" ".join(
            [ident, entry["name"], cat, " ".join(entry["tags"]),
             entry["source"]]))
        entry["thumb"] = (str((OUTDIR / "thumbs" / f"{ident}.png")
                              .relative_to(ROOT)).replace("\\", "/"))
        if entry.get("status") != "ok":
            entry["addable"] = False
        else:
            entry["addable"] = True
        counts[entry["status"]] = counts.get(entry["status"], 0) + 1
        result.append(entry)

    catalog = {
        "schema": 1,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": source_rows,
        "counts": counts,
        "entries": result,
    }
    OUTDIR.mkdir(parents=True, exist_ok=True)
    out = OUTDIR / "catalog.json"
    out.write_text(json.dumps(catalog, indent=1) + "\n", encoding="utf-8")
    (OUTDIR / "thumbs").mkdir(parents=True, exist_ok=True)
    print(f"wrote {out}: {len(result)} entries, {counts}")
    print("  addable:", sum(1 for e in result if e["addable"]))
    missing_names = [e["id"] for e in result
                     if e["name"].startswith(e["category"].upper() + " prop ")]
    print(f"  entries without a friendly name: {len(missing_names)}")
    for ident in missing_names[:20]:
        print("    ", ident)
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extract", action="store_true",
                    help="extract missing DAT/DTT rows before scanning")
    ap.add_argument("--sources", default="",
                    help="comma-separated source ids (data001,data000,...)")
    args = ap.parse_args()
    selected = {s.strip() for s in args.sources.split(",") if s.strip()} or None
    print("discovering models")
    entries, source_rows = discover(selected)
    print(f"  {len(entries)} unique models")
    if args.extract:
        print("extracting model files")
        extract(entries, selected)
    return build(entries, source_rows)


if __name__ == "__main__":
    raise SystemExit(main())
