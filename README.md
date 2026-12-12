# mgr-level-tools — MGR level editor addon + prop catalog

Top-level home for Blender addon development and the searchable prop catalog.
This module is consumed by level authoring in `../level-structure/`, but it is
independent of any single level.

Status: 2026-12-12. Addon v0.3.8. Prop catalog (1322 models) and the
add-as-LY2-instance flow are verified in game (`bm0034`, `ba5041`). ItemInsta
pickups (health/ammo/weapons) now import, add, and export through the phase.
Build & Install also rebuilds Havok collision from the Blender scene. One
**Import Level** button imports the whole level from the **installed build**
(loose `st3/r301.dat` + `data001.cpk` `phe/pe01.dat`); already-imported stages
are skipped.

## Import sources

`mgr.import_all` reads what the game loads, not the `work/` snapshots:

| Stage | Source |
| --- | --- |
| room SCR + LY2 | `MGR_ModCopy/GameData/st3/r301.dat` (loose override written by Build & Install); CPK row `st3/r301.dat` if absent |
| room textures | `GameData/st3/r301.dtt` loose, else CPK row `st3/r301.dtt` -> `r301scr.wtb` |
| phase (EnemySet/sub/pos/psca/ItemInsta) | `data001.cpk` row `phe/pe01.dat` |
| collision preview | `work/havok/clean_col.xml` baseline (installed HKX shape ids are renumbered and cannot drive edits) |
| custom collision boxes | `_hvk_*` bodies read from the installed room HKX (needs the Havok exe; new-mesh boxes are excluded) |
| prop meshes/textures | `GameData/<cat>/` and `catalog/props/<cat>/` (unchanged) |

Extraction uses `reversing/custom-level/work/pydeps_cri/bin/cricodecs.exe` and
is cached by content hash in `work/editor/imported/`. Switching `Source` to
**Workspace snapshots** restores the old `work/rooms` + `work/editor` reads.

## Layout

```text
addon/
  mgr_level_editor/        Blender 5.3 addon package
    items.py               ItemInsta pickup import/add/export
  tools/
    build_prop_catalog.py  CPK scan + DAT extraction + WMB stats
    render_prop_previews.py headless Blender thumbnail renderer
    build_item_aliases.py  core.dat/itemlist.bxm -> catalog/items.json
    build_item_usage.py    shipped-phase scan -> catalog/item_usage.json
    extract_props.py       LY2 room prop DAT/DTT extractor
    blender_import_collision.py
    blender_export_collision.py
    blender_export_wmb.py
    migrate_custom_boxes.py  baked _hvk_* XML boxes -> editable CustomBoxes
  tests/                   offline + headless-Blender suites (run_tests.py)
  catalog/
    catalog.json           1322 entries (source of truth for the UI)
    items.json             31 ItemInsta aliases -> names/types
    item_usage.json        which aliases shipped phases actually use
    names_seed.json        archived community model list
    names_user.json        curated / renamed overrides
    thumbs/<id>.png        1167 x 128 px previews
    props/<cat>/<id>.dat|dtt  extracted mesh/texture cache (~1.4 GB)
    panel_error.txt        written on panel/populate errors
  docs/
    PROP-CATALOG.md        user guide: panel, add flow, builds, troubleshooting
    PICKUPS.md             ItemInsta pickups: import, add, export, aliases
    findings-prop-catalog-20261210.md  implementation and verification notes
    findings-item-aliases-20261210.md  core.dat/itemlist.bxm alias decode
    findings-item-usage-20261210.md    shipped-phase usage / risky aliases
    findings-build-pipeline-20261211.md unified exports + Havok wiring
```

The level build/install chain (`build_scene.py`, `stage_blender_level.py`,
`install_candidate.py`, `project_check.py`) stays in
`../level-structure/tools/` because it stages the level and CPK. The addon calls
it through `TOOLS` in `mgr_level_editor/__init__.py`; addon-only helper scripts
live in `tools/` here.

