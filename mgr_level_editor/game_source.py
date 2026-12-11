"""Resolve the level's *current* sources for import.

Import used to read extracted snapshots under ``level-structure/work``, which
are only refreshed by hand and therefore drift from what the game actually
loads. This module reads the installed build instead:

* room  -> ``GameData/st3/r301.dat`` (the loose override Build & Install
  writes; the game prefers it over the CPK row), else CPK row ``st3/r301.dat``
* room textures -> ``GameData/st3/r301.dtt`` if present, else CPK row
  ``st3/r301.dtt`` (inner ``r301scr.wtb``)
* phase -> CPK row ``phe/pe01.dat`` (EnemySet / sub / pos / psca / ItemInsta)
* collision preview -> the pristine ``clean_col.xml`` baseline that builds edit
  from (the installed HKX has renumbered shape ids, so it cannot drive edits)

CPK rows are unpacked with the bundled ``cricodecs`` CLI; inner DATs are split
with the addon's own ``dat`` parser. Everything lands in
``work/editor/imported`` keyed by content hash so repeated imports are cheap.

Set ``MGR_LEVEL_IMPORT_SOURCE=WORKSPACE`` (or pass source="WORKSPACE") to fall
back to the old extracted snapshots.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from .dat import parse_inner_dat

ROOT = Path("D:/Games/Metal Gear Rising - Revengeance")
GAME = Path("D:/Games/MGR_ModCopy")
GAMEDATA = GAME / "GameData"

CPK = GAMEDATA / "data001.cpk"
ROOM_LOOSE = GAMEDATA / "st3/r301.dat"
DTT_LOOSE = GAMEDATA / "st3/r301.dtt"

CPK_PHASE = "phe/pe01.dat"
CPK_ROOM = "st3/r301.dat"
CPK_DTT = "st3/r301.dtt"

WORK = ROOT / "reversing/level-structure/work"
CACHE = WORK / "editor/imported"
CLEAN_COL_XML = WORK / "havok/clean_col.xml"
TOOLS = ROOT / "reversing/level-structure/tools"
CRI_HOME = ROOT / "reversing/custom-level/work/pydeps_cri"
CRI = CRI_HOME / "bin/cricodecs.exe"

# Phase files the importer consumes, by inner DAT entry name.
PHASE_FILES = {
    "enemies": "pe01_EnemySet.bxm",
    "sub": "pe01_sub.bxm",
    "trig": "pe01_pos.bxm",
    "psca": "pe01_psca.bxm",
    "trg": "pe01.trg",
}
ROOM_FILES = {"scr": "r301.scr", "ly2": "r301.ly2", "hkx": "r301_0_col.hkx"}


class SourceError(RuntimeError):
    """The installed build (or a workspace snapshot) cannot be read."""


# --- small helpers ---------------------------------------------------------

def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def _sha16(path):
    return _sha(path)[:16]


def _python_exe():
    """A real CPython for helper scripts (Blender 5.x reports its own python)."""
    exe = Path(sys.executable)
    if "blender" in exe.name.lower() and not exe.name.lower().startswith("python"):
        alt = shutil.which("python") or shutil.which("python3")
        if alt:
            return alt
    return str(exe)


def parse_list_json(text):
    """Pull the entries list out of ``cricodecs --list --json`` output."""
    start = text.find("{")
    if start < 0:
        raise SourceError("cricodecs produced no JSON listing")
    doc = json.loads(text[start:])
    return doc.get("items") or []


def select_index(items, wanted):
    """Index of the CPK entry whose archive path equals ``wanted``."""
    for item in items:
        if item.get("path") == wanted:
            return item["index"]
    return None


def unpack_entries(data, names=None):
    """Inner DAT -> {name: bytes}, optionally restricted to ``names``."""
    out = {}
    for entry in parse_inner_dat(data):
        name = entry["name"]
        if names is not None and name not in names:
            continue
        out[name] = data[entry["offset"]:entry["offset"] + entry["size"]]
    return out


def _unpack_file(dat_path, out_dir, names=None):
    """Write selected inner-DAT entries into ``out_dir``; returns name->path."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    data = Path(dat_path).read_bytes()
    written = {}
    for name, blob in unpack_entries(data, names).items():
        path = out_dir / name
        if not path.exists() or path.stat().st_size != len(blob):
            path.write_bytes(blob)
        written[name] = path
    return written


