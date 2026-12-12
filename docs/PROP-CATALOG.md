# Prop catalog and placement tool

Status: 2026-12-10. Catalog, thumbnails, add-as-LY2-instance, export, build and
in-game placement are verified. The first new groups (`bm0034`, `ba5041`)
appear correctly; the VR boxes also animate. Full implementation notes:
`findings-prop-catalog-20261210.md`.

## Current build with custom props

```text
installed CPK      942B1540E747BA9B9A636B13E918A2A77ABC839A1CD35276D26126D469DB56F9
previous known-good 8B345DB46A08D4F027C4EE04B5A1CBCFB057514F230D403F10D2AF856D8731D6
                   reversing/level-structure/patch/rolling-backup/data001.cpk.before
installed r301.dat E3F9EC388DFF887C2549B7231F16696B69AE05CD764BA3119F69D8CD08E1378E
added groups       bm0034 x1 (rock), ba5041 x2 (VR box, long)
LY2 groups         35 (template had 33)
in-game result     both groups visible; ba5041 boxes animate (own MOT)
```

The `ba5041` model contains `ba5041_0000.mot` and a one-bone WMB, so the engine
plays its animation automatically. Animation is model-side: the LY2 group needs
no extra fields. The Blender preview is a static pose because the importer binds
geometry/textures only.

## What it does

The Blender addon now has a **MGR Prop Catalog** panel (3D View -> Sidebar ->
MGR). It searches 1322 extracted models by model id, friendly name or tag,
shows a thumbnail, and adds the selected model to the current level as a normal
LY2 prop instance.

Covered archives/categories:

- `data001.cpk`: `ba`, `bh`, `bm` stage props, plus `it`/`et` misc models
- `data000.cpk`: `em` enemies/NPCs, `pl` player/NPC bodies, `wp` weapons
- `data104`/`data105`/`data107`/`data108`: DLC models not present in the base
  archives

The catalog currently has:

```text
1322 models
1167 renderable (static WMB mesh)
 155 animations/empty/no-WMB rows (always hidden: cannot be placed)
 192 rows still use an auto id name; most are unused/unknown entries
```

## Add workflow

1. Open `reversing/level-structure/work/editor/r301_custom_v7.blend` in Blender 5.3.
2. Open the `MGR` sidebar tab and expand **MGR Prop Catalog**.
3. Search by name/id/tag, select a row, adjust **Yaw**, keep **Drop to floor**
   on if the room floor is at Z=0.
4. Click **Add Selected Prop To Level**. This creates an empty + mesh children
   under `MGR_Props` at the 3D cursor and mints a `prp_*` id in
   `reversing/level-structure/work/editor/project.json`.
5. Move/scale the empty as usual. Children are not selectable; the axis helper
   is the handle (same rule as the imported room props).
6. **Delete Selected Props** removes every selected instance. The handle is the
   normal target; selecting a mesh in the Outliner also works (it resolves the
   owning handle), and multi-select is supported.
7. Use **Build & Install** to export the LY2 and stage the loose room. Build
   saves the `.blend` first, skips WMB vertex export when there is no `WMB`
   collection, appends the new groups through `ly2_write.build_ly2`, and
   installs a CPK candidate. The previous CPK is kept in
   `reversing/level-structure/patch/rolling-backup/`.
8. The first new groups were installed as `bm0034` and `ba5041`; confirm they
   appear at their cursor positions in game.

The add operator itself never launches the game; Build & Install is the step
that stages and launches.

## Search / naming

Names come from:

- `reversing/addon/catalog/names_seed.json`: community model list (1222 names,
  harvested from the archived "Ultimate Model/DAT List").
- `reversing/addon/catalog/names_user.json`: curated names from the newer id lists
  (player bodies, DLC enemies/weapons, clearer stage-prop names).

`mgr.catalog_rename` writes a display name into `names_user.json`; the edit is
searchable immediately and survives reloads.

Tentative entries from the community list (`???`, "some kind of ...", auto ids
like `BA prop 0011`) are **renamed in the data**, not at load time:
`tools/scrub_catalog_names.py` rewrites `names_seed.json`, `names_user.json`
and `catalog.json` (names + search text), and the catalog builder uses
`Unknown` for entries with no usable name. Pre-scrub copies are archived under
`reversing/_archive/catalog-names/`.

Useful example searches:

