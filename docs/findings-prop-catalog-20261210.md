# Prop catalog and placement tooling (2026-12-10)

Status: verified in game (2026-12-10). The catalog and preview pipeline are
verified offline, the first build with new props is installed, and the user
confirmed the new props appear. The two `ba5041` VR boxes also retain their
model animation.

## 1. Goal

Give the level editor a searchable list of the game's props/models with
thumbnails and friendly names, and let one be added to the level as a normal
`MGR_Props` / LY2 instance without hand-editing `r301.ly2`.

The added prop must:

- appear under an axis helper like imported room props,
- keep a stable `mgr_id` in `reversing/level-structure/work/editor/project.json`,
- export as an LY2 group/instance (including groups that were not in the
  original room template),
- survive the loose-room + CPK build path.

## 2. Catalog

Builder: `reversing/addon/tools/build_prop_catalog.py`

Output: `reversing/addon/catalog/catalog.json`

Model cache: `reversing/addon/catalog/props/<category>/<id>.dat|dtt` (~1.4 GB)

Sources, in priority order:

```text
data001  ba, bh, bm, it, et stage props
data000  em, pl, wp actors/weapons
data107  Sam DLC emc / wpc / wpd ids
data108  Wolf DLC em8* / wp8* ids
data104  Gray Fox pl130x
data105  MGS4 Raiden pl10ax
```

Current catalog:

```text
1322 unique models
1167 with a static WMB mesh (thumbnails + addable)
 155 animations / empty / no-WMB rows (hidden by "Ready only")
 192 rows still use an auto id name (mostly unknown/unused entries)
```

The script uses `cricodecs` batch extraction (`--index ... --raw`) and the
pure-Python `dat.py` / `wmb.py` parsers for vertex/triangle/dimension stats.
It also records `in_room` counts from the clean `r301.ly2` template.

## 3. Names

- `reversing/addon/catalog/names_seed.json` — archived community "Ultimate Model/DAT
  List" (1222 names), parsed from the Wayback copy of the old Tapatalk post.
- `reversing/addon/catalog/names_user.json` — 466 curated names from the newer
  player/enemy/weapon/DLC lists, plus clearer stage-prop names.
- `mgr.catalog_rename` writes a display name into `names_user.json`, so it
  survives catalog rebuilds and is applied again at load time.

## 4. Previews

Renderer: `reversing/addon/tools/render_prop_previews.py` (headless Blender 5.3).

For each addable model:

1. `props._load_wmb()` reads the extracted `.dat` and finds the `WMB4` blob.
2. `props._load_dds_chunks()` reads the `.dtt` and splits DDS chunks.
3. `props._build_meshes()` creates the real WMB geometry/materials, including
   the existing variant classification.
4. The temporary scene rotates Y-up -> Z-up, drops the model to `z=0`, fits an
   orthographic 3/4 camera to the bounding box, and adds a ground card.
5. Workbench renders a 128x128 PNG with `TEXTURE` color, studio lighting,
   cavity, and no shadows.

Output: `reversing/addon/catalog/thumbs/<id>.png` (1167 files, ~25 MB).

The addon loads previews lazily through `bpy.utils.previews` and uses the
preview `icon_id` in the UIList; the selected item uses
`layout.template_icon(..., scale=4.0)`.

## 5. Add / registration flow

Addon: `reversing/addon/mgr_level_editor/catalog.py`,
`reversing/addon/mgr_level_editor/__init__.py`.

`mgr.catalog_add`:

- builds the selected model at the 3D cursor,
- creates one empty + mesh children under `MGR_Props`,
- sets `mgr_prop` / `mgr_instance` on both the empty and children,
- sets `mgr_catalog_id`, `mgr_catalog_name`, `mgr_catalog_source`,
- mints a `prp_*` id and binds `kind=prop` in `project.json`,
- hides variant meshes with viewport-eye hide, child meshes are
  `hide_select=True`, the axis empty is the handle,
- optionally drops the model to the floor and applies a yaw.

`mgr.export_ly2` then writes the instance. `ly2_write.build_ly2()` appends
groups that are absent from the template, using `category + 4 hex digits` as
the group id. New groups currently use zero instance metadata; existing groups
reuse their `defaults` metadata.

## 6. Blender UI constraints and fixes

Two issues were found and fixed while testing in the running 5.3 app:

1. **`_RestrictContext`** — addon `register()` runs without a usable
   `bpy.context.scene`. Catalog population now happens from a
   `bpy.app.timers` callback, `load_post`, or an operator.
2. **Writing ID data in `draw()`** — `scene.mgr_catalog_items.clear()` in the
   panel draw raised:
   `AttributeError: Writing to ID classes in this context is not allowed`.
   The panel is now read-only; if data is missing it shows a loading/error
   message and a reload button. Population runs outside draw.

