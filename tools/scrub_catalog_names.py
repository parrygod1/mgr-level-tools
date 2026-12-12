#!/usr/bin/env python3
"""One-off/migration scrub of tentative prop names in the catalog data.

The community name list contains entries like "???", "some kind of Oil Drum",
"Panel(?)" and auto ids ("BA prop 0011").  Rather than cleaning names every
time the catalog loads, this rewrites the data itself:

  catalog/names_seed.json   community id -> name list
  catalog/names_user.json   curated overrides
  catalog/catalog.json      entries (name + rebuilt search text)

Run after a fresh catalog build if the raw lists are restored:

  python -X utf8 reversing/addon/tools/scrub_catalog_names.py
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CATALOG_DIR = ROOT / "reversing/addon/catalog"

_VAGUE_WORDS = re.compile(
    r"(?i)\b(some kind|something|no idea|unknown|unclear|not sure|"
    r"maybe|possibly|probably|what to call|stuff|or)\b")
_AUTO_NAME = re.compile(
    r"(?i)^(?:ba|bh|bm|it|et|em|pl|wp)\s+(?:prop\s+)?[0-9a-f]{3,6}$")
_GENERIC_NAME = re.compile(r"(?i)^(?:vr|stage|item|it|ba|bh|bm)\s+prop$")
_UNCERTAIN_PAREN = re.compile(r"(?i)\s*\([^)]*(?:\?|unknown|maybe|possibly|"
                              r"probably|not sure)[^)]*\)")
_TRAILING_VAGUE = re.compile(
    r"(?i)\s+(?:thing|stuff|or something|maybe|possibly|probably|unknown)$")


def scrub(value):
    text = str(value or "").strip()
    if not text:
        return "Unknown"
    text = _UNCERTAIN_PAREN.sub("", text)
    text = text.replace("?", " ").strip()
    text = _TRAILING_VAGUE.sub("", text)
    text = re.sub(r"(?i)^\s*some kind of\s+", "", text)
    text = re.sub(r"(?i)^\s*some\s+", "", text)
    text = re.sub(r"(?i)^(?:same as|aka)\s+.*$", "", text)
    text = re.sub(r"\s+", " ", text).strip(" -:.,_!")
    if (not text or _AUTO_NAME.match(text) or _GENERIC_NAME.match(text)
            or _VAGUE_WORDS.search(text) or text.lower() == "unknown"):
        return "Unknown"
    return text[0].upper() + text[1:]


def norm(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def search_text(entry):
    text = norm(" ".join([
        str(entry.get("id", "")),
        str(entry.get("name", "")),
        str(entry.get("category", "")),
        " ".join(entry.get("tags", []) or []),
        str(entry.get("source", "")),
    ]))
    cat = entry.get("category", "")
    if cat in ("ba", "bh", "bm"):
        text += " stage"
    elif cat in ("em", "pl"):
        text += " char character"
    elif cat == "wp":
        text += " weapon"
    else:
        text += " other"
    return text.strip()


def scrub_map(path):
    if not path.exists():
        print(f"skip missing {path}")
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    out = {}
    for key, value in data.items():
        new = scrub(value)
        if new != value:
            changed += 1
        out[key] = new
    path.write_text(json.dumps(out, indent=1, sort_keys=True,
                               ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{path.name}: {changed} renamed of {len(data)}")
    return changed


def scrub_catalog(path):
    if not path.exists():
        print(f"skip missing {path}")
        return 0
    doc = json.loads(path.read_text(encoding="utf-8"))
    changed = 0
    for entry in doc.get("entries", []):
        old = entry.get("name", "")
        new = scrub(old)
        if new != old:
            changed += 1
        entry["name"] = new
        entry["search"] = search_text(entry)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    print(f"{path.name}: {changed} renamed of {len(doc.get('entries', []))}")
    return changed


def main():
    total = 0
    total += scrub_map(CATALOG_DIR / "names_seed.json")
    total += scrub_map(CATALOG_DIR / "names_user.json")
    total += scrub_catalog(CATALOG_DIR / "catalog.json")
    print(f"total renamed {total}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
