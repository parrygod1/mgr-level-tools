#!/usr/bin/env python3
"""Offline identity/edit tests for the LY2 codec (ly2.py + ly2_write.py).

Run: python -X utf8 reversing/addon/tests/test_ly2_codec.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _test_support import WORK, import_addon  # noqa: E402


def total(parsed):
    return sum(len(g["instances"]) for g in parsed["groups"])


def find_instance(parsed, name, index):
    for g in parsed["groups"]:
        if g["name"] == name:
            for inst in g["instances"]:
                if inst["index"] == index:
                    return inst
    return None


def main():
    import_addon()
    from mgr_level_editor import ly2, ly2_write  # noqa: E402
    data = (WORK / "rooms/clean_r301/r301.ly2").read_bytes()
    parsed = ly2.parse_ly2(data)
    assert parsed["groups"], "template has no groups"
    count = total(parsed)
    assert count > 0

    scene = {}
    for g in parsed["groups"]:
        for inst in g["instances"]:
            scene[(g["name"], inst["index"])] = (inst["pos"], inst["scale"], inst["rot"])

    # full-scene rebuild is byte-identical
    assert ly2_write.build_ly2(data, scene) == data

    # delete one instance
    key = next(iter(scene))
    smaller = dict(scene)
    del smaller[key]
    out = ly2_write.build_ly2(data, smaller)
    assert total(ly2.parse_ly2(out)) == count - 1

    # append a new instance to an existing group
    bigger = dict(scene)
    group = parsed["groups"][0]["name"]
    n = len(parsed["groups"][0]["instances"])
    bigger[(group, n + 40)] = ((10.0, 0.0, 20.0), (1.0, 1.0, 1.0), 0.5)
    out2 = ly2_write.build_ly2(data, bigger)
    parsed2 = ly2.parse_ly2(out2)
    assert total(parsed2) == count + 1
    # appended instances are renumbered contiguously by the parser index
    tail = find_instance(parsed2, group, n)
    assert tail is not None and tuple(tail["pos"]) == (10.0, 0.0, 20.0), tail
    assert abs(tail["rot"] - 0.5) < 0.03, tail["rot"]  # yaw byte quantization

    # write_ly2 patches existing instances only and reports the edit count
    edits = {key: ((scene[key][0][0] + 1.0, scene[key][0][1], scene[key][0][2]),
                   scene[key][1], scene[key][2])}
    patched, n_edits = ly2_write.write_ly2(data, edits)
    assert n_edits == 1 and patched != data
    back = ly2.parse_ly2(patched)
    inst = find_instance(back, key[0], key[1])
    assert abs(inst["pos"][0] - edits[key][0][0]) < 1e-4, inst

    # garbage input is rejected
    try:
        ly2.parse_ly2(b"NOPE" + b"\0" * 32)
        raise AssertionError("parse_ly2 must reject bad magic")
    except ValueError:
        pass

    print(f"LY2: {len(parsed['groups'])} groups, {count} instances ok")
    print("ALL OK")


if __name__ == "__main__":
    main()
