# Pickups (ItemInsta)

Status: 2026-12-10. Import/add/export of phase `ItemInsta` units is implemented
and verified offline. In-game pickup placement still needs one user build to
confirm.

## Pickups are not LY2 props

MGR has two unrelated placement systems:

| System | What it places | File | Blender collection |
|---|---|---|---|
| LY2 groups | static level props (rock, box, barricade...) | `st3/r301.dat` -> `r301.ly2` | `MGR_Props` |
| ItemInsta | pickups (health, ammo, weapons, grenades) | `phe/pe01.dat` -> `pe01_ItemInsta.bxm` | `MGR_Items` |

`wp1010` / `wp10A0` are weapon/attachment **meshes**, not pickup entities.
`wp1010` is the 13 cm player grenade and `wp10A0` resolves to a 17 cm photo
frame in the community name list. Added as LY2 props they render as tiny static
meshes; they do not behave like pickups.

The current custom phase contains **9 ItemInsta units** in room `769` (`r301`).
Their names come from the game's own `itemlist.bxm`:

| eId | Alias | Item | Type | Game position |
|---:|---:|---|---|---|
| 0 | 1893524688 | EMP Grenade | grenade | -26.1171, 0.72175, -9.81394 |
| 1 | 1977049061 | HDD (upgrade) | upgrade | -23.6056, 18.5956, -81.8411 |
| 2 | 367591894 | VR Pda | vr | -67.4161, 0.109197, -23.0989 |
| 3 | 550416642 | Smoke Grenade | grenade | -28.6867, 8.80508, -53.7778 |
| 4 | 1888087404 | Stinger (homing missile) | weapon | -58.0104, 0.349054, -28.1816 |
| 5 | 506665947 | InfoChip (M) (money) | money | 2.50459, -0.000945926, -65.292 |
| 6 | 598144365 | **LifePack (health)** | consumable | 29.7323, 0.109197, -20.8781 |
| 7 | 939576182 | RPG (rocket launcher) | weapon | -13.1149, 0.569197, 81.9597 |
| 8 | 1260451758 | Grenade | grenade | -2.46324, 1.29103, -63.1023 |

The full table has **31 aliases** (base + DLC2/3) in
`reversing/addon/catalog/items.json`. It is generated from `core.dat` ->
`itemlist.bxm` by `tools/build_item_aliases.py`; no hash guessing is involved.

Useful items for pickup placement:

```text
LifePack       598144365   health recovery
EnergyPack     227719951   energy recovery
RPG            939576182   rocket launcher
Stinger        1888087404   homing missile launcher
Grenade        1260451758
SmokeGranade   550416642
ChaffGranade   309329083
EMPGranade     1893524688
```

## Alias source

`data000.cpk` stores the item definitions in `core.dat` (row 2006),
`coreItdlc2.dat` (2013) and `coreItdlc3.dat` (2014). Each has an
`itemlist.bxm` with `Id`, `Name`, `Alias`, `DispName`, `Type` and `ObjId`.
`tools/build_item_aliases.py` extracts those cores, parses the table and writes
`catalog/items.json`. Re-run it after a game update:

```powershell
python -X utf8 reversing/addon/tools/build_item_aliases.py
```

## Panel workflow

3D View -> Sidebar -> MGR -> **MGR Pickups (ItemInsta)**.

1. **Import Pickups (ItemInsta)** reads `pe01_ItemInsta.bxm` from the phase and
   creates one marker per unit in `MGR_Items`.
2. Move the axis empty to reposition a pickup. Scale/rotation are ignored except
   Z rotation (written as `eRot`).
3. Choose an item by name (`LifePack`, `RPG`, `Stinger`, ...) or enter a custom
   decimal/`0x` alias, set the room, then **Add Pickup At Cursor**.
4. **Export Pickups** writes
   `work/editor/phase_edited/pe01_ItemInsta.bxm`.
5. **Build & Install** now exports pickups automatically when `MGR_Items`
   exists, and the phase merge replaces the ItemInsta entry.

Deleting a marker removes its unit on export, but only after **Import Pickups**
has created markers for the existing units. If no imported markers exist, the
existing units are preserved and only newly added pickups are appended.
Untouched units are exported byte-identically; only moved/edited units and new
units are rewritten.

## Coordinates and room

Markers use the same conversion as the phase markers:

```text
game (x, y_up, z)  ->  Blender (x, -z, y)
Blender (x, y, z)  ->  game (x, z, -y)
```

`eRoom` is the numeric room name: `r301 -> 0x301 -> 769`, `r302 -> 770`.
The panel defaults to 769; set 770 for pickups placed in r302.

## Build path

```text
mgr.export_items
  -> work/editor/phase_edited/pe01_ItemInsta.bxm
  -> build_scene.py --iteminsta
  -> stage_phase_merge.py --iteminsta
  -> data001.cpk row 1548
```

The phase DAT is repacked at fixed size using its tail slack (~8.8 KB in the
current phase). That fits roughly 25 additional units. If many more are needed,
switch `stage_phase_merge.py` to `repack_var`.

## Files

```text
mgr_level_editor/items.py          reader/writer + Blender markers
mgr_level_editor/__init__.py       MGR Pickups panel and operators
tools/build_item_aliases.py        core.dat -> itemlist.bxm -> items.json
catalog/items.json                 31 alias -> item definitions
docs/PICKUPS.md                    this guide
../level-structure/tools/build_scene.py         passes --iteminsta
../level-structure/tools/stage_phase_merge.py   replaces the phase entry
```

## Limitations

- The alias map covers base + DLC2/3. Other DLC cores would need adding to
  `build_item_aliases.py` if they define new aliases.
- If you switch to another `.blend` and the panel reports
  `StructRNA of type Mesh has been removed`, re-run **Import Pickups**; the
  marker mesh cache is now validated and cleared on `load_post`.
- New units clone the first existing unit's non-position fields
  (`eRepop`, `eFlag`, `eWork*`, ...), then zero the ones known to affect spawning.
- Blender previews are markers, not the real item mesh.
- In-game verification of a newly added unit is still pending.
