#!/usr/bin/env python3
"""Sharing-preserving BXM reader/writer.

The stock XML->BXM writer emits one data pair per node and loses the string
sharing of the original files.  This module keeps the original string pool
order and data-pair table, appends only genuinely new entries, and reproduces
the node-table layout used by the game, so an unmodified tree round-trips
byte-for-byte and a tree edit changes only what it must.
"""
import copy
import struct
import sys

MAGIC = b"BXM\x00"
XML_MAGIC = b"XML\x00"


def decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1")


class Node:
    __slots__ = ("name", "value", "attrs", "children", "orig")

    def __init__(self, name="", value="", attrs=None, children=None):
        self.name = name
        self.value = value
        self.attrs = list(attrs or [])
        self.children = list(children or [])
        self.orig = None

    def __repr__(self):
        return f"Node({self.name!r}, {self.value!r}, attrs={self.attrs!r}, children={len(self.children)})"

    def clone(self):
        return copy.deepcopy(self)


def _cstr(pool: bytes, offset: int) -> str:
    if offset < 0:
        return ""
    end = pool.find(b"\x00", offset)
    if end < 0:
        end = len(pool)
    return decode_bytes(pool[offset:end])


def parse(data: bytes):
    """Parse a BXM/XML-binary file into header fields, node entries, pairs, pool."""
    if len(data) < 0x10 or data[:4] not in (MAGIC, XML_MAGIC):
        raise ValueError("not a BXM/XML file")
    magic = data[:4]
    flags, node_count, data_count, data_size = struct.unpack_from(">ihhi", data, 4)
    pos = 0x10
    nodes = []
    for _ in range(node_count):
        nodes.append(list(struct.unpack_from(">hhhh", data, pos)))
        pos += 8
    pairs = []
    for _ in range(data_count):
        pairs.append(tuple(struct.unpack_from(">hh", data, pos)))
        pos += 4
    pool = data[pos:pos + data_size]
    if pos + data_size != len(data):
        raise ValueError(f"size mismatch: tables+pool={pos + data_size} file={len(data)}")
    return {"magic": magic, "flags": flags, "nodes": nodes, "pairs": pairs, "pool": pool}


def pool_tokens(pool: bytes):
    """Raw byte tokens in pool order (the pool is a clean token table)."""
    tokens = []
    i = 0
    while i < len(pool):
        end = pool.find(b"\x00", i)
        if end < 0:
            end = len(pool)
        tokens.append(pool[i:end])
        i = end + 1
    return tokens


def build_tree(parsed):
    """Rebuild the logical element tree from raw node entries."""
    pool = parsed["pool"]
    pairs = parsed["pairs"]
    raw_nodes = []
    for index, (child_count, first_child, attr_count, data_index) in enumerate(parsed["nodes"]):
        name = _cstr(pool, pairs[data_index][0]) if data_index >= 0 else ""
        value = _cstr(pool, pairs[data_index][1]) if data_index >= 0 else ""
        attrs = []
        for j in range(attr_count):
            aname = _cstr(pool, pairs[data_index + 1 + j][0])
            aval = _cstr(pool, pairs[data_index + 1 + j][1])
            attrs.append((aname, aval))
        raw_nodes.append(Node(name, value, attrs))
    for index, node in enumerate(raw_nodes):
        node.orig = index
    for index, (child_count, first_child, _attr, _di) in enumerate(parsed["nodes"]):
        if child_count <= 0:
            continue
        first = raw_nodes[first_child]
        stop = parsed["nodes"][first_child][1]
        raw_nodes[index].children = [first] + [raw_nodes[j] for j in range(first_child + 1, stop)]
    return raw_nodes[0]


def flatten(root):
    out = []

    def walk(n):
        out.append(n)
        for c in n.children:
            walk(c)

    walk(root)
    return out


