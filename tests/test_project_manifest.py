#!/usr/bin/env python3
"""Offline tests for mgr_level_editor.project (manifest ids + validation).

Run: python -X utf8 reversing/addon/tests/test_project_manifest.py
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import WORK, import_addon  # noqa: E402


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


def main():
    import_addon()
    from mgr_level_editor import project  # noqa: E402

    with tempfile.TemporaryDirectory(prefix="mgr_project_test_") as td:
        tmp = Path(td)
        path = tmp / "project.json"

        # load missing -> empty; save/load round-trip
        data = project.load(path)
        assert data == {"schema": 1, "next_id": 1, "objects": {}}, data
        ident = project.mint(data, "prop")
        assert ident == "prp_0001", ident
        assert data["objects"]["prp_0001"] == {"kind": "prop"}
        project.bind(data, ident, {"kind": "prop", "group": "bm017B",
                                   "instance": 0, "present": True})
        project.save(path, data)
        assert project.load(path) == data
        assert path.read_text(encoding="utf-8").endswith("\n")

        # bad schema / bad kind prefix
        bad = tmp / "bad.json"
        bad.write_text('{"schema": 99, "objects": {}}', encoding="utf-8")
        assert raises(ValueError, lambda: project.load(bad))
        assert raises(ValueError,
                      lambda: project.bind(data, "mdl_0001", {"kind": "prop"}))
        assert raises(KeyError, lambda: project.mint(data, "nope"))

        # mint skips occupied ids and advances next_id
        data2 = project.empty()
        data2["objects"]["prp_0001"] = {"kind": "prop"}
        data2["next_id"] = 1
        assert project.mint(data2, "prop") == "prp_0002"

        # forget is idempotent
        project.forget(data2, "prp_0001")
        project.forget(data2, "prp_0001")
        assert "prp_0001" not in data2["objects"]

        # plan_export: fresh ids, stable ids, conflicts
        plan_data = project.empty()
        entries = [
            {"id": None, "type": "MESH", "group": "bm017B", "instance": 0},
            {"id": None, "type": "EMPTY", "group": "bm017B", "instance": 0},
            {"id": "prp_9999", "type": "EMPTY", "group": "ba0001", "instance": 2},
        ]
        plan = project.plan_export(entries, plan_data)
        assert plan["errors"] == [], plan
        assert plan["bindings"][("bm017B", 0)] == "prp_0001"
        assert plan["bindings"][("ba0001", 2)] == "prp_9999"
        assert plan["new_ids"] == ["prp_0001"]

        conflict = project.plan_export(
            [{"id": "prp_0001", "type": "EMPTY", "group": "bm017B", "instance": 0},
             {"id": "prp_0002", "type": "MESH", "group": "bm017B", "instance": 0}],
            project.empty())
        assert any("conflicting ids" in e for e in conflict["errors"]), conflict

        shared = project.plan_export(
            [{"id": "prp_0001", "type": "EMPTY", "group": "bm017B", "instance": 0},
             {"id": "prp_0001", "type": "EMPTY", "group": "ba0001", "instance": 0}],
            project.empty())
        assert any("bound to both" in e for e in shared["errors"]), shared

        # validate: duplicates, model naming, missing wmb
        vdata = project.empty()
        project.bind(vdata, "prp_0001", {"kind": "prop", "group": "bm017B",
                                        "instance": 0, "present": True})
        project.bind(vdata, "prp_0002", {"kind": "prop", "group": "bm017B",
                                        "instance": 0, "present": True})
        report = project.validate(vdata)
        assert any("duplicate prop instance" in e for e in report["errors"]), report
        # claims are keyed by instance, so the duplicate collapses to one claim
        assert report["stats"]["props"] == 1, report

        wmb = tmp / "r301_test.wmb"
        wmb.write_bytes(b"WMB4" + b"\0" * 16)
        vdata2 = project.empty()
        project.bind(vdata2, "mdl_0001", {"kind": "model", "name": "bad_name",
                                         "wmb": str(wmb), "present": True})
        report2 = project.validate(vdata2)
        assert any("must start with r301_" in e for e in report2["errors"]), report2

        vdata3 = project.empty()
        project.bind(vdata3, "mdl_0001", {"kind": "model", "name": "r301_ok",
                                         "wmb": str(tmp / "missing.wmb"),
                                         "present": True})
        report3 = project.validate(vdata3)
        assert any("missing" in e for e in report3["errors"]), report3

        # ly2 group counts from the clean template (read-only fixture)
        counts = project.ly2_group_counts(WORK / "rooms/clean_r301/r301.ly2")
        assert counts and all(isinstance(v, int) and v > 0 for v in counts.values())
        assert raises(ValueError,
                      lambda: project.ly2_group_counts(path))

    print("ALL OK")


if __name__ == "__main__":
    main()
