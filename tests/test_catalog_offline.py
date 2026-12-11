#!/usr/bin/env python3
"""Offline tests for the prop catalog search/load helpers (catalog.py).

Run: python -X utf8 reversing/addon/tests/test_catalog_offline.py
"""
import sys
import tempfile
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import import_addon  # noqa: E402


def main():
    import_addon()
    from mgr_level_editor import catalog  # noqa: E402

    # normalization + search text category hints
    assert catalog._norm(" BA-0011_Test!! ") == "ba 0011 test"
    entry = {"id": "bm0250", "name": "Bridge & Stuff", "category": "bm",
             "tags": ["destroyed"], "source": "data001"}
    text = catalog._search_text(entry)
    assert "bm0250" in text and "bridge" in text and "destroyed" in text
    assert text.endswith("stage"), text
    assert catalog._search_text({**entry, "category": "wp"}).endswith("weapon")
    assert catalog._search_text({**entry, "category": "em"}).endswith("char character")
    assert catalog._search_text({**entry, "category": "it"}).endswith("other")
    assert catalog.refresh_search(entry) is entry and entry["search"] == text

    # category matching (synthetic entries, no catalog file needed)
    def ent(cat, addable=True, search=""):
        return {"id": "x", "category": cat, "addable": addable,
                "name": "X", "search": search}

    assert catalog._matches(ent("ba"), [], "stage")
    assert catalog._matches(ent("bm"), [], "stage")
    assert not catalog._matches(ent("wp"), [], "stage")
    assert catalog._matches(ent("em"), [], "char")
    assert catalog._matches(ent("pl"), [], "char")
    assert catalog._matches(ent("wp"), [], "weapon")
    assert catalog._matches(ent("it"), [], "other")
    assert not catalog._matches(ent("et"), [], "weapon")
    assert catalog._matches(ent("ba"), [], "ALL")
    assert catalog._matches(ent("ba"), [], "ba")
    assert not catalog._matches(ent("ba"), [], "bm")
    assert not catalog._matches(ent("ba", addable=False), [], "ALL")
    assert catalog._matches(ent("ba", search="hello world"), ["hello"], "ALL")
    assert not catalog._matches(ent("ba", search="hello world"), ["bye"], "ALL")

    # load_catalog: user-name overrides apply, missing file -> None
    with tempfile.TemporaryDirectory(prefix="mgr_catalog_test_") as td:
        tmp = Path(td)
        cat_path = tmp / "catalog.json"
        names = tmp / "names_user.json"
        cat_path.write_text(json.dumps({"entries": [
            {"id": "ba0001", "name": "old name", "category": "ba"},
            {"id": "bm0002", "name": "keep", "category": "bm"},
        ]}), encoding="utf-8")
        names.write_text(json.dumps({"ba0001": "My Bridge"}), encoding="utf-8")
        old_names = catalog.NAMES_USER
        catalog.NAMES_USER = names
        try:
            data = catalog.load_catalog(cat_path, force=True)
            by_id = {e["id"]: e for e in data["entries"]}
            assert by_id["ba0001"]["name"] == "My Bridge"
            assert "my bridge" in by_id["ba0001"]["search"]
            assert by_id["bm0002"]["name"] == "keep"
            assert catalog.load_catalog(tmp / "missing.json") is None
        finally:
            catalog.NAMES_USER = old_names

    # real catalog: counts and lookup (read-only; cache forced fresh)
    catalog.load_catalog(force=True)
    real = catalog.entries()
    assert len(real) == 1322, len(real)
    assert catalog.entry_by_id("BA0011") is not None
    assert catalog.entry_by_id("ba0011")["id"] == "ba0011"
    assert catalog.entry_by_id("nope_nope") is None
    counts = catalog.template_counts()
    assert counts and all(v >= 0 for v in counts.values())
    visible = catalog.query_entries()
    assert len(visible) == 1167, len(visible)
    assert all(e.get("addable") for e in visible)
    assert catalog.entry_by_id("ba0011")["addable"] is False
    assert all(e["id"] != "ba0011"
               for e in catalog.query_entries("ba0011"))
    stage = catalog.query_entries(category="stage")
    assert stage and all(e["category"] in ("ba", "bh", "bm") for e in stage)

    # save_name round-trip against a temp names file
    with tempfile.TemporaryDirectory(prefix="mgr_catalog_names_") as td:
        names = Path(td) / "names_user.json"
        old_names = catalog.NAMES_USER
        catalog.NAMES_USER = names
        try:
            assert catalog.save_name("ba0011", "Pretty Bridge") == "Pretty Bridge"
            assert json.loads(names.read_text(encoding="utf-8")) == {"ba0011": "Pretty Bridge"}
        finally:
            catalog.NAMES_USER = old_names

    print("ALL OK")


if __name__ == "__main__":
    main()
