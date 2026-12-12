"""Read-only facts shown in the Prop Details section.

Everything here is display-only: nothing in this module alters export. Fields
whose game encoding is not decoded yet are reported as raw values plus a
plain-language status, never guessed.
"""
from __future__ import annotations

from pathlib import Path

TEMPLATE = Path("D:/Games/Metal Gear Rising - Revengeance/reversing/"
                "level-structure/work/rooms/clean_r301/r301.ly2")

_template_cache = {}


def template_instance(group, index):
    """The clean template's raw instance row for (group, index), or None."""
    try:
        mtime = TEMPLATE.stat().st_mtime_ns
    except OSError:
        return None
    if _template_cache.get("mtime") != mtime:
        from .ly2 import parse_ly2
        try:
            parsed = parse_ly2(TEMPLATE.read_bytes())
        except Exception:
            _template_cache.update(mtime=mtime, by_key={})
        else:
            by_key = {}
            for g in parsed["groups"]:
                for inst in g["instances"]:
                    by_key[(g["name"], inst["index"])] = inst
            _template_cache.update(mtime=mtime, by_key=by_key)
    return _template_cache.get("by_key", {}).get((str(group), int(index)))


def model_dat_entries(model):
    """Inner-DAT entry names for a catalog model (cached per model id)."""
    cache = _template_cache.setdefault("dat_entries", {})
    model = str(model or "").lower()
    if model in cache:
        return cache[model]
    names = []
    from . import catalog as catalog_mod
    from .dat import parse_inner_dat
    for base in (catalog_mod.PROPS_DIR,):
        path = base / model[:2] / f"{model}.dat"
        if path.exists():
            try:
                raw = path.read_bytes()
                names = [e["name"] for e in parse_inner_dat(raw)]
            except Exception:
                names = []
            break
    cache[model] = names
    return names


def drinfo_info(model):
    """DamageRigid facts for a model, parsed from its <model>_DRInfo.bxm.

    This is the real cuttable mechanism (verified in the EXE): the model
    loader (`FUN_00aa94c0`) turns a model with _DRInfo.bxm into a
    DamageRigid object whose Lv0..Lv4 levels carry Hp and a break Command
    (DEL..., CUTOFF = cut in half). No LY2 field participates. Also reads
    EnemyNoBreak from <model>_param.bxm (enemies will not break it, the
    player still can). Returns {"present", "hp", "command",
    "enemy_no_break"}; cached per model id.
    """
    cache = _template_cache.setdefault("drinfo", {})
    model = str(model or "").lower()
    if model in cache:
        return cache[model]
    info = {"present": False, "hp": None, "command": "",
            "enemy_no_break": False}
    from pathlib import Path as _P
    from . import catalog as catalog_mod
    from .dat import parse_inner_dat
    path = catalog_mod.PROPS_DIR / model[:2] / f"{model}.dat"
    if path.exists() and model:
        try:
            raw = path.read_bytes()
            entries = {e["name"].lower(): e for e in parse_inner_dat(raw)}
            from .bxm import parse as bxm_parse, build_tree
            param = entries.get(f"{model}_param.bxm")
            if param is not None:
                tree = build_tree(bxm_parse(
                    raw[param["offset"]:param["offset"] + param["size"]]))
                stack = [tree]
                while stack:
                    node = stack.pop()
                    if node.name == "EnemyNoBreak" and str(node.value) == "1":
                        info["enemy_no_break"] = True
                    stack.extend(node.children)
            dr = next((e for n, e in entries.items()
                       if n.endswith("_drinfo.bxm")), None)
            if dr is not None:
                info["present"] = True
                tree = build_tree(bxm_parse(
                    raw[dr["offset"]:dr["offset"] + dr["size"]]))
                levels = {}

                def collect(node):
                    if node.name in ("Lv0", "Lv1", "Lv2", "Lv3", "Lv4"):
                        vals = {c.name: c.value for c in node.children}
                        levels[node.name] = vals
                    for c in node.children:
                        collect(c)

                collect(tree)
                if levels.get("Lv0", {}).get("Hp"):
                    info["hp"] = levels["Lv0"]["Hp"]
                for lv in ("Lv1", "Lv2", "Lv3", "Lv4"):
                    cmd = (levels.get(lv, {}) or {}).get("Command") or ""
                    if cmd:
                        info["command"] = cmd
                        break
        except Exception:
            pass
    cache[model] = info
    return info