# --- cricodecs -------------------------------------------------------------

_CPK_ITEMS = {}


def _cri(*args, timeout=600):
    if not CRI.exists():
        raise SourceError(f"cricodecs not found: {CRI}")
    env = dict(os.environ)
    existing = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = (str(CRI_HOME) + (os.pathsep + existing if existing else ""))
    proc = subprocess.run([str(CRI), *map(str, args)], capture_output=True,
                          text=True, env=env, timeout=timeout)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip()[-1500:]
        raise SourceError(f"cricodecs {args[0]}: {tail}")
    return proc.stdout


def _cpk_key(cpk):
    stat = Path(cpk).stat()
    return (str(cpk), stat.st_size, stat.st_mtime_ns)


def cpk_items(cpk=None):
    """Cached archive listing for a CPK."""
    cpk = Path(cpk or CPK)
    if not cpk.exists():
        raise SourceError(f"CPK not found: {cpk}")
    key = _cpk_key(cpk)
    if key in _CPK_ITEMS:
        return _CPK_ITEMS[key]
    items = parse_list_json(_cri(cpk, "--list", "--json"))
    _CPK_ITEMS.clear()          # one archive per session is enough
    _CPK_ITEMS[key] = items
    return items


def extract_cpk(cpk, wanted, out):
    """Extract one CPK entry (decompressed) to ``out``."""
    cpk = Path(cpk)
    index = select_index(cpk_items(cpk), wanted)
    if index is None:
        raise SourceError(f"{wanted} not found in {cpk.name}")
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists() and out.stat().st_size:
        return out
    _cri(cpk, "--index", index, "--raw", "-o", out)
    if not out.exists() or not out.stat().st_size:
        raise SourceError(f"cricodecs did not write {out}")
    return out


# --- installed sources -----------------------------------------------------

def _cpk_stamp(cpk=None):
    stat = Path(cpk or CPK).stat()
    return f"{stat.st_size}-{stat.st_mtime_ns}"


def _room_dat():
    if ROOM_LOOSE.exists():
        return ROOM_LOOSE, "loose st3/r301.dat"
    out = CACHE / f"st3_room-{_cpk_stamp()}.dat"
    return extract_cpk(CPK, CPK_ROOM, out), "data001.cpk:st3/r301.dat"


def _room_dtt():
    if DTT_LOOSE.exists():
        return DTT_LOOSE, "loose st3/r301.dtt"
    out = CACHE / f"st3_dtt-{_cpk_stamp()}.dtt"
    return extract_cpk(CPK, CPK_DTT, out), "data001.cpk:st3/r301.dtt"


def _phase_dat():
    out = CACHE / f"phase-{_cpk_stamp()}.dat"
    if not out.exists():
        extract_cpk(CPK, CPK_PHASE, out)
    return out, f"data001.cpk:{CPK_PHASE}"


def _prune_cache(pattern, keep):
    keep_names = {Path(p).name for p in keep}
    for path in CACHE.glob(pattern):
        if path.name in keep_names:
            continue
        if path.is_dir():
            shutil.rmtree(path, ignore_errors=True)
        else:
            try:
                path.unlink()
            except OSError:
                pass


def resolve_room():
    dat, note = _room_dat()
    key = _sha16(dat)
    out = CACHE / f"room-{key}"
    files = _unpack_file(dat, out, set(ROOM_FILES.values()))
    missing = [n for n in ROOM_FILES.values() if n not in files]
    if missing:
        raise SourceError(f"{dat.name} lacks {', '.join(missing)}")
    room = {k: files[v] for k, v in ROOM_FILES.items()}
    room.update({"dat": Path(dat), "source": note, "sha": key})
    _prune_cache("room-*", [out])
    _prune_cache("st3_room-*", [dat])
    _prune_cache("st3_r301*", [])
    return room


