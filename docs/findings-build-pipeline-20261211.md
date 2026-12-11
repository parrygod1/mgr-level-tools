# Unified build pipeline + Havok wiring (2026-12-11)

Status: implemented and offline-verified. Addon v0.2.5, uncommitted.

## What changed

**Build & Install now runs every scene-wide export**, in order:

```text
export_wmb        (WMB collection)
export_ly2
export_phase
export_items      (MGR_Items)
export_collision  (Collision or CustomBoxes)   <- new in the chain
```

`export_new_mesh` is no longer a button: every mesh in the `MGR_CustomGeometry`
collection (sibling of the imported room `MGR_Level`) is exported by Build &
Install using the object name, and specs for removed meshes are pruned.

**Collision is rebuilt from the scene on every build:**

```text
clean_col.xml + collision_edits.json -> col_edits.xml   (hkx_apply_collision_edits --strict)
col_edits.xml + newmesh boxes        -> col_final.xml   (add_boxes_from_json --out-xml)
col_final.xml                        -> col_final.hkx   (HavokAssetCc -g)
```

- Output goes to `work/build/collision/`; `custom_level.hkx` is only a fallback
  when no edits exist (`--no-collision` keeps the old chunk).
- The baseline is always pristine, so repeated builds are idempotent: hull
  moves are absolute, boxes are re-added from `CustomBoxes`.
- `stamp.json` stores an input fingerprint (baseline + edits + boxes + converter
  size/mtime); unchanged inputs skip the compile.
- `--strict` refuses hull edits whose collision JSON entry has `direct: false`
  (Mopp-backed) instead of producing the blue-grid-wall failure.
- Duplicate box names abort the box step; `--skip-existing` opts out.

**Havok path is an addon preference** (preference only, no scene property):

```text
Addon Preferences -> MGR Level Editor -> HavokAssetCc.exe
default: reversing/level-structure/work/havok/HavokAssetCc.exe
```

The build stops before exporting if collision collections exist and the path is
missing. `build_scene.py --havok-exe` receives the resolved path.

## Parallel stages

`build_scene.py` detects `os.cpu_count()` / `multiprocessing.cpu_count()`,
caps at 4 stages, and overlaps independent subprocess stages:

- phase CPK staging runs while the room (collision + SCR + loose `.dat`) is
  rebuilt; the CPK install still happens after both finish
- SCR model merge runs while the collision XML chain compiles

Blender export operators stay sequential: they are ~0.18 s total (`wmb` 0.002,
`ly2` 0.016, `phase` 0.148, `items` 0.008, `collision` 0.004) and `bpy` is not
thread-safe, so threading them would only add risk. `--jobs N` overrides the
detection, `--jobs 1` forces serial.

## Migration (decision A: preserve baked boxes)

`custom_level.xml` had 7 `_hvk_*` bodies but the scene only knew
`_hvk_ground_road5`. `tools/migrate_custom_boxes.py` recreated the six legacy
boxes (`_hvk_col_0095/0096/0097/0123/0124/0125`) as editable cubes in
`CustomBoxes`, so the scene remains the source of truth.

`work/editor/collision.json` was also regenerated from `clean_col.xml`
(29 bodies / 173 volumes / 7 direct) and re-imported, so the `Collision`
collection no longer carries the baked box hulls as duplicates.

Backup of the pre-migration scene:
`C:\Users\Desktop\AppData\Local\Temp\opencode\r301_custom_v7.blend.bak`
and `collision.json.bak` next to it.

## Verification

```text
build_collision -> col_final.hkx 110263 bytes
  rigid bodies 36, _hvk_* names 7 (legacy six + ground_road5)
  second call -> cached
  empty edits -> no compile, fallback returned
  non-direct hull edit -> strict abort (rc 1)
  HavokAssetCc round-trip of col_final.hkx -> valid XML, 7 _hvk_ bodies
box adder: 7 boxes; duplicate names -> rc 1; --skip-existing -> 0 boxes
orchestration: phase staging overlapped room staging; install ran last
addon: prefs default resolves; missing path cancels before exports;
       build op ran all five exports then build_scene.py --havok-exe ...
```

In-game confirmation is still pending (needs a user-triggered Build & Install).

## Tests (2026-12-11)

`reversing/addon/tests/run_tests.py` drives the suite (offline by
default, `--all` adds the headless Blender test). Havok tests fake the compiler
step, so `HavokAssetCc.exe` is not required. The phase/BXM suite exposed a bug
in `phase.read_triggers`/`write_triggers`: the container `TriggerPos` node was
treated as a trigger at the origin and shifted every leaf index. Both now skip
the container while keeping leaf indices stable for older scenes.
