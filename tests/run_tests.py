#!/usr/bin/env python3
"""Run the mgr-level-tools test suite.

    python -X utf8 reversing/addon/tests/run_tests.py [--offline|--blender|--all]

Default runs the offline tests plus a syntax compile check over every Python
script in the addon, these tests, and the level tools. --blender additionally
runs the headless Blender operator/panel test (no Havok exe required; the
compiler is faked). --all is both.

The Blender test exercises the *installed* addon copy (normally a junction to
this source tree, so it always matches; the runner warns when a copied
install has drifted from the source).
"""
import argparse
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from _test_support import ADDON_DIR, ADDON_PKG, GAME_ROOT, LEVEL, TOOLS  # noqa: E402

OFFLINE = [
    "test_project_manifest.py",
    "test_items_offline.py",
    "test_enemies_offline.py",
    "test_catalog_offline.py",
    "test_game_source.py",
    "test_phase_bxm.py",
    "test_ly2_codec.py",
    "test_build_pipeline.py",
    "test_havok_tools.py",
    "test_project_export.py",
    "test_authored_materials.py",
    "test_material_sync.py",
]
BLENDER_TEST = "test_blender_addon.py"


def compile_check():
    roots = [ADDON_PKG, ADDON_DIR / "tools", HERE, TOOLS]
    files = []
    for root in roots:
        files.extend(sorted(root.rglob("*.py")))
    failures = []
    for path in files:
        try:
            compile(path.read_text(encoding="utf-8", errors="replace"),
                    str(path), "exec")
        except SyntaxError as exc:
            failures.append(f"{path}: {exc}")
    print(f"compile check: {len(files)} files, {len(failures)} failures")
    for line in failures:
        print("  SYNTAXERROR", line)
    return not failures


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest().upper()


def installed_addon_dir():
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    return Path(appdata) / "Blender Foundation/Blender/5.3/scripts/addons/mgr_level_editor"


def check_installed_sync():
    installed = installed_addon_dir()
    if installed is None or not (installed / "__init__.py").exists():
        print("WARN: installed addon not found; Blender test will load "
              "whatever Blender has")
        return
    for name in ("__init__.py", "items.py", "newmesh_batch.py"):
        src = ADDON_PKG / name
        dst = installed / name
        if dst.exists() and sha(src) != sha(dst):
            print(f"WARN: installed {name} differs from source; junction the "
                  "AppData folder to the repo or robocopy-sync before the "
                  "Blender test, or expect stale results")
            return
    print("installed addon matches source")


def find_blender(explicit=None):
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    env = os.environ.get("BLENDER_EXE")
    if env:
        candidates.append(Path(env))
    candidates.append(Path(r"E:\SteamLibrary\steamapps\common\Blender\blender.exe"))
    which = shutil.which("blender")
    if which:
        candidates.append(Path(which))
    for cand in candidates:
        if cand.exists():
            return cand
    return None


def run_one(label, cmd, timeout=900):
    print(f"\n=== {label} ===")
    print("RUN", " ".join(str(c) for c in cmd))
    proc = subprocess.run([str(c) for c in cmd], capture_output=True,
                          text=True, cwd=str(GAME_ROOT), timeout=timeout)
    out = (proc.stdout or "") + (proc.stderr or "")
    tail = "\n".join(out.splitlines()[-25:])
    print(tail)
    ok = proc.returncode == 0 and "ALL OK" in out
    print(f"--- {label}: {'PASS' if ok else 'FAIL'} (rc={proc.returncode})")
    return ok


def main(argv=None):
    ap = argparse.ArgumentParser()
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--offline", action="store_true",
                       help="offline tests only (default)")
    group.add_argument("--blender", action="store_true",
                       help="Blender test only")
    group.add_argument("--all", action="store_true", help="offline + Blender")
    ap.add_argument("--blender-exe", default=None)
    ap.add_argument("--no-compile", action="store_true",
                    help="skip the syntax compile check")
    ap.add_argument("--list", action="store_true", help="list tests and exit")
    args = ap.parse_args(argv)

    if args.list:
        print("offline:")
        for name in OFFLINE:
            print(" ", name)
        print("blender:")
        print(" ", BLENDER_TEST)
        return 0

    do_offline = args.all or not args.blender
    do_blender = args.all or args.blender
    results = []

    if not args.no_compile:
        results.append(("compile", compile_check()))

    if do_offline:
        for name in OFFLINE:
            results.append((name, run_one(name, [sys.executable, "-X", "utf8",
                                                  HERE / name])))

    if do_blender:
        check_installed_sync()
        exe = find_blender(args.blender_exe)
        if exe is None:
            print("FAIL blender: blender.exe not found "
                  "(pass --blender-exe or set BLENDER_EXE)")
            results.append(("blender", False))
        else:
            results.append((BLENDER_TEST, run_one(
                BLENDER_TEST,
                [exe, "--background", "--factory-startup", "--python",
                 HERE / BLENDER_TEST], timeout=1200)))

    print("\n=== SUMMARY ===")
    failed = 0
    for label, ok in results:
        print(f"{'PASS' if ok else 'FAIL'} {label}")
        failed += 0 if ok else 1
    print(f"{len(results) - failed}/{len(results)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
