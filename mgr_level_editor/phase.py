"""Phase marker parsing/editing (EnemySet, SubPhase spawns, TriggerPos)."""
from .bxm import (Node, build_tree, clear_orig, find, parse, serialize)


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
    # The enemy-class test is the high nibble, not a 0x20000..0x20FFF range:
    # 0x21010 is the Gun Camera (em1010) and 0x2D000 is emd000.
    if (value & 0xF0000) == 0x20000:
        return f"em{value & 0xFFFF:04x}"
    return ""


def enemy_label(enemy_id, set_type=""):
    key = str(enemy_id or "").strip()
    label = ENEMY_LABEL_BY_ID.get(key, "")
    if key == "131396" and str(set_type) == "1":
        label = "Cyborg gunner (gun)"
    return label or f"Enemy {key}"


def _iter_enemies(tree):
    """Yield (SetInfo node, group name, corps index) in document order.

    Corps indices must be cumulative across sibling Corps nodes, so the
    counter lives outside the recursion.
    """
    state = {"corps": -1}

    def walk(node, group=""):
        if node.name == "Corps":
            state["corps"] += 1
        if node.name == "GroupList":
            group = _attrs(node).get("name", "")
        if node.name == "SetInfo":
            yield node, group, state["corps"]
        for child in node.children:
            yield from walk(child, group)

    yield from walk(tree)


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
        set_no = -1
        for child in node.children:
            if child.name == "SetNo":
                try:
                    set_no = int(str(child.value).strip() or 0)
                except ValueError:
                    set_no = -1
                break
        out.append({"index": i, "src": i, "id": a.get("Id", ""),
                    "type": a.get("SetType", ""), "pos": pos, "rot": rot,
                    "corps": corps, "group": group,
                    "group_index": group_index,
                    "set_no": set_no,
                    "hp": a.get("Hp", "-1"),
                    "set_flag": a.get("SetFlag", "0"),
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


# ---------------------------------------------------------------------------
# Enemy spawn authoring (add / update / delete SetInfo records)
# ---------------------------------------------------------------------------

def _group_index(name):
    try:
        return int(str(name).rsplit("_", 1)[-1])
    except (TypeError, ValueError):
        return -1


def _setinfo_nodes(tree):
    """Every SetInfo with the GroupList/EnemyList that contains it."""
    out = []
    state = {"corps": -1}

    def walk(node, group_node=None, group_name="", enemy_list=None):
        if node.name == "Corps":
            state["corps"] += 1
        if node.name == "GroupList":
            group_node = node
            group_name = _attrs(node).get("name", "")
            enemy_list = None
            for child in node.children:
                if child.name == "diffInfo":
                    enemy_list = next(
                        (c for c in child.children if c.name == "EnemyList"),
                        None)
                    if enemy_list is not None:
                        break
        if node.name == "SetInfo":
            out.append({"index": len(out), "node": node,
                        "corps": state["corps"], "group": group_name,
                        "group_index": _group_index(group_name),
                        "group_node": group_node,
                        "enemy_list": enemy_list})
        for child in node.children:
            walk(child, group_node, group_name, enemy_list)

    walk(tree)
    return out


def _group_flag(group_node):
    if group_node is None:
        return 0
    for child in group_node.children:
        if child.name != "Setting":
            continue
        for key, value in child.attrs:
            if key == "Flag":
                try:
                    return int(str(value).strip(), 0)
                except ValueError:
                    return 0
        break
    return 0


def read_enemy_groups(data):
    """Groups that already hold SetInfo records (the spawnable templates)."""
    tree = build_tree(parse(data))
    groups = {}
    for info in _setinfo_nodes(tree):
        key = (info["corps"], info["group_index"])
        group = groups.setdefault(key, {
            "corps": info["corps"],
            "group": info["group"],
            "group_index": info["group_index"],
            "key": f'{info["corps"]}:{info["group_index"]}',
            "flag": _group_flag(info["group_node"]),
            "count": 0,
            "set_nos": [],
        })
        group["count"] += 1
        set_no = -1
        for child in info["node"].children:
            if child.name == "SetNo":
                try:
                    set_no = int(str(child.value).strip() or 0)
                except ValueError:
                    set_no = -1
                break
        if set_no >= 0:
            group["set_nos"].append(set_no)
    out = list(groups.values())
    out.sort(key=lambda g: (g["corps"], g["group_index"]))
    return out


def _num(value):
    text = f"{float(value):.6f}".rstrip("0").rstrip(".")
    return text if text not in ("-0", "") else "0"


def _vec_text(pos):
    return " ".join(_num(v) for v in pos[:3])


def _same_vec(text, pos):
    try:
        values = [float(v) for v in str(text or "").split()[:3]]
    except ValueError:
        return False
    return len(values) == 3 and all(abs(a - b) <= 1e-5
                                    for a, b in zip(values, pos[:3]))


def _same_num(text, value):
    try:
        existing = float(str(text).strip() or 0.0)
    except ValueError:
        return False
    return abs(existing - float(value)) <= 1e-5


def _int_text(value, default=None):
    if value is None or value == "":
        return default
    try:
        return str(int(str(value), 0))
    except (TypeError, ValueError):
        return default


def _update_enemy_record(node, record):
    """Apply marker edits to one base SetInfo, leaving unknown fields alone."""
    attrs = dict(node.attrs)
    ident = _int_text(record.get("id"))
    if ident is not None and ident != str(attrs.get("Id", "")).strip():
        _set_attr(node, "Id", ident)
    settype = _int_text(record.get("type"))
    if (settype is not None
            and settype != str(attrs.get("SetType", "")).strip()):
        _set_attr(node, "SetType", settype)
    pos = record.get("pos")
    if pos is not None and not _same_vec(attrs.get("Trans"), pos):
        # Existing VR edits move only Trans; TransL/InitialPos stay as the
        # authored originals (the current working exporter does the same).
        _set_attr(node, "Trans", _vec_text(pos))
    rot = record.get("rot")
    if rot is not None and not _same_num(attrs.get("Rotation"), rot):
        _set_attr(node, "Rotation", _num(rot))
    hp = _int_text(record.get("hp"))
    if hp is not None and hp != str(attrs.get("Hp", "")).strip():
        _set_attr(node, "Hp", hp)


def _set_setno(node, value):
    for child in node.children:
        if child.name == "SetNo":
            child.value = str(value)
            return
    node.children.append(Node("SetNo", str(value)))


def _fill_enemy_record(node, record, set_no):
    """Fill a cloned template with a new enemy's spawn fields."""
    ident = _int_text(record.get("id"))
    if ident is None:
        raise ValueError("new enemy is missing an Id")
    pos = record.get("pos")
    if pos is None or len(pos) < 3:
        raise ValueError("new enemy is missing a position")
    settype = _int_text(record.get("type"), "0")
    rot = record.get("rot")
    hp = _int_text(record.get("hp"))
    _set_attr(node, "Id", ident)
    _set_attr(node, "SetType", settype)
    _set_attr(node, "Trans", _vec_text(pos))
    _set_attr(node, "TransL", _vec_text(pos))
    _set_attr(node, "InitialPos", _vec_text(pos))
    _set_attr(node, "Rotation", _num(rot if rot is not None else 0.0))
    if hp is not None:
        _set_attr(node, "Hp", hp)
    _set_setno(node, set_no)


def write_enemy_records(data, records, drop_missing=False):
    """Apply marker records to a pristine EnemySet blob.

    ``records`` entries carry ``src`` (base index, -1 for new), ``id``,
    ``type``, ``pos`` (game x/y-up/z), ``rot`` (radians), ``hp`` and, for new
    records, ``corps``/``group_index`` plus an optional ordering ``seq``.

    Every call starts from the pristine base, so repeated builds are
    idempotent: existing records are updated in place, deleted records are
    dropped, and new records are appended once.
    """
    parsed = parse(data)
    tree = build_tree(parsed)
    nodes = _setinfo_nodes(tree)
    by_src = {}
    for record in records:
        try:
            src = int(record.get("src", -1))
        except (TypeError, ValueError):
            src = -1
        if src >= 0:
            by_src[src] = record

    templates = {}
    setno_max = {}
    for info in nodes:
        key = (info["corps"], info["group_index"])
        if info["enemy_list"] is not None:
            templates[key] = info
        peak = -1
        for child in info["node"].children:
            if child.name == "SetNo":
                try:
                    peak = max(peak, int(str(child.value).strip() or 0))
                except ValueError:
                    pass
                break
        setno_max[key] = max(setno_max.get(key, -1), peak)

    for info in nodes:
        record = by_src.get(info["index"])
        if record is None:
            if drop_missing and info["enemy_list"] is not None:
                info["enemy_list"].children.remove(info["node"])
            continue
        _update_enemy_record(info["node"], record)

    base_count = len(nodes)
    new_records = []
    for record in records:
        try:
            src = int(record.get("src", -1))
        except (TypeError, ValueError):
            src = -1
        if src < 0 or src >= base_count:
            new_records.append((record, src))
    new_records.sort(key=lambda item: (int(item[0].get("seq", 0)), item[1]))

    by_name = {}
    for key, info in templates.items():
        by_name.setdefault(info["group"], []).append(key)
    for record, _src in new_records:
        try:
            corps = int(record.get("corps", -1))
            group_index = int(record.get("group_index", -1))
        except (TypeError, ValueError):
            corps, group_index = -1, -1
        key = (corps, group_index)
        if key not in templates:
            matches = by_name.get(str(record.get("group", "")), [])
            if len(matches) == 1:
                key = matches[0]
            else:
                raise ValueError(
                    f'no enemy template for group {record.get("group")!r} '
                    f'({corps}:{group_index})')
        template = templates[key]
        next_no = setno_max.get(key, -1) + 1
        if next_no > 15:
            raise ValueError(
                f'group {template["group"]} already has 16 enemy slots')
        node = template["node"].clone()
        clear_orig(node)
        _fill_enemy_record(node, record, next_no)
        template["enemy_list"].children.append(node)
        setno_max[key] = next_no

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
