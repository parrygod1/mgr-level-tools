#!/usr/bin/env python3
"""Record which ItemInsta aliases are used by shipped phases.

Scans the vanilla phase DATs in data001/data106/data107/data108 (`ph1..ph7`,
`pha..phe`, DLC `phc/phd`), extracts each `*_ItemInsta.bxm`, and writes
``catalog/item_usage.json``.

Always scan the untouched original game tree, not the mod copy: the mod copy
contains the custom `pe01.dat` with user-added pickups.

Examples:
  python -X utf8 reversing/addon/tools/build_item_usage.py
  python -X utf8 reversing/addon/tools/build_item_usage.py --from-dir DIR
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ADDON = ROOT / "reversing/addon"
VANILLA = Path("D:/Games/Metal Gear Rising - Revengeance/GameData")
GAME = Path("D:/Games/MGR_ModCopy")
CRI_HOME = ROOT / "reversing/custom-level/work/pydeps_cri"
CRI = CRI_HOME / "bin/cricodecs.exe"
ITEMS = ADDON / "catalog/items.json"
OUT = ADDON / "catalog/item_usage.json"
PHASE_RE = re.compile(r"^(phe|ph[0-9a-f])/[^/]+\.dat$")
ITEM_SUFFIX = "_iteminsta.bxm"
DLC_PREFIXES = ("phc/", "phd/")

sys.path.insert(0, str(ADDON / "mgr_level_editor"))
from bxm import build_tree, parse as parse_bxm  # noqa: E402
from dat import parse_inner_dat  # noqa: E402


def cri(*args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CRI_HOME)
    return subprocess.run([str(CRI), *map(str, args)], env=env, check=True,
                          capture_output=True, text=True)


def list_phases(cpk: Path):
    out = []
    listing = cri(cpk, "--list").stdout
    for line in listing.splitlines():
        if ": " not in line:
            continue
        idx, name = line.split(": ", 1)
        name = name.strip()
        if PHASE_RE.fullmatch(name):
            out.append((int(idx), name))
    return out


def aliases_in_phase(path: Path):
    raw = path.read_bytes()
    found = []
    for entry in parse_inner_dat(raw):
        if not entry["name"].lower().endswith(ITEM_SUFFIX):
            continue
        blob = raw[entry["offset"]:entry["offset"] + entry["size"]]
        try:
            tree = build_tree(parse_bxm(blob))
        except Exception as exc:
            print(f"WARN {path.name}/{entry['name']}: {exc}", file=sys.stderr)
            continue
        inner = tree.children[0] if tree.children else None
        if inner is None:
            continue
        for unit in inner.children:
            if unit.name != "InstaUnit":
                continue
            fields = {c.name: (c.value or "") for c in unit.children}
            try:
                alias = int(fields.get("eAlias", "0"))
            except ValueError:
                continue
            found.append({
                "alias": alias,
                "id": int(fields.get("eId", 0) or 0),
                "room": int(fields.get("eRoom", 0) or 0),
                "pos": fields.get("ePos", ""),
            })
    return found


def load_item_defs():
    if not ITEMS.exists():
        return {}
    doc = json.loads(ITEMS.read_text(encoding="utf-8"))
    return {int(item["alias"]): item for item in doc.get("items", [])}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cpk", action="append", default=[],
                    help="phase CPK(s); default: vanilla data001/106/107/108")
    ap.add_argument("--from-dir", default="",
                    help="scan phase .dat files in this directory tree instead")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    defs = load_item_defs()
    usage = {}
    phases_with_items = 0
    scanned = 0

    if args.from_dir:
        paths = sorted(Path(args.from_dir).rglob("*.dat"))
        sources = [{"source": args.from_dir, "phases": len(paths)}]
        ctx = None
    else:
        cpks = [Path(p) for p in args.cpk] if args.cpk else [
            p for p in (VANILLA / "data001.cpk", VANILLA / "data106.cpk",
                        VANILLA / "data107.cpk", VANILLA / "data108.cpk")
            if p.exists()]
        ctx = tempfile.TemporaryDirectory(prefix="mgr_item_usage_")
        tmp = Path(ctx.name)
        paths = []
        sources = []
        for cpk in cpks:
            if "MGR_ModCopy" in str(cpk):
                print(f"WARN {cpk} contains the modified phase set", file=sys.stderr)
            phases = list_phases(cpk)
            sources.append({"source": str(cpk), "phases": len(phases)})
            for idx, name in phases:
                dst = tmp / f"{cpk.stem}__{name.replace('/', '__')}"
                try:
                    cri(cpk, "--index", str(idx), "--raw", "-o", dst)
                    paths.append(dst)
                except subprocess.CalledProcessError as exc:
                    print(f"WARN extract {cpk.name}:{name}: {exc}", file=sys.stderr)

    try:
        for path in paths:
            try:
                found = aliases_in_phase(path)
            except Exception as exc:
                print(f"WARN parse {path.name}: {exc}", file=sys.stderr)
                continue
            scanned += 1
            if found:
                phases_with_items += 1
            phase_name = path.name
            if "__" in phase_name:
                phase_name = phase_name.split("__", 1)[1].replace("__", "/")
            for unit in found:
                rec = usage.setdefault(unit["alias"], {
                    "count": 0, "phases": [], "rooms": [],
                    "positions": [],
                })
                rec["count"] += 1
                if phase_name not in rec["phases"]:
                    rec["phases"].append(phase_name)
                if unit["room"] not in rec["rooms"]:
                    rec["rooms"].append(unit["room"])
                if len(rec["positions"]) < 8:
                    rec["positions"].append(unit["pos"])

        all_aliases = sorted(set(defs) | set(usage))
        aliases = {}
        for alias in all_aliases:
            item = defs.get(alias, {})
            rec = usage.get(alias, {"count": 0, "phases": [], "rooms": [],
                                    "positions": []})
            used = rec["count"] > 0
            dlc_only = used and all(p.startswith(DLC_PREFIXES)
                                    for p in rec["phases"])
            aliases[str(alias)] = {
                "alias": alias,
                "name": item.get("disp", f"Item {alias}"),
                "type": item.get("type_name", "unknown"),
                "obj": item.get("obj", ""),
                "used": used,
                "dlc_only": dlc_only,
                "count": rec["count"],
                "phase_count": len(rec["phases"]),
                "phases": rec["phases"],
                "rooms": rec["rooms"],
                "positions": rec["positions"],
            }

        unused = [a for a, rec in aliases.items() if not rec["used"]]
        dlc_only = [a for a, rec in aliases.items() if rec["dlc_only"]]
        doc = {
            "schema": 1,
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sources": sources,
            "phases_scanned": scanned,
            "phases_with_items": phases_with_items,
            "alias_count": len(aliases),
            "used_alias_count": len(aliases) - len(unused),
            "unused_aliases": unused,
            "dlc_only_aliases": dlc_only,
            "aliases": aliases,
        }
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        print(f"wrote {out}")
        print(f"phases scanned {scanned}, with ItemInsta {phases_with_items}")
        print(f"aliases {len(aliases)}, used {doc['used_alias_count']}, "
              f"unused {len(unused)}")
        for key in unused:
            item = aliases[key]
            print(f"  UNUSED {item['alias']:>10}  {item['name']} ({item['type']})")
        for key in dlc_only:
            item = aliases[key]
            print(f"  DLC-ONLY {item['alias']:>8}  {item['name']} ({item['type']})")
        return 0
    finally:
        if ctx is not None:
            ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
