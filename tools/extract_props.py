#!/usr/bin/env python3
"""Extract LY2 prop DAT (mesh) and DTT (textures) files into the catalog cache."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
GAME = Path("D:/Games/MGR_ModCopy")
CRI_HOME = ROOT / "reversing/custom-level/work/pydeps_cri"
CRI = CRI_HOME / "bin/cricodecs.exe"
CPK = GAME / "GameData/data001.cpk"
OUT = ROOT / "reversing/addon/catalog/props"

sys.path.insert(0, str(ROOT / "reversing/level-structure/tools"))
from parse_ly2 import parse_ly2  # noqa: E402


def main():
    groups = parse_ly2(Path(sys.argv[1]).read_bytes())["groups"]
    env = dict(os.environ)
    env["PYTHONPATH"] = str(CRI_HOME)
    listing = subprocess.run([str(CRI), str(CPK), "--list"], env=env,
                             capture_output=True, text=True, check=True).stdout
    rows = {}
    for line in listing.splitlines():
        if ": " in line:
            idx, name = line.split(": ", 1)
            try:
                rows[name.strip().lower()] = int(idx)
            except ValueError:
                pass
    done = 0
    for g in groups:
        name = g["name"]
        cat = name[:2].lower()
        for ext in ("dat", "dtt"):
            key = f"{cat}/{name}.{ext}".lower()
            if key not in rows:
                continue
            dst = OUT / cat / f"{name}.{ext}"
            if dst.exists() and dst.stat().st_size:
                continue
            dst.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run([str(CRI), str(CPK), "--index", str(rows[key]), "--raw",
                            "-o", str(dst)], env=env, check=True, capture_output=True)
            done += 1
    print(f"extracted {done} prop files into {OUT}")


if __name__ == "__main__":
    raise SystemExit(main())