def resolve_wtb():
    dtt, note = _room_dtt()
    key = _sha16(dtt)
    out = CACHE / f"dtt-{key}"
    files = _unpack_file(dtt, out, {"r301scr.wtb"})
    wtb = files.get("r301scr.wtb")
    if wtb is None:
        raise SourceError(f"{dtt.name} has no r301scr.wtb")
    _prune_cache("dtt-*", [out])
    _prune_cache("st3_dtt-*", [dtt])
    _prune_cache("st3_r301*", [])
    return {"wtb": wtb, "dtt": Path(dtt), "source": note, "sha": key}


def resolve_phase():
    dat, note = _phase_dat()
    key = _sha16(dat)
    out = CACHE / f"phase-{key}"
    files = _unpack_file(dat, out, set(PHASE_FILES.values()))
    missing = [n for n in PHASE_FILES.values() if n not in files]
    if missing:
        raise SourceError(f"{dat.name} lacks {', '.join(missing)}")
    phase = {k: files[v] for k, v in PHASE_FILES.items()}
    phase.update({"dat": Path(dat), "source": note, "sha": key})
    _prune_cache("phase-*", [dat, out])
    return phase


def resolve_collision():
    """Editable baseline JSON regenerated from clean_col.xml when possible."""
    if CLEAN_COL_XML.exists():
        key = _sha16(CLEAN_COL_XML)
        out = CACHE / f"collision-{key}.json"
        if not out.exists():
            proc = subprocess.run(
                [_python_exe(), str(TOOLS / "hkx_collision_json.py"),
                 "--xml", str(CLEAN_COL_XML), "--out", str(out)],
                capture_output=True, text=True, cwd=str(ROOT))
            if proc.returncode != 0:
                raise SourceError(
                    (proc.stderr or proc.stdout or "").strip()[-1200:])
        return {"json": out, "source": "clean_col.xml baseline", "sha": key}
    fallback = WORK / "editor/collision.json"
    if fallback.exists():
        return {"json": fallback, "source": "workspace collision.json",
                "sha": _sha16(fallback)}
    raise SourceError("no collision baseline (clean_col.xml missing)")


def _newmesh_box_names():
    """Box names regenerated from custom-mesh specs; not CustomBoxes."""
    folder = WORK / "editor/newmesh"
    if not folder.exists():
        return set()
    return {f"_hvk_{p.stem}" for p in folder.glob("*.json")}


def boxes_from_collision(doc, exclude=()):
    """Extract ``_hvk_*`` bodies from a collision JSON as editable boxes."""
    exclude = set(exclude or ())
    boxes = []
    for body in doc.get("bodies") or []:
        name = str(body.get("name") or "")
        if not name.startswith("_hvk_") or name in exclude:
            continue
        volume = next((v for v in body.get("volumes") or []
                       if v.get("center") and v.get("half")), None)
        if volume is None:
            continue
        boxes.append({
            "name": name[len("_hvk_"):] or name,
            "hk_name": name,
            "center": [float(v) for v in volume["center"][:3]],
            "half": [float(v) for v in volume["half"][:3]],
        })
    return boxes


def resolve_boxes(room, converter=None):
    """Custom collision boxes authored by the installed build.

    Builds compile CustomBoxes into the room HKX, so the installed chunk is the
    authority. New-mesh colliders (``_hvk_<spec>``) are excluded because the
    build regenerates them from MGR_CustomGeometry.
    """
    hkx = room.get("hkx") if room else None
    if hkx is None:
        return {"boxes": [], "source": "no room hkx"}
    converter = Path(converter) if converter else None
    if converter is None or not converter.exists():
        return {"boxes": [], "source": "HavokAssetCc not configured; "
                                      "custom boxes not scanned"}
    key = _sha16(hkx)
    doc_path = CACHE / f"boxes-{key}.json"
    if not doc_path.exists():
        xml_path = CACHE / f"boxes-{key}.xml"
        proc = subprocess.run([str(converter), str(hkx), str(xml_path)],
                              capture_output=True, text=True, cwd=str(ROOT))
        if proc.returncode != 0 or not xml_path.exists():
            raise SourceError("HavokAssetCc could not read "
                              f"{Path(hkx).name}")
        proc = subprocess.run(
            [_python_exe(), str(TOOLS / "hkx_collision_json.py"),
             "--xml", str(xml_path), "--out", str(doc_path)],
            capture_output=True, text=True, cwd=str(ROOT))
        if proc.returncode != 0:
            raise SourceError((proc.stderr or proc.stdout or "").strip()[-1200:])
    doc = json.loads(doc_path.read_text(encoding="utf-8"))
    boxes = boxes_from_collision(doc, _newmesh_box_names())
    _prune_cache("boxes-*", [doc_path])
    return {"boxes": boxes, "source": f"installed {Path(hkx).name}",
            "sha": key}