def cuttable_status(entry, model):
    """Cuttable statement for a model, from its _DRInfo.bxm (see above)."""
    info = drinfo_info(model)
    name = str((entry or {}).get("name", "")).lower()
    tags = " ".join(str(t).lower() for t in (entry or {}).get("tags") or [])
    suffix = " (enemies won't break it)" if info["enemy_no_break"] else ""
    if info["present"]:
        hp = f" HP {info['hp']}" if info["hp"] else ""
        cmd = info["command"] or "break"
        if cmd == "CUTOFF":
            return f"Cuttable - cuts in half (CUTOFF{hp}){suffix}"
        return f"Cuttable - breakable ({cmd}{hp}){suffix}"
    if "cuttable" in name or "cuttable" in tags:
        return "Cuttable (model name says so; no DRInfo)" + suffix
    cat = str((entry or {}).get("category", ""))
    if cat in ("em", "pl", "wp", "it", "et"):
        return "Cuttable: n/a (actor/item model, no DRInfo)"
    return "Not cuttable (no DRInfo)" + suffix


def describe(root):
    """Ordered (label, text) rows for the Prop Details panel."""
    from . import catalog as catalog_mod
    group = str(root.get("mgr_prop", ""))
    index = root.get("mgr_instance")
    catalog_id = root.get("mgr_catalog_id") or group or ""
    entry = catalog_mod.entry_by_id(catalog_id) if catalog_id else None
    name = (root.get("mgr_catalog_name")
            or (entry or {}).get("name") or group or "Unknown")
    children = [c for c in root.children_recursive if c.type == "MESH"
                and not c.get("mgr_prop_root")]
    variants = sum(1 for c in children if c.get("mgr_variant"))
    rows = [
        ("Name", name),
        ("Object", root.name),
        ("Group", f"{group}[{index}]" if index is not None else group),
        ("ID", str(root.get("mgr_id") or "-")),
        ("Cuttable", cuttable_status(entry, catalog_id)),
    ]
    # No breakable-box row here: TreasureBox settings live on ItemInsta
    # pickup units only, never on LY2 props, so Prop Details shows none.
    if entry:
        rows.append(("Category", f"{entry.get('category', '')} / "
                                  f"{entry.get('source', '')}"))
        if entry.get("status") == "ok":
            rows.append(("Mesh", f"{entry.get('verts', 0):,} verts  "
                                  f"{entry.get('tris', 0):,} tris"))
            dims = entry.get("dims") or [0, 0, 0]
            rows.append(("Size", f"{dims[0]:.2f} x {dims[1]:.2f} x "
                                  f"{dims[2]:.2f} m"))
        if entry.get("in_room"):
            rows.append(("In room", f"{entry['in_room']}x"))
        if entry.get("skinned"):
            rows.append(("Rigged", "yes (preview is a static pose)"))
        if entry.get("addable") is False:
            rows.append(("Placeable", "no static mesh"))
    rows.append(("Meshes", f"{len(children)} ({variants} variant"
                            f"{'s' if variants != 1 else ''} hidden)"))
    entries = model_dat_entries(catalog_id)
    if entries:
        mot = [n for n in entries if n.lower().endswith(".mot")]
        col = [n for n in entries if n.lower().endswith("_col.hkx")]
        if mot:
            rows.append(("Animation", ", ".join(mot)))
        if col:
            rows.append(("Collision", "model-side (_col.hkx)"))
    if index is not None:
        inst = template_instance(group, index)
        if inst is not None:
            rows.append(("LY2 raw (template)",
                         f"unknown=0x{inst['unknown']:08X} "
                         f"flags=0x{inst['flags']:08X} "
                         f"hash=0x{inst['hash']:08X}"))
    return rows