## Install / update the addon

Blender loads addons from AppData, not from this repo. Point the AppData
folder at `mgr_level_editor/` with a junction so edits are live (no sync
step; a running Blender still needs the addon disabled/enabled or a restart
to reload code):

```powershell
$dst = "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\addons\mgr_level_editor"
Move-Item $dst "$dst.bak"   # back up any existing copy first
cmd /c mklink /J "$dst" "D:\Games\Metal Gear Rising - Revengeance\reversing\addon\mgr_level_editor"
```

To remove the junction later, delete the link only (`cmd /c rmdir "$dst"`),
never its contents. Fallback for setups without junctions: mirror-sync with
`robocopy reversing/addon/mgr_level_editor <appdata>/mgr_level_editor /MIR`,
then restart/reload the addon. The addon resolves the
catalog at `reversing/addon/catalog/` and the level scene at
`reversing/level-structure/work/editor/`.

## Prop catalog

Rebuild the catalog and previews:

```powershell
python -X utf8 reversing/addon/tools/build_prop_catalog.py --extract
& 'E:\SteamLibrary\steamapps\common\Blender\blender.exe' --background `
  --factory-startup --python `
  reversing/addon/tools/render_prop_previews.py -- --size 128
```

Only missing files are extracted/rendered; add `--force` to the renderer to redo
all thumbnails. Use the **MGR Prop Catalog** panel (3D View -> Sidebar -> MGR)
to search, preview, add, and rename props.

See `docs/PROP-CATALOG.md` for the full workflow and
`docs/findings-prop-catalog-20261210.md` for internals.

## Pickups (ItemInsta)

The **MGR Pickups** panel works with the phase's existing pickups
as markers under `MGR_Items` (imported by the unified **Import Level**
button), lets new pickups be placed by item name, and exports
the edited/new units to `phase_edited/pe01_ItemInsta.bxm`. Build & Install
passes that file into the phase merge.

Pickups are **not** LY2 props: `wp1010` / `wp10A0` are weapon meshes, not
pickable item entities. Item names come from the game's `itemlist.bxm`
(`core.dat`) via `catalog/items.json`: LifePack, EnergyPack, RPG, Stinger,
grenades, money chips, HDD/VR upgrades, etc.

`catalog/item_usage.json` marks aliases that no shipped phase uses (`[UNUSED]`)
or that only DLC phases use (`[DLC-only]`). Those are blocked from adding unless
**Allow risky item** is checked.

See `docs/PICKUPS.md`. Alias names come from
`core.dat` -> `itemlist.bxm`; the decode is documented in
`docs/findings-item-aliases-20261210.md`.

## Enemies (EnemySet)

The **MGR Enemies** panel places new enemy spawn records at the 3D cursor.
Enemies are `SetInfo` entries in `phase_edited/pe01_EnemySet.bxm`, not props:
the record's `Id` encodes the model (`em{Id & 0xFFFF:04x}` for the `0x2xxxx`
class). The list comes from `catalog/enemies.json` (49 types proven by shipped
EnemySets), built by `tools/build_enemy_catalog.py`; thumbnails are the shared
catalog renders.

Spawn settings for the next enemy: **SetType**, **Group/wave**, **Yaw**,
**Drop to floor** and **HP**. The marker gets the merged model preview
automatically. The exporter rebuilds the EnemySet from the pristine
`work/phase_current/pe01.dat` plus the blend markers, so adding/deleting is
idempotent across builds and existing positions are preserved. `SetNo` is
allocated per group (16 slots max).

`GROUP_00` spawns at mission start; `GROUP_01` is the reinforcement wave.
Triggers are not authored by this panel (the existing `cActEnemyGroupByNumber`
records do the spawning). See `docs/ENEMIES.md`.

## Build & Install (unified pipeline)

**Build & Install** saves the blend and runs every export, in this order:

