"""Phase marker parsing/editing (EnemySet, SubPhase spawns, TriggerPos)."""
from .bxm import parse, build_tree, serialize, find


def _attrs(node):
    return {k: v for k, v in node.attrs}


def _set_attr(node, key, value):
    for i, (k, _v) in enumerate(node.attrs):
        if k == key:
            node.attrs[i] = (key, value)
            return
    node.attrs.append((key, value))


def _child(node, name):
    return next((c for c in node.children if c.name == name), None)


# Enemy SetInfo Id -> catalog model id (visual preview only; never exported).
# Verified against catalog names: 131392=0x20140 -> em0140 (Green Cyborg /
# soldier1), 131125=0x20035 -> em0035 (Desperado Gekko), 131200=0x20080 ->
# em0080 (Desperado GRAD), 131440=0x20170 -> em0170 (Heavy/Berserker).
ENEMY_MODEL_BY_ID = {
    "131120": "em0030",  # Green Gekko
    "131125": "em0035",  # Gekko (Desperado)
    "131185": "em0071",  # flier record (Desperado Mastiff body)
    "131200": "em0080",  # GRAD
    "131392": "em0140",  # soldier1 / Green Cyborg
    "131394": "em0142",  # Tan Cyborg
    "131396": "em0144",  # Desperado Cyborg (gun/shield by group+SetType)
    "131440": "em0170",  # hammer / Heavy Berserker
    "131184": "em0070",  # Raptor record (yellow gorilla notes)
}

ENEMY_LABEL_BY_ID = {
    "131120": "Gekko",
    "131125": "Gekko",
    "131185": "Flier",
    "131200": "GRAD",
    "131392": "Soldier 1",
    "131394": "Soldier (tan)",
    "131396": "Cyborg gunner",
    "131440": "Hammer berserker",
    "131184": "Raptor",
}


def enemy_model_for(enemy_id, set_type=""):
    """Catalog model id for a SetInfo Id ('' when unknown).

    Formula fallback: ids in the 0x20000 block encode the model directly
    (0x20140 -> em0140), which matches every verified record above.
    """
    key = str(enemy_id or "").strip()
    if key in ENEMY_MODEL_BY_ID:
        return ENEMY_MODEL_BY_ID[key]
    try:
        value = int(key, 0)
    except (TypeError, ValueError):
        return ""
    if 0x20000 <= value < 0x21000:
        return f"em{value & 0xFFFF:04x}"
    return ""


def enemy_label(enemy_id, set_type=""):
    key = str(enemy_id or "").strip()
    label = ENEMY_LABEL_BY_ID.get(key, "")
    if key == "131396" and str(set_type) == "1":
        label = "Cyborg gunner (gun)"
    return label or f"Enemy {key}"


def _iter_enemies(node, group=None, corps=-1):
    if node.name == "Corps":
        corps += 1
    if node.name == "GroupList":
        group = _attrs(node).get("name", "")
    if node.name == "SetInfo":
        yield node, group or "", corps
    for child in node.children:
        yield from _iter_enemies(child, group, corps)


def read_enemies(data):
    parsed = parse(data)
    tree = build_tree(parsed)
    out = []
    for i, (node, group, corps) in enumerate(_iter_enemies(tree)):
        a = _attrs(node)
        try:
            pos = [float(v) for v in a.get("Trans", "").split()]
        except ValueError:
            pos = [0.0, 0.0, 0.0]
        try:
            group_index = int(group.rsplit("_", 1)[-1])
        except ValueError:
            group_index = -1
        try:
            rot = float(a.get("Rotation") or 0.0)
        except ValueError:
            rot = 0.0
        out.append({"index": i, "id": a.get("Id", ""), "type": a.get("SetType", ""),
                    "pos": pos, "rot": rot, "corps": corps, "group": group,
                    "group_index": group_index,
                    "model": enemy_model_for(a.get("Id", ""), a.get("SetType", "")),
                    "label": enemy_label(a.get("Id", ""), a.get("SetType", ""))})
    return out


def write_enemies(data, edits):
    parsed = parse(data)
    tree = build_tree(parsed)
    for i, (node, _path) in enumerate(find(tree, lambda n: n.name == "SetInfo")):
        if i in edits:
            _set_attr(node, "Trans", " ".join(f"{v:.6f}" for v in edits[i]))
    return serialize(tree, template=parsed)


def read_spawns(data):
    parsed = parse(data)
    tree = build_tree(parsed)
    out = []
    for i, (node, _path) in enumerate(find(tree, lambda n: n.name == "SubPhase")):
        pp = _child(node, "PlayerPos")
        if pp is None:
            continue
        try:
            pos = [float(v) for v in pp.value.split()]
        except ValueError:
            pos = [0.0, 0.0, 0.0]
        # PlayerPos is "x y z [yaw_degrees]"; a missing yaw means 0.
        yaw = float(pos[3]) if len(pos) > 3 else 0.0
        out.append({"index": i, "name": _attrs(node).get("name", ""),
                    "pos": pos, "yaw": yaw})
    return out


def write_spawns(data, edits):
    parsed = parse(data)
    tree = build_tree(parsed)
    for i, (node, _path) in enumerate(find(tree, lambda n: n.name == "SubPhase")):
        pp = _child(node, "PlayerPos")
        if pp is not None and i in edits:
            values = [float(v) for v in edits[i]]
            if len(values) == 3:
                # Keep the stored yaw (4th float) when only moving the spawn.
                try:
                    existing = [float(v) for v in pp.value.split()]
                except ValueError:
                    existing = []
                if len(existing) > 3:
                    values += existing[3:]
            pp.value = " ".join(f"{v:.6f}" for v in values)
    return serialize(tree, template=parsed)


def _trigger_leaves(tree):
    """(index, node) for leaf TriggerPos nodes that carry eX/eY/eZ fields.

    The file nests one container TriggerPos around the leaves; the container
    is skipped but leaf indices keep their position in the full enumeration
    so markers imported from older scenes keep matching their records.
    """
    out = []
    for i, (node, _path) in enumerate(find(tree, lambda n: n.name == "TriggerPos")):
        if _child(node, "eX") is not None:
            out.append((i, node))
    return out


def read_triggers(data):
    parsed = parse(data)
    tree = build_tree(parsed)
    out = []
    for i, node in _trigger_leaves(tree):
        vals = {}
        for key in ("eId", "eX", "eY", "eZ", "eW"):
            c = _child(node, key)
            vals[key] = c.value if c is not None else "0"
        try:
            pos = [float(vals["eX"]), float(vals["eY"]), float(vals["eZ"])]
        except ValueError:
            pos = [0.0, 0.0, 0.0]
        try:
            yaw = float(vals["eW"] or 0.0)
        except ValueError:
            yaw = 0.0
        out.append({"index": i, "id": vals["eId"], "pos": pos, "yaw": yaw})
    return out


def write_triggers(data, edits):
    parsed = parse(data)
    tree = build_tree(parsed)
    for i, node in _trigger_leaves(tree):
        if i not in edits:
            continue
        pos = edits[i]
        for key, val in zip(("eX", "eY", "eZ"), pos):
            c = _child(node, key)
            if c is not None:
                c.value = f"{val:.6f}"
    return serialize(tree, template=parsed)