# --- workspace (legacy) ----------------------------------------------------

WORKSPACE = {
    "scr": WORK / "rooms/r301.dat/r301.scr",
    "wtb": WORK / "rooms/r301.dtt/r301scr.wtb",
    "ly2": WORK / "rooms/clean_r301/r301.ly2",
    "enemies": WORK / "editor/phase_edited/pe01_EnemySet.bxm",
    "sub": WORK / "editor/phase_edited/pe01_sub.bxm",
    "trig": WORK / "editor/phase_edited/pe01_pos.bxm",
    "psca": WORK / "editor/phase_edited/pe01_psca.bxm",
    "trg": WORK / "editor/phase_edited/pe01.trg",
    "items": WORK / "phase_current/pe01.dat",
    "collision": WORK / "editor/collision.json",
}


def _workspace():
    missing = [str(p) for p in WORKSPACE.values()
               if p.suffix in (".scr", ".ly2", ".bxm", ".dat", ".json")
               and not p.exists()]
    if missing:
        raise SourceError("workspace snapshot missing: " + ", ".join(missing))
    paths = dict(WORKSPACE)
    room = {"scr": paths["scr"], "ly2": paths["ly2"], "wtb": paths["wtb"],
            "source": "workspace snapshots"}
    phase = {k: paths[k] for k in ("enemies", "sub", "trig", "psca", "trg")}
    phase.update({"dat": paths["items"], "source": "workspace snapshots"})
    return {"origin": "workspace", "room": room, "phase": phase,
            "wtb": {"wtb": paths["wtb"], "source": "workspace snapshots"},
            "collision": {"json": paths["collision"],
                          "source": "workspace collision.json"},
            "report": ["source: workspace snapshots (may be stale)"],
            "paths": paths}


def resolve(source="INSTALLED", converter=None):
    """Return import paths for the installed build or the legacy snapshots."""
    if str(source).upper() == "WORKSPACE":
        return _workspace()

    if not CPK.exists() and not ROOM_LOOSE.exists():
        raise SourceError(f"no installed build: {CPK} and {ROOM_LOOSE} missing")

    room = resolve_room()
    wtb = resolve_wtb()
    phase = resolve_phase()
    collision = resolve_collision()
    try:
        boxes = resolve_boxes(room, converter)
    except Exception as exc:
        print(f"MGR import: custom collision box scan failed: {exc}")
        boxes = {"boxes": [], "source": f"not scanned: {exc}"}
    room["wtb"] = wtb["wtb"]

    report = [
        f'room: {room["source"]} ({room["sha"]}, scr+ly2)',
        f'textures: {wtb["source"]} ({wtb["sha"]})',
        f'phase: {phase["source"]} ({phase["sha"]})',
        f'collision: {collision["source"]} ({collision["sha"]})',
        f'custom boxes: {len(boxes["boxes"])} ({boxes["source"]})',
    ]
    return {
        "origin": "installed",
        "room": room,
        "wtb": wtb,
        "phase": phase,
        "collision": collision,
        "boxes": boxes,
        "report": report,
        "paths": {
            "scr": room["scr"], "ly2": room["ly2"], "wtb": wtb["wtb"],
            **{k: phase[k] for k in ("enemies", "sub", "trig", "psca", "trg")},
            "items": phase["dat"],
            "collision": collision["json"],
        },
    }
