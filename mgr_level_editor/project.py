"""Stable project IDs and the authoring manifest.

Pure Python on purpose: no bpy import, so the headless tools and (later) a
standalone editor can use the exact same rules as the Blender addon.

Every authoring object carries one `mgr_id` custom property. The manifest only
records the last known binding of that id, which lets a build detect duplicate
instances, renumbering and orphaned records instead of silently guessing by
name or array position.
"""
import json
import struct
from pathlib import Path

SCHEMA = 1
PREFIX = {"prop": "prp", "model": "mdl", "enemy": "enm", "spawn": "spw",
          "trigger": "trg"}


def empty():
    return {"schema": SCHEMA, "next_id": 1, "objects": {}}


def load(path):
    path = Path(path)
    if not path.exists():
        return empty()
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"{path}: unsupported schema {data.get('schema')!r}")
    data.setdefault("next_id", 1)
    data.setdefault("objects", {})
    return data


def save(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(data, indent=1, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")


def mint(data, kind):
    """Allocate a fresh id and reserve it in the manifest."""
    prefix = PREFIX[kind]
    n = max(1, int(data.get("next_id", 1)))
    while True:
        ident = f"{prefix}_{n:04d}"
        n += 1
        if ident not in data["objects"]:
            break
    data["next_id"] = n
    data["objects"][ident] = {"kind": kind}
    return ident


def bind(data, ident, record):
    kind = record["kind"]
    if not ident.startswith(PREFIX[kind] + "_"):
        raise ValueError(f"{ident} does not match kind {kind}")
    data["objects"][ident] = record
    return record


def forget(data, ident):
    data["objects"].pop(ident, None)


def ly2_group_counts(path):
    """Ordered {group name: instance count} for an LY2 file."""
    data = Path(path).read_bytes()
    if data[:4] != b"LY2\0":
        raise ValueError(f"{path}: not an LY2 file")
    count = struct.unpack_from("<I", data, 8)[0]
    groups = {}
    for i in range(count):
        base = 0x14 + 0x14 * i
        category = data[base + 8:base + 10].decode("ascii", "replace")
        prop_id = struct.unpack_from("<H", data, base + 10)[0]
        groups[f"{category}{prop_id:04X}"] = struct.unpack_from("<I", data, base + 16)[0]
    return groups


def plan_export(entries, data):
    """Resolve scene objects to LY2 instances and stable ids.

    entries: iterable of {"id": str|None, "type": str, "group": str,
                          "instance": int} -- one per Blender object that
    belongs to an LY2 instance (mesh children and their handle both appear).

    Returns {"bindings": {(group, instance): id}, "errors": [...],
             "new_ids": [...]}. Fresh ids are reserved in `data`, but the
    caller decides whether to save it.
    """
    by_key = {}
    for entry in entries:
        key = (str(entry["group"]), int(entry["instance"]))
        by_key.setdefault(key, []).append(entry)

    bindings = {}
    owners = {}
    errors = []
    new_ids = []
    for key in sorted(by_key):
        obs = by_key[key]
        # Prefer the explicit prop root id, then a legacy empty handle, then
        # any child id.
        ordered = sorted(obs, key=lambda e: (
            0 if e.get("root") else (1 if e.get("type") == "EMPTY" else 2)))
        ids = {str(e["id"]) for e in obs if e.get("id")}
        if len(ids) > 1:
            errors.append(f"{key[0]}[{key[1]}] has conflicting ids "
                          f"{sorted(ids)}")
        ident = next((str(e["id"]) for e in ordered if e.get("id")), None)
        if ident is None:
            ident = mint(data, "prop")
            new_ids.append(ident)
        owner = owners.get(ident)
        if owner is not None and owner != key:
            errors.append(f"{ident} is bound to both {owner} and {key}")
        owners[ident] = key
        bindings[key] = ident
    return {"bindings": bindings, "errors": errors, "new_ids": new_ids}


def validate(data, template_groups=None):
    """Return {"errors": [...], "warnings": [...], "stats": {...}}."""
    errors = []
    warnings = []
    props = {}
    models = {}
    for ident, rec in data.get("objects", {}).items():
        kind = rec.get("kind")
        if kind == "prop":
            props[ident] = rec
        elif kind == "model":
            models[ident] = rec

    claims = {}
    for ident in sorted(props):
        rec = props[ident]
        if not rec.get("present", True):
            warnings.append(
                f"{ident}: prop is in the manifest but not in the scene "
                f"(last seen as {rec.get('group')}[{rec.get('instance')}])")
            continue
        try:
            key = (rec["group"], int(rec["instance"]))
        except (KeyError, TypeError, ValueError):
            errors.append(f"{ident}: incomplete prop record {rec!r}")
            continue
        if key in claims:
            errors.append(
                f"duplicate prop instance {key[0]}[{key[1]}]: "
                f"{claims[key]} and {ident}")
        claims[key] = ident
        if template_groups is not None:
            if key[0] not in template_groups:
                warnings.append(
                    f"{ident}: group {key[0]} is not in the LY2 template "
                    "(it will be appended as a new group)")
            elif key[1] >= template_groups[key[0]]:
                warnings.append(
                    f"{ident}: {key[0]}[{key[1]}] is a new instance "
                    f"(template has {template_groups[key[0]]})")

    for ident in sorted(models):
        rec = models[ident]
        if not rec.get("present", True):
            warnings.append(f"{ident}: model is in the manifest but not in the scene")
            continue
        name = rec.get("name", "")
        if not name.startswith("r301_"):
            errors.append(f"{ident}: model name {name!r} must start with r301_")
        wmb = Path(rec["wmb"]) if rec.get("wmb") else None
        if wmb is None:
            errors.append(f"{ident}: model {name} has no wmb path")
        elif not wmb.exists():
            errors.append(f"{ident}: missing {wmb}")
        elif wmb.read_bytes()[:4] != b"WMB4":
            errors.append(f"{ident}: {wmb} is not a WMB4 file")
        else:
            spec = wmb.with_suffix(".json")
            if spec.exists() and spec.stat().st_mtime > wmb.stat().st_mtime:
                warnings.append(
                    f"{ident}: {spec.name} is newer than its WMB; re-export "
                    "the mesh before building")

    stats = {"props": len(claims), "models": len(models),
             "ids": len(data.get("objects", {})), "next_id": data.get("next_id", 1)}
    return {"errors": errors, "warnings": warnings, "stats": stats}
