"""Inner DAT container parser."""
import struct


def _cstr(data, off, maxlen):
    raw = data[off:off + maxlen]
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


def parse_inner_dat(data: bytes):
    if data[:3] != b"DAT":
        raise ValueError("not an inner DAT")
    count = struct.unpack_from("<I", data, 4)[0]
    data_off, ext_ptr, name_ptr, size_ptr, meta_ptr = struct.unpack_from("<IIIII", data, 8)
    fixed = struct.unpack_from("<I", data, name_ptr)[0]
    entries = []
    for i in range(count):
        off = struct.unpack_from("<I", data, data_off + 4 * i)[0]
        size = struct.unpack_from("<I", data, size_ptr + 4 * i)[0]
        ext = data[ext_ptr + 4 * i:ext_ptr + 4 * i + 4].decode("ascii", "replace").rstrip("\0")
        name = _cstr(data, name_ptr + 4 + fixed * i, fixed)
        entries.append({"index": i, "name": name, "ext": ext,
                        "offset": off, "size": size})
    return entries