```text
police car          bm017B
hostage             pl0A00 / pl0A01
gekko               em0030 / em0040 / ...
murasama            pl3005 / wp0100
bridge              bm013a / bh51b0 / ...
vr                  all VR props
```

## How the previews are made

`reversing/addon/tools/render_prop_previews.py` runs headless Blender and uses the addon's own
WMB/DTT importer, so thumbnails are the real mesh and textures:

1. read `reversing/addon/catalog/props/<cat>/<id>.dat|dtt`,
2. `props._build_meshes()` builds geometry/materials (including variant rules),
3. rotate Y-up -> Z-up, drop onto `z=0`, fit an orthographic 3/4 camera,
4. render 128x128 Workbench PNG (`TEXTURE` color, studio light, cavity),
5. save `reversing/addon/catalog/thumbs/<id>.png`.

The panel loads these lazily with `bpy.utils.previews` and uses `icon_id` in
the UIList; the selected entry is shown larger with
`layout.template_icon(..., scale=4.0)`.

## Troubleshooting

- **Empty panel / "Catalog panel error"** — Blender 5.3 forbids writing to
  Scene ID data from `Panel.draw()`. Population now runs from a timer,
  `load_post`, or the reload operator; the panel is read-only.
- **`_RestrictContext` at addon load** — expected during registration; scene
  population is deferred until a valid context exists.
- **`KeyError: key "WMB" not found` during Build & Install** — the scene has no
  WMB vertex-edit collection. `blender_export_wmb.py` now skips it and the
  build continues with LY2/phase export.
- **Panel diagnostics** — panel/populate errors write
  `reversing/addon/catalog/panel_error.txt`.
- **Rebuild catalog** — rerun the two commands below. Existing thumbnails are
  skipped; use `--force` to re-render all.

## Files

```text
reversing/addon/tools/build_prop_catalog.py      CPK scan + DAT extraction + WMB stats
reversing/addon/tools/render_prop_previews.py    headless Blender thumbnail renderer
reversing/addon/catalog/props/<cat>/<id>.dat|dtt    extracted mesh/texture cache (1.4 GB)
reversing/addon/catalog/catalog.json   catalog (source of truth for the UI)
reversing/addon/catalog/names_seed.json
reversing/addon/catalog/names_user.json
reversing/addon/catalog/thumbs/*.png   128 px previews (1167 files, 25 MB)
reversing/addon/catalog/panel_error.txt written on panel/populate errors
reversing/addon/mgr_level_editor/catalog.py
reversing/addon/mgr_level_editor/__init__.py  (UIList, panel, operators; v0.2.4)
findings-prop-catalog-20261210.md
```

Rebuild:

```powershell
python -X utf8 reversing/addon/tools/build_prop_catalog.py --extract
& 'E:\SteamLibrary\steamapps\common\Blender\blender.exe' --background `
  --factory-startup --python `
  reversing/addon/tools/render_prop_previews.py -- --size 128
```

Only missing files are extracted/rendered by default; pass `--force` to the
renderer to redo all thumbnails.

## Limitations / next checks

- **Verified in game (2026-12-10)** for `bm0034` and both `ba5041` boxes. The
  boxes animate via the model's own MOT.
- Stage props (`ba/bh/bm`) are the intended path; characters and weapons are
  imported as static meshes and skinned actors show a T-pose. Weapon models
  (`wp*`) are **not pickups**; pickups are ItemInsta units (see
  `../addon/docs/PICKUPS.md`).
- Some ids contain a `_us` suffix; the add tool uses the 6-character LY2 group
  id (`pl0800`, etc.), so the base model is what the game loads.
- New LY2 groups are written with zero instance metadata; existing template
  group instances reuse their defaults. If a new group loads at the wrong
  height or is invisible, clone metadata from a same-category group in
  `ly2_write.py`.
- No separate collision is authored when adding a prop. The models can carry
  their own `*_col.hkx` (`bm0034` and `ba5041` both do), so test whether the
  placed instances block the player; add a `CustomBoxes` box only if model-side
  collision is not active.
- The catalog is Windows-case-insensitive; files are stored under the CPK's
  lower-case names while older extracted props may keep upper-case hex.
- Build & Install launches the game after staging. The previous CPK is in
  `reversing/level-structure/patch/rolling-backup/data001.cpk.before`; restore it by copying back to
  `MGR_ModCopy/GameData/data001.cpk` if a new-group test crashes.
- Optional next enhancement: scan inner DATs for `.mot` and show an
  "animated" badge in the catalog. Animation itself already works.