```text
export_wmb        (if a WMB collection exists)
export_ly2
export_phase
export_items      (if MGR_Items exists)
export_collision  (if Collision or CustomBoxes exists)
```

The panel no longer shows export buttons for these; the operators still exist
because the build calls them.

Authored meshes are collected instead of exported by hand: put a mesh in the
`MGR_CustomGeometry` collection (a sibling of the imported room collection
`MGR_Level`). Every mesh in it is exported by Build & Install to `newmesh/`
using its object name (`r301_*` is the recommended prefix but no longer
enforced), specs for removed meshes are pruned, and `build_scene.py` merges the
result into the SCR. `mgr_newmesh_template` optionally overrides the template
WMB per object.

Exports only write under `work/editor/`; nothing in the game changes until the
stager runs. Then `build_scene.py`:

1. rebuilds collision (see below)
2. merges authored meshes from `work/editor/newmesh/*.json` into the SCR
3. stages the loose room (`r301.dat`) and, in parallel, the phase CPK candidate
4. installs the CPK into `MGR_ModCopy` and launches the game

Parallelism is detected from the CPU (`os.cpu_count()`, capped at 4 stages) and
only covers independent subprocess stages — Blender export operators stay on
the main thread because `bpy` is not thread-safe. `--jobs N` overrides it,
`--jobs 1` forces serial.

### Collision

`HavokAssetCc.exe` is set in **Addon Preferences → MGR Level Editor** (preference
only, no per-scene path). Each build when edits exist:

```text
clean_col.xml + collision_edits.json -> col_edits.xml
col_edits.xml + newmesh boxes        -> col_final.xml
col_final.xml                        -> HavokAssetCc -g -> col_final.hkx
```

Everything goes to `work/build/collision/`, so `custom_level.hkx` is never
overwritten. The baseline is always pristine, which keeps builds idempotent;
a fingerprint in `stamp.json` skips the compile when inputs are unchanged.
Non-direct (Mopp-backed) hull edits abort the build; add a box in `CustomBoxes`
instead. `--no-collision` keeps the previous chunk.

`tools/migrate_custom_boxes.py` recreates `_hvk_*` bodies that exist only in a
baked XML as editable `CustomBoxes` cubes (used for the six legacy boxes).

## Tests

```powershell
python -X utf8 reversing/addon/tests/run_tests.py           # offline + compile
python -X utf8 reversing/addon/tests/run_tests.py --all     # + headless Blender
python -X utf8 reversing/addon/tests/run_tests.py --list
```

### Requirements

- **Windows + CPython 3.11+** (developed on 3.13). Standard library only —
  no pip installs, no pytest. `python -X utf8` is recommended.
- **Workspace layout**: run from a checkout at
  `D:\Games\Metal Gear Rising - Revengeance`. Several addon modules hardcode
  that root, and the tests read fixtures relative to it:
  `level-structure/work/rooms/clean_r301/r301.ly2`,
  `work/editor/phase/*.bxm`, `work/phase_current/pe01.dat`,
  `work/havok/clean_col.xml` + `custom_level.xml`, `work/editor/road4.wmb`,
  `work/editor/collision.json`, plus the catalog cache in `catalog/`
  (`catalog.json`, `props/…`, `thumbs/`). Missing fixtures fail fast with
  `FileNotFoundError`; there are no downloadable test fixtures.
- **Blender 5.3** — only for `--blender` / `--all`. Found via `--blender-exe`,
  `$env:BLENDER_EXE`, the default Steam path
  (`E:\SteamLibrary\steamapps\common\Blender\blender.exe`), or `PATH`. The
  addon must be present at
  `%APPDATA%\Blender Foundation\Blender\5.3\scripts\addons\mgr_level_editor`
  (a junction to `mgr_level_editor/` in this repo; see Install above); the
  runner warns if a copied install differs from this source tree. The Blender suite opens `r301_custom_v7.blend` read-only
  and uses temp manifests/outputs — it never saves the blend or launches the
  game, so `MGR_ModCopy` is not needed for tests.
