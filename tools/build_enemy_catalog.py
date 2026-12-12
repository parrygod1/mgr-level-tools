#!/usr/bin/env python3
"""Build the spawnable-enemy table for the MGR level editor.

Enemy spawns are ``SetInfo`` records in ``*_EnemySet.bxm``.  The ``Id`` of a
record encodes the model (``em{Id & 0xFFFF:04x}`` when the class nibble is
``0x20000``).  This script scans the shipped EnemySet files that are already
extracted under ``reversing/`` and writes ``catalog/enemies.json``: one row per
enemy Id that resolves to a catalog model, with usage counts and the SetType
values seen in shipped levels.

Names are taken from ``catalog.json`` plus ``names_user.json`` so renames keep
living in the catalog data.  Thumbnails are the existing catalog renders.

Examples:
  python -X utf8 reversing/addon/tools/build_enemy_catalog.py
  python -X utf8 reversing/addon/tools/build_enemy_catalog.py --out /tmp/x.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ADDON = ROOT / "reversing/addon"
CATALOG = ADDON / "catalog"
OUT = CATALOG / "enemies.json"

sys.path.insert(0, str(ADDON / "mgr_level_editor"))
from bxm import build_tree, parse as parse_bxm  # noqa: E402

SCAN_DIRS = (
    ROOT / "reversing/level-structure/extract",
    ROOT / "reversing/level-structure/work/enemyset",
    ROOT / "reversing/p118/extract",
)

# Models that spawn through EnemySet but are not fightable enemies.
GIMMICK_MODELS = {
    "em1010",  # Gun Camera
    "em1020",  # Cuttable VR Cube
    "emd000",  # Dummy model
    "em00a1",  # Tiltrotor shadow
    "em0121",  # Slider (background model)
    "em014a",  # Green Cyborg (static background model)
    "em002a",  # Jetstream Sam body (hologram)
}
NPC_MODELS = {
    "em0010",  # Sentinel soldier (unused)
    "em002f",  # Jetstream Sam (non-hostile)
    "em0400",  # Desk Clerk
}
VEHICLE_MODELS = {
    "em0080", "em0081",             # GRAD
    "em0180", "em0181", "em0182",   # APC
    "em0190",                       # Hammerhead
    "em0120", "em0121",             # Slider
    "em0100",                       # Water Strider
    "em00a0", "em00a1",             # Tiltrotor
    "em0091",                       # Guard Tower
}
BOSS_WORDS = ("(boss)", "metal gear", "senator", "sundowner", "monsoon",
              "mistral", "jetstream sam", "khamsin", "blade wolf", "fenrir",
              "excelsus", "metal gear ray")


def model_for(enemy_id):
    """Model id encoded in a SetInfo Id ('' outside the 0x2xxxx class)."""
    if (enemy_id & 0xF0000) != 0x20000:
        return ""
    return f"em{enemy_id & 0xFFFF:04x}"


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _iter_sets(node):
    """Yield every SetInfo node in the tree."""
    if node.name == "SetInfo":
        yield node
    for child in node.children:
        yield from _iter_sets(child)


def _catalog_entries():
    """(by model id, user-renamed names) from the prop catalog."""
    data = json.loads((CATALOG / "catalog.json").read_text(encoding="utf-8"))
    overrides = {}
    user = CATALOG / "names_user.json"
    if user.exists():
        try:
            overrides = json.loads(user.read_text(encoding="utf-8"))
        except ValueError:
            overrides = {}
    by_model = {}
    for entry in data.get("entries", []):
        if entry.get("category") != "em":
            continue
        model = str(entry.get("id", "")).lower()
        name = overrides.get(model) or entry.get("name") or model
        by_model[model] = {
            "name": str(name),
            "status": entry.get("status", ""),
            "thumb": entry.get("thumb", ""),
        }
    return by_model


def _category(model, name):
    if model in GIMMICK_MODELS:
        return "gimmick"
    if model in NPC_MODELS:
        return "npc"
    if model in VEHICLE_MODELS:
        return "vehicle"
    lowered = name.lower()
    if any(word in lowered for word in BOSS_WORDS):
        return "boss"
    return "infantry"


def scan():
    """Return (files, unique_files, id -> usage stats)."""
    files = []
    for base in SCAN_DIRS:
        if base.exists():
            files.extend(sorted(base.rglob("*_EnemySet.bxm")))
    seen = set()
    unique = []
    for path in files:
        digest = _sha(path)
        if digest in seen:
            continue
        seen.add(digest)
        unique.append(path)
    usage = Counter()
    settypes = {}
    failures = []
    for path in unique:
        try:
            tree = build_tree(parse_bxm(path.read_bytes()))
        except Exception as exc:  # old extracts can be truncated
            failures.append(f"{path}: {exc}")
            continue
        for node in _iter_sets(tree):
            attrs = dict(node.attrs)
            text = str(attrs.get("Id", "")).strip()
            if not text:
                continue
            try:
                enemy_id = int(text, 0)
            except ValueError:
                continue
            usage[enemy_id] += 1
            try:
                settype = int(str(attrs.get("SetType", "0")).strip() or 0)
            except ValueError:
                settype = 0
            settypes.setdefault(enemy_id, Counter())[settype] += 1
    return files, unique, usage, settypes, failures


def build(out_path=OUT):
    models = _catalog_entries()
    files, unique, usage, settypes, failures = scan()
    entries = []
    skipped = []
    for enemy_id, count in usage.items():
        model = model_for(enemy_id)
        if not model:
            skipped.append((enemy_id, "outside 0x2xxxx"))
            continue
        info = models.get(model)
        if info is None or info.get("status") != "ok":
            skipped.append((enemy_id, f"{model}: no catalog model"))
            continue
        types = settypes.get(enemy_id) or Counter()
        ordered = sorted(types)
        default = types.most_common(1)[0][0] if types else 0
        thumb = info.get("thumb") or ""
        entries.append({
            "id": int(enemy_id),
            "hex": f"0x{enemy_id:05X}",
            "model": model,
            "name": info["name"],
            "category": _category(model, info["name"]),
            "usage": int(count),
            "settypes": ordered,
            "default_settype": int(default),
            "thumb": thumb,
        })
    entries.sort(key=lambda e: (-e["usage"], e["id"]))
    doc = {
        "schema": 1,
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": {
            "files": len(files),
            "unique": len(unique),
            "failures": len(failures),
        },
        "counts": {"entries": len(entries), "ids": len(usage)},
        "entries": entries,
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=1) + "\n", encoding="utf-8")
    print(f"enemy catalog: {len(entries)} entries from {len(unique)} "
          f"unique EnemySet files -> {out_path}")
    if failures:
        print(f"  skipped unreadable files: {len(failures)}")
    if skipped:
        print(f"  skipped ids without a catalog model: {len(skipped)}")
        for enemy_id, why in skipped[:8]:
            print(f"    0x{enemy_id:05X} {why}")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    build(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
