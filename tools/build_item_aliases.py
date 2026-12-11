#!/usr/bin/env python3
"""Build the ItemInsta alias -> item-name table from the game archives.

`data000.cpk` stores the item definitions inside `core.dat` (row 2006) and the
DLC cores (rows 2013/2014). Each contains an `itemlist.bxm` with entries like:

    Item
      Id        22
      Name      ライフ回復
      Alias     23a6f56d
      DispName  LifePack
      Type      2
      ObjId     it0060

This script extracts those cores, parses `itemlist.bxm`, and writes
``reversing/addon/catalog/items.json`` for the Blender pickup panel.

Examples:
  python -X utf8 reversing/addon/tools/build_item_aliases.py
  python -X utf8 reversing/addon/tools/build_item_aliases.py --no-extract
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ADDON = ROOT / "reversing/addon"
GAME = Path("D:/Games/MGR_ModCopy")
CRI_HOME = ROOT / "reversing/custom-level/work/pydeps_cri"
CRI = CRI_HOME / "bin/cricodecs.exe"
OUT = ADDON / "catalog/items.json"

sys.path.insert(0, str(ADDON / "mgr_level_editor"))
from bxm import build_tree, parse as parse_bxm  # noqa: E402
from dat import parse_inner_dat  # noqa: E402

CORES = [
    ("core.dat", 2006),
    ("coreItdlc2.dat", 2013),
    ("coreItdlc3.dat", 2014),
]

TYPE_NAMES = {
    0: "weapon",
    2: "consumable",
    4: "weapon",
    5: "upgrade",
    6: "collectible",
    8: "money",
    9: "viscera",
    10: "collectible",
    12: "vr",
    13: "camouflage",
    14: "grenade",
    15: "upgrade",
    16: "dlc-pass",
    17: "upgrade",
    18: "dlc-pass",
}

# Curated display names that intentionally differ from the game's DispName.
DISPLAY_OVERRIDES = {
    575669821: "3D Photograph",  # game DispName: Freepaper
}

# Common pickups first; the rest follow by type/id.
PRIORITY = [
    598144365,  # LifePack (health)
    227719951,  # EnergyPack
    939576182,  # RPG
    1888087404,  # Stinger
    1260451758,  # Grenade
    550416642,  # Smoke grenade
    309329083,  # Chaff grenade
    1893524688,  # EMP grenade
    506665947,  # InfoChip (M)
    1977049061,  # HDD
    367591894,  # VR Pda
]


def cri(*args):
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CRI_HOME)
    return subprocess.run([str(CRI), *map(str, args)], env=env, check=True,
                          capture_output=True, text=True)


def extract_core(row: int, out: Path):
    if out.exists():
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    cri(GAME / "GameData/data000.cpk", "--index", str(row), "--raw", "-o", out)


def items_in_core(path: Path):
    raw = path.read_bytes()
    out = []
    for entry in parse_inner_dat(raw):
        if entry["name"] != "itemlist.bxm":
            continue
        blob = raw[entry["offset"]:entry["offset"] + entry["size"]]
        tree = build_tree(parse_bxm(blob))

        def walk(node):
            if node.name != "Item":
                for child in node.children:
                    walk(child)
                return
            fields = {c.name: (c.value or "") for c in node.children}
            alias_text = fields.get("Alias", "").strip()
            if not alias_text:
                return
            try:
                alias = int(alias_text, 16)
            except ValueError:
                return
            out.append({
                "alias": alias,
                "alias_hex": f"{alias:08x}",
                "id": int(fields.get("Id", 0) or 0),
                "disp": DISPLAY_OVERRIDES.get(
                    alias, fields.get("DispName", "").strip()),
                "name": fields.get("Name", "").strip(),
                "type": int(fields.get("Type", -1) or -1),
                "type_name": TYPE_NAMES.get(int(fields.get("Type", -1) or -1), "other"),
                "obj": fields.get("ObjId", "").strip(),
                "source": path.name,
            })

        walk(tree)
    return out


def sort_key(item):
    alias = item["alias"]
    if alias in PRIORITY:
        return (0, PRIORITY.index(alias), 0)
    return (1, item["type"], item["id"], alias)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--no-extract", action="store_true",
                    help="expect core_*.dat next to the output")
    ap.add_argument("--core-dir", default="",
                    help="directory containing core.dat/coreItdlc2.dat/coreItdlc3.dat")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)

    out = Path(args.out)
    if args.core_dir:
        core_dir = Path(args.core_dir)
        ctx = None
    else:
        ctx = tempfile.TemporaryDirectory(prefix="mgr_items_")
        core_dir = Path(ctx.name)

    try:
        merged = {}
        sources = []
        for name, row in CORES:
            path = core_dir / name
            if not args.no_extract and not path.exists():
                extract_core(row, path)
            if not path.exists():
                print(f"WARN missing {path}", file=sys.stderr)
                continue
            found = items_in_core(path)
            for item in found:
                merged[item["alias"]] = item
            sources.append({"file": name, "row": row, "items": len(found)})

        items = sorted(merged.values(), key=sort_key)
        doc = {
            "schema": 1,
            "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "sources": sources,
            "count": len(items),
            "items": items,
        }
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                       encoding="utf-8")
        print(f"wrote {out} ({len(items)} aliases)")
        for item in items:
            print(f'  {item["alias"]:>10}  0x{item["alias_hex"]}  '
                  f'{item["type_name"]:<11} {item["disp"]}')
        return 0
    finally:
        if ctx is not None:
            ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