The panel writes `reversing/addon/catalog/panel_error.txt` if a draw/populate error
is caught. `mgr.catalog_debug` writes `reversing/addon/catalog/debug.txt` with the
catalog path, entry/item counts, first row, panel registration and thumbnail
count.

## 7. Build pipeline fixes

The first Build & Install attempt failed before exporting LY2 because
`blender_export_wmb.py` assumed a collection named `WMB`. The current scene has
no such collection (no room-vertex edits in progress).

Changes:

- `blender_export_wmb.py` skips cleanly when there is no `WMB` collection.
- `MGR_OT_build_install` runs WMB export only when that collection exists.
- Build saves the `.blend` **before** exports, so a later export failure cannot
  lose newly placed props.
- `stage_blender_level.py` uses `repack_var` when the LY2 (or SCR) changes size,
  so appended groups are allowed.
- `install_candidate.py` uses one `reversing/level-structure/patch/rolling-backup/` copy instead of a new
  1.1 GB backup directory per install. `--full-backup` remains available.

## 8. Verified build evidence

Build generated at `2026-12-10T16:16:42Z` by the addon one-click path.

```text
installed CPK      942B1540E747BA9B9A636B13E918A2A77ABC839A1CD35276D26126D469DB56F9
previous CPK       8B345DB46A08D4F027C4EE04B5A1CBCFB057514F230D403F10D2AF856D8731D6
                   (kept in reversing/level-structure/patch/rolling-backup/data001.cpk.before)
installed r301.dat E3F9EC388DFF887C2549B7231F16696B69AE05CD764BA3119F69D8CD08E1378E
LY2 export         54F5759E6C51E049DECADD8A4DD89A0E0A53A1516D8B6AAE520187BD2F3A9F54 (4468 bytes)
phase candidate    C6A0532EE1645EBCBE40A0636232E5CAD7F2CB6BC556F108A357E3C1AA904B88
project.json       5778AE584C6DB2C3BA87B14D2B6B2FB5FF7217B02D6E08A9B432A0754C60BE68
```

Installed LY2 now has **35 groups** (was 33) and includes:

```text
bm0034  x1  rock
ba5041  x2  VR box (long)
```

Positions recorded in the installed room:

```text
bm0034[0]  (1.921, 0.556, 2.661)
ba5041[0]  (10.627, 1.059, 5.562)
ba5041[1]  (10.752, 3.150, 7.402)
```

The CPK row was installed and the game was launched by the build (PID 10680).
**In-game result (user-confirmed 2026-12-10):** the `bm0034` rock and both
`ba5041` VR boxes are visible. The boxes retain their model animation — the
`ba5041` inner DAT contains `ba5041_0000.mot` (416 bytes) and the WMB has one
bone, so no extra animation wiring was needed for the new LY2 group.

Implication: animated prop playback is model-side, not LY2-instance-side. If a
model's DAT contains a `.mot`, the engine plays it after resolving the group
name. The Blender preview remains a static pose because the importer binds WMB
geometry/textures only.

## 9. Open checks

1. **Verified:** `bm0034` and the two `ba5041` boxes appear in the installed
   build. The VR boxes animate via `ba5041_0000.mot`; new-group LY2 metadata
   zeros did not prevent model animation. If a future new group is
   misplaced/invisible, clone metadata defaults from an existing group in
   `ly2_write.py`.
2. **Collision for placed props.** The add operator does not author a separate
   `CustomBoxes`/HKX box. Both `bm0034` and `ba5041` model DATs contain a
   `*_col.hkx`, so the engine may already use model-side collision; verify
   whether the placed props block Raiden.
3. **Skinned actors**: `em` / `pl` / some `wp` models are static T-pose
   previews. They may need an actor/prototype path rather than LY2 if they
   should animate.
4. **New-group engine behavior** for DLC ids (`emc*`, `wpc*`, `_us` variants)
   is not exercised yet.
5. **Catalog animation badge** (optional): scan inner DATs for `.mot` and mark
   animated props in the catalog/UI. `ba5041` demonstrates the engine plays the
   model MOT for a new LY2 group without extra wiring.

## 10. Reproduction

```powershell
python -X utf8 reversing/addon/tools/build_prop_catalog.py --extract

& 'E:\SteamLibrary\steamapps\common\Blender\blender.exe' `
  --background --factory-startup `
  --python reversing/addon/tools/render_prop_previews.py -- --size 128

# install addon copy
robocopy `
  'reversing/addon/mgr_level_editor' `
  "$env:APPDATA\Blender Foundation\Blender\5.3\scripts\addons\mgr_level_editor" `
  /MIR
```

Addon version: 0.2.4. At documentation time the game was not running; the
installed CPK is the `942B1540...` build and the previous verified build
remains in `reversing/level-structure/patch/rolling-backup/`.