- **`HavokAssetCc.exe` is NOT required for the tests** (see below).

Offline suites cover the project manifest, ItemInsta aliases/usage, the prop
catalog helpers, BXM/phase and LY2 codecs, the build pipeline, and the Havok
XML tools. **No `HavokAssetCc.exe` is required**: compile steps are faked
(dummy converter + stubbed `run_exe`) and only the XML chain, cache, and
guardrails are asserted. The Blender suite (`test_blender_addon.py`) opens the
editor blend read-only, uses temp manifests/outputs, and covers panels,
pickup/prop deletion, area solids, the `MGR_CustomGeometry` batch, and the
build operator's export chain.

Legacy exploratory scripts (`test_phase.py`, `test_native_render.py`, the SCR
round-trips) are not run by default: they write `phase_edited` files, render
PNGs, or need the external MGR2Blender2MGR plugin.

### HavokAssetCc.exe (only for real builds)

The test suite never invokes it. You only need it for a real **Build &
Install** collision compile, where it turns the edited collision XML into the
`hk2011.1.0-r1` tagfile the game loads. It is **not bundled in this repo**
(third-party binary, licensed); point the addon preference at your copy:
**Edit → Preferences → Add-ons → MGR Level Editor → HavokAssetCc.exe**
(default: `level-structure/work/havok/HavokAssetCc.exe`).

Get the **Havok SDK 2011.1.0-r1** content tools — the version matters, other
releases emit incompatible tagfiles:

- Official route: license/evaluate Havok via
  [havok.com/evaluate](https://www.havok.com/evaluate/) (commercial; current
  SDKs only — confirm they can still emit `hk2011.1.0-r1` tagfiles before
  relying on them for this game).
- Community mirrors of legacy SDKs exist, e.g. the
  [Internet Archive Havok Content Tools 2013](https://archive.org/details/Havok-Content-Tools-2013)
  upload and the [SIGMA Technology GitHub mirrors](https://github.com/sigmaco/havok-2013-v1.0r1)
  (2007/2009/2013 releases). Note the checked mirrors do **not** ship the
  right binary: 2007 is source-only, 2009 ships `AssetCc1.exe`/`AssetCc2.exe`
  (wrong version), and 2013 is source-only. Verify any candidate before use:
  its version strings must report `2011.1.0-r1`
  (`Havok libs built with version [2011.1.0-r1`), and a round-trip
  (`HavokAssetCc.exe clean_col.hkx out.xml`, then `-g` back) must reproduce a
  loadable chunk.
- If you already mod MGR, the exe from an existing workspace
  (`level-structure/work/havok/HavokAssetCc.exe`) is the known-good copy.

Until a correct exe is configured, collision builds stop with a clear error;
`build_scene.py --no-collision` skips the Havok step entirely.

## Constraints

- Catalog population must not run in `Panel.draw()` (Blender forbids Scene ID
  writes there). It runs from a timer / `load_post` / the reload operator.
- `mgr.catalog_add` creates one axis empty plus child meshes under `MGR_Props`;
  children are not selectable, the empty is the handle.
- New LY2 groups are appended by `ly2_write.py`. Model-side `.mot` animation
  plays automatically (`ba5041`); the Blender preview is static.
- Pickup markers store `eAlias`/`eRoom`; exporting untouched units is
  byte-identical. The phase DAT has ~8.8 KB tail slack (~25 new units); beyond
  that, `stage_phase_merge.py` needs `repack_var`.
- After updating the addon in a running Blender, disable/enable it once (or
  restart Blender). The Pickups panel shows a reload message if its Scene
  properties are missing; `_ensure_item_props()` also repairs a partial
  script reload automatically.
- The add operator never launches the game; **Build & Install** stages and
  launches.

## Related

- Level authoring state: `../level-structure/CAPABILITIES.md`
- Level work / scene: `../level-structure/`
- Build and CPK backup state: `../level-structure/patch/README.md`