def serialize(root, template=None):
    """Serialize a tree, preserving template pool/pair sharing when given."""
    if template is not None:
        tokens = pool_tokens(template["pool"])
        base_pairs = list(template["pairs"])
        flags = template["flags"]
        magic = template.get("magic", MAGIC)
    else:
        tokens = []
        base_pairs = []
        flags = 0
        magic = MAGIC

    offsets = {}
    decoded_first = {}
    cur = 0
    for raw in tokens:
        offsets[raw] = cur
        decoded_first.setdefault(decode_bytes(raw), cur)
        cur += len(raw) + 1

    def intern(s):
        if not s:
            return -1
        if s in decoded_first:
            return decoded_first[s]
        nonlocal cur
        raw = s.encode("utf-8")
        decoded_first[s] = cur
        tokens.append(raw)
        cur += len(raw) + 1
        return decoded_first[s]

    pairs = list(base_pairs)
    pair_index = {p: i for i, p in enumerate(pairs)}

    def intern_pair(name, value):
        key = (intern(name), intern(value))
        if key not in pair_index:
            pair_index[key] = len(pairs)
            pairs.append(key)
        return pair_index[key]

    node_infos = []
    info_nodes = []
    index_of = {}

    def add(node):
        idx = len(node_infos)
        group = [intern_pair(node.name, node.value)]
        for k, v in node.attrs:
            group.append(intern_pair(k, v))
        data_index = None
        if len(group) == 1:
            data_index = group[0]
        else:
            keys = [pairs[i] for i in group]
            for start in range(0, len(pairs) - len(group) + 1):
                if pairs[start:start + len(group)] == keys:
                    data_index = start
                    break
            if data_index is None:
                data_index = len(pairs)
                pairs.extend(keys)
        node_infos.append([len(node.children), -1, len(node.attrs), data_index])
        info_nodes.append(node)
        index_of[id(node)] = idx
        return idx

    add(root)
    for child in root.children:
        add(child)
    for child in root.children:
        _add_children(child, add)

    parent_of = {}
    for node in flatten(root):
        for child in node.children:
            parent_of[id(child)] = node
    orig_to_new = {n.orig: index_of[id(n)] for n in info_nodes if n.orig is not None}
    old_count = len(template["nodes"]) if template is not None else 0
    for info, node in zip(node_infos, info_nodes):
        if info[0] > 0:
            info[1] = index_of[id(node.children[0])]
            continue
        parent = parent_of.get(id(node))
        if parent is not None and parent.children and parent.children[0] is node:
            # First child: must delimit the sibling run for the parser.
            info[1] = index_of[id(node)] + len(parent.children)
        elif node.orig is not None and template is not None:
            old_fc = template["nodes"][node.orig][1]
            info[1] = orig_to_new.get(old_fc, len(node_infos)) if old_fc >= 0 else old_fc
        else:
            info[1] = -1
    # New non-first leaves get the next children-block start, like the original writer.
    block_starts = sorted(info[1] for info in node_infos if info[0] > 0)
    import bisect
    for info in node_infos:
        if info[0] == 0 and info[1] == -1:
            j = bisect.bisect_right(block_starts, node_infos.index(info))
            info[1] = block_starts[j] if j < len(block_starts) else len(node_infos)

    pool = bytearray()
    for raw in tokens:
        pool += raw + b"\x00"

    out = bytearray(magic)
    out += struct.pack(">ihhi", flags, len(node_infos), len(pairs), len(pool))
    for info in node_infos:
        out += struct.pack(">hhhh", *info)
    for a, b in pairs:
        out += struct.pack(">hh", a, b)
    out += pool
    return bytes(out)


def _add_children(node, add):
    for child in node.children:
        add(child)
    for child in node.children:
        _add_children(child, add)


def find(root, predicate, path=()):
    """Yield (node, path) for every node matching predicate."""
    if predicate(root):
        yield root, path
    for i, child in enumerate(root.children):
        yield from find(child, predicate, path + (i,))


def info_records(root):
    return [c for c in root.children if c.name == "Info"]


def clear_orig(node):
    node.orig = None
    for child in node.children:
        clear_orig(child)


def clone_info_record(record, name=None, phase=None):
    """Deep-copy an Info record, retarget Name/PhaseNo, and detach from source."""
    rec = record.clone()
    clear_orig(rec)
    for child in rec.children:
        if child.name == "Name" and name is not None:
            child.value = name
        elif child.name == "PhaseNo" and phase is not None:
            child.value = phase
    return rec


def insert_info_record(root, position, record):
    root.children.insert(position, record)
    return record


def selftest(path):
    data = open(path, "rb").read()
    parsed = parse(data)
    tree = build_tree(parsed)
    out = serialize(tree, parsed)
    print(f"roundtrip identical: {out == data} ({len(data)} -> {len(out)} bytes)")
    if out != data:
        for i, (a, b) in enumerate(zip(data, out)):
            if a != b:
                print(f"first diff at 0x{i:x}: {a:02x} != {b:02x}")
                break
        return 1
    infos = info_records(tree)
    print(f"records: {len(infos)} names: {[r.children[0].value for r in infos[:4]]}")
    return 0


def main(argv):
    if len(argv) < 2:
        print("usage: bxm_edit.py <file.bxm> [--selftest]", file=sys.stderr)
        return 1
    if "--selftest" in argv:
        return selftest(argv[1])
    print("nothing to do; use --selftest or import as a library", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
