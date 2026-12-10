"""Minimal SCR container parser for Metal Gear Rising rooms."""
import struct


def parse_scr(data: bytes):
    if data[:4] != b"SCR\0":
        raise ValueError("not an SCR file")
    unknown, model_count, offset_table = struct.unpack_from("<HHI", data, 4)
    offsets = struct.unpack_from(f"<{model_count}I", data, offset_table) if model_count else ()
    models = []
    for i, off in enumerate(offsets):
        data_offset = struct.unpack_from("<I", data, off)[0]
        raw_name = data[off + 4:off + 68].split(b"\0", 1)[0]
        name = raw_name.decode("ascii", errors="replace")
        transform = struct.unpack_from("<9f", data, off + 68)
        models.append({
            "index": i,
            "meta_offset": off,
            "data_offset": data_offset,
            "name": name,
            "pos": transform[0:3],
            "rot": transform[3:6],
            "scale": transform[6:9],
        })
    return {"unknown": unknown, "model_count": model_count,
            "offset_table": offset_table, "models": models}
