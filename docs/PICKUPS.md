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
Two aliases are verified pickups:

| Alias | Object | Source |
|---:|---|---|
| `1888087404` | homing missile rocket launcher | p118 in-game |
| `939576182` | basic rocket launcher pickup | p118 in-game |

The remaining aliases in the phase (`1893524688`, `1977049061`, `367591894`,
`550416642`, `506665947`, `598144365`, `1260451758`) are visible in game but
their item names are not decoded yet. The alias is a hash of the item name; the
hash is still unknown.

Current units in `pe01_ItemInsta.bxm` (room 769), useful for correlating a
marker with what you see in game:

| eId | Alias | Game position |
|---:|---:|---|
| 0 | 1893524688 | -26.1171, 0.72175, -9.81394 |
| 1 | 1977049061 | -23.6056, 18.5956, -81.8411 |
| 2 | 367591894 | -67.4161, 0.109197, -23.0989 |
| 3 | 550416642 | -28.6867, 8.80508, -53.7778 |
| 4 | 1888087404 | -58.0104, 0.349054, -28.1816 |
| 5 | 506665947 | 2.50459, -0.000945926, -65.292 |
| 6 | 598144365 | 29.7323, 0.109197, -20.8781 |
| 7 | 939576182 | -13.1149, 0.569197, 81.9597 |
| 8 | 1260451758 | -2.46324, 1.29103, -63.1023 |

## Panel workflow

3D View -> Sidebar -> MGR -> **MGR Pickups (ItemInsta)**.

1. **Import Pickups (ItemInsta)** reads `pe01_ItemInsta.bxm` from the phase and
   creates one marker per unit in `MGR_Items`.
2. Move the axis empty to reposition a pickup. Scale/rotation are ignored except
   Z rotation (written as `eRot`).
3. Choose an alias (verified or unverified) or enter a custom decimal/`0x`
   alias, set the room, then **Add Pickup At Cursor**.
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

## Identifying an unknown pickup

1. Import pickups, then find the marker at the location where you see the item
   in game (the table above and the marker name `<eId>_<alias>` help).
2. Read the marker's **Alias** in Object Properties -> Custom Properties.
3. Record the alias and its visible item in `PICKUPS.md` after in-game
   confirmation, so it can be reused deliberately.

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
docs/PICKUPS.md                    this guide
../level-structure/tools/build_scene.py         passes --iteminsta
../level-structure/tools/stage_phase_merge.py   replaces the phase entry
```

## Limitations

- Alias-to-item-name mapping is decoded only for the two verified values.
- New units clone the first existing unit's non-position fields
  (`eRepop`, `eFlag`, `eWork*`, ...), then zero the ones known to affect spawning.
- Blender previews are markers, not the real item mesh.
- In-game verification of a newly added unit is still pending.
