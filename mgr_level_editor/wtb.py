"""WTB texture bank reader for the native importer."""
import struct


def parse_wtb(data: bytes):
    if data[:4] != b"WTB\0":
        raise ValueError("not a WTB bank")
    version, count = struct.unpack_from("<II", data, 4)
    off_off, off_size, off_flag, off_hash, off_xpr = struct.unpack_from("<5I", data, 0x0C)

    def table(off):
        return [struct.unpack_from("<I", data, off + 4 * i)[0] for i in range(count)]

    offsets = table(off_off)
    sizes = table(off_size)
    flags = table(off_flag)
    hashes = table(off_hash)
    textures = {}
    for i in range(count):
        textures[hashes[i]] = {"index": i, "offset": offsets[i],
                               "size": sizes[i], "flags": flags[i]}
    return {"version": version, "count": count, "textures": textures}


def dds_bytes(data: bytes, entry):
    return data[entry["offset"]:entry["offset"] + entry["size"]]
