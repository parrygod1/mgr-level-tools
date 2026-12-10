# mgr-level-tools — MGR level editor addon + prop catalog

Top-level home for Blender addon development and the searchable prop catalog.
This module is consumed by level authoring in `../level-structure/`, but it is
independent of any single level.

Status: 2026-12-10. Addon v0.2.4. Prop catalog (1322 models) and the
add-as-LY2-instance flow are verified in game (`bm0034`, `ba5041`). ItemInsta
pickups (health/ammo/weapons) now import, add, and export through the phase.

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
  catalog/
    catalog.json           1322 entries (source of truth for the UI)
    items.json             31 ItemInsta aliases -> names/types
    item_usage.json        which aliases shipped phases actually use
    names_seed.json        archived community model list
    names_user.json        curated / renamed overrides
    thumbs/<id>.png        1167 x 128 px previews
    props/<cat>/<id>.dat|dtt  extracted mesh/texture cache (~1.4 GB)
    debug.txt              written by mgr.catalog_debug
    panel_error.txt        written on panel/populate errors
  docs/
    PROP-CATALOG.md        user guide: panel, add flow, builds, troubleshooting
    PICKUPS.md             ItemInsta pickups: import, add, export, aliases
    findings-prop-catalog-20261210.md  implementation and verification notes
    findings-item-aliases-20261210.md  core.dat/itemlist.bxm alias decode
    findings-item-usage-20261210.md    shipped-phase usage / risky aliases
```

The level build/install chain (`build_scene.py`, `stage_blender_level.py`,
`install_candidate.py`, `project_check.py`) stays in
`../level-structure/tools/` because it stages the level and CPK. The addon calls
it through `TOOLS` in `mgr_level_editor/__init__.py`; addon-only helper scripts
live in `tools/` here.

## Install / update the addon

```powershell
robocopy `
  'reversing/addon/mgr_level_editor' `
  "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\addons\mgr_level_editor" `
  /MIR
```

Restart Blender or reload the addon after syncing. The addon resolves the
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

The **MGR Pickups (ItemInsta)** panel imports the phase's 9 existing pickups as
markers under `MGR_Items`, lets new pickups be placed by item name, and exports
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
