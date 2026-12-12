# MGR Level Editor (Blender 5.3 addon, v0.3.8)

Standalone level authoring addon. No MGR2Blender2MGR code is used.

## Operators (3D View → Sidebar → MGR)

- `mgr.import_all` — the one import button. Reads the **installed build** by
  default: room SCR + LY2 from `MGR_ModCopy/GameData/st3/r301.dat` (the loose
  override Build & Install writes; the CPK row is the fallback), room textures
  from `st3/r301.dtt`, the phase (EnemySet/sub/pos/psca/ItemInsta) from
  `data001.cpk` -> `phe/pe01.dat`, and the collision baseline from
  `work/havok/clean_col.xml`. Then imports SCR room meshes with WTB textures,
  LY2 props (grouped under handles, yaw-only with children unselectable,
  variants hidden; prop `.dat`/`.dtt` from `GameData/<cat>/` or
  `reversing/addon/catalog/props/<cat>/`), phase markers (restyled), psca
  area volumes, collision hulls, the build's `CustomBoxes`, and ItemInsta
  pickups. Prop positions come straight from the installed LY2 (elevated props
  stay elevated); import never re-grounds them. Variants are hidden by default
  and can be revealed with the Outliner eye. Stages whose collection already
  exists are skipped. `Source` can be switched to **Workspace snapshots** for
  the legacy `work/` copies.
- `mgr.export_collision` — moved hulls / CustomBoxes to JSON.
- `mgr.export_wmb` — mesh vertices to WMB patch JSON (uses `mgr_indices`).
- `mgr.export_ly2` — patches LY2 instance transforms from `MGR_Props`.
- `mgr.catalog_add` — add a catalog model as a new LY2 instance at the cursor.
- `mgr.catalog_reload` — reload catalog data.
- `mgr.catalog_rename` — save a searchable display name.
- `mgr.add_item` / `mgr.export_items` — ItemInsta pickup markers and phase
  authoring (imported by `mgr.import_all`).
- `mgr.enemy_add` / `mgr.enemy_delete` — EnemySet spawn markers and model
  previews; exported by `mgr.export_phase` from the pristine phase base.
- `mgr.add_box` — collider cube in `CustomBoxes`.

## Format modules

- `scr.py` — SCR container (model table, absolute WMB data offsets).
- `wmb.py` — WMB4 static mesh: vertex groups, batches, batch data, materials,
  textures, meshes. Vertex formats 0x10307/0x10107/0x00107/0x10337/0x10137.
- `wtb.py` — WTB texture bank (hash table → DDS blobs).
- `ly2.py` — LY2 prop placement.
- `dat.py` — inner DAT container.
- `importer.py` — textured room import.
- `props.py` — LY2 prop mesh import.
- `items.py` — ItemInsta pickup markers + phase unit authoring.
- `enemies.py` — EnemySet spawn catalog, markers, previews and export.

## Verified

- room: 31 models / 135 meshes / 132,914 verts / 82,406 tris / 54 textures
- props: 33 groups / 526 mesh objects / 45 DDS textures bound
- render: `work/editor/native_import_top.png`
- LY2 writer: identity byte-exact (87 instances patched), single-instance edit
  changes only that instance's bytes

## Limitations

- Room materials use the first texture slot only.
- LY2 writer appends new groups/instances; `bm0034` and `ba5041` are verified in
  game. The VR boxes retain their MOT animation automatically.
- Build & Install saves the `.blend` first, skips WMB vertex export when there
  is no `WMB` collection, and installs via a rolling CPK backup.
- Prop DTT textures are concatenated DDS chunks bound by texture index.

## Prop catalog (searchable placement)

`reversing/addon/catalog/catalog.json` is built offline by
`reversing/addon/tools/build_prop_catalog.py --extract` from the CPK model rows
and the community/user name lists. It currently contains 1322 models
(`ba/bh/bm/em/pl/wp/it/et`) with dimensions, vertex/triangle counts, source
archive and a searchable name.

- `mgr.catalog_reload` reloads the JSON and thumbnails.
- `mgr.catalog_add` creates one empty + child meshes under `MGR_Props` at the
  3D cursor. The empty stores `mgr_prop`/`mgr_instance`, so `mgr.export_ly2`
  writes it as a normal LY2 instance. New groups are appended automatically.
- `mgr.catalog_rename` saves a friendlier search name to
  `reversing/addon/catalog/names_user.json`.
- Thumbnails are 128 px Workbench renders in
  `reversing/addon/catalog/thumbs/`.
- Verified in game: `bm0034` and two `ba5041` VR boxes load as new LY2 groups;
  the boxes animate using their own `ba5041_0000.mot`.
- Use `Build & Install` afterwards to save the scene, export the LY2/phase,
  stage the loose room and launch. The catalog add operator itself never starts
  the game.

Rebuild:

```powershell
python -X utf8 reversing/addon/tools/build_prop_catalog.py --extract
& 'E:\SteamLibrary\steamapps\common\Blender\blender.exe' --background `
  --factory-startup --python `
  reversing/addon/tools/render_prop_previews.py -- --size 128
```

Only missing files are extracted/rendered by default; pass `--force` to the
renderer to redo all thumbnails.

## Troubleshooting

- Catalog population must not run inside `Panel.draw()` (Blender forbids writing
  Scene ID data there). It runs from a timer / `load_post` / the reload
  operator; the panel only reads.
- Panel/populate errors write `reversing/addon/catalog/panel_error.txt`.
- Build & Install skips `blender_export_wmb.py` when the scene has no `WMB`
  collection; prop placement does not need room-vertex edits.
- The previous CPK is in `patch/rolling-backup/data001.cpk.before`.

