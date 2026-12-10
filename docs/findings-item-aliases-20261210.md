# Item alias names decoded (2026-12-10)

Status: complete for the base game + DLC2/3 item table. No hash reverse
engineering was needed.

## Source

`data000.cpk` row 2006 (`core.dat`) contains:

```text
itemlist.bxm           31 unique aliases
ItemGenericParam.bxm   chip/box/viscera drop tuning (no aliases)
ItemCureParam.bxm      HP/energy cure amounts (no aliases)
```

DLC rows 2013 (`coreItdlc2.dat`) and 2014 (`coreItdlc3.dat`) add their own
`itemlist.bxm`. Each `Item` node has:

```text
Id  Name  Type  Alias  Text  ObjId  DispName  GetPoint  Price
MaxPossession  Param_1..4
```

`Alias` is an 8-digit hex u32; `ObjId` points at the model (`it0020`, `it0060`,
`bm0700`, ...). The base table already names every alias used by p310/p118.

## p310 custom-level pickups

| eId | Alias | DispName | Type | Obj |
|---:|---|---|---|---|
| 0 | 1893524688 | EMPGranade | grenade | it0133 |
| 1 | 1977049061 | HddDrive | upgrade | it0200 |
| 2 | 367591894 | VRPda | vr | bm0700 |
| 3 | 550416642 | SmokeGranade | grenade | it0131 |
| 4 | 1888087404 | Stinger | weapon | it0030 |
| 5 | 506665947 | InfoChip(M) | money | it0011 |
| 6 | 598144365 | LifePack | consumable | it0060 |
| 7 | 939576182 | RPG | weapon | it0020 |
| 8 | 1260451758 | Grenade | grenade | it0130 |

So the health pickup is alias `598144365` (`LifePack`); `227719951`
(`EnergyPack`) is energy. Both rocket launchers are `939576182` (RPG) and
`1888087404` (Stinger).

## Corroboration in the EXE

The clean EXE contains alias immediates and small mapping functions:

```text
0x549E40  alias -> small item id (0x69..0x7F)
0x4A17D0  subweapon index -> alias
0x550E40  subweapon index -> alias
0x552FB0  array of the same aliases + lookup
```

Strings `ItemAliasCheck`, `ItemAlias`, `ItemId`, `HUD_ITEM_NAME_%s`,
`itemlist.bxm`, `ItemCureParam.bxm` and `ItemGenericParam.bxm` confirm the
table/lookup path. The names come from the data table, not from reversing the
hash.

## Tool / data

```text
reversing/addon/tools/build_item_aliases.py   extract cores, parse itemlist.bxm
reversing/addon/catalog/items.json            31 aliases with names/types
reversing/p118/alias-catalog.md               observed/verified alias table
```

Rebuild:

```powershell
python -X utf8 reversing/addon/tools/build_item_aliases.py
```

The Blender pickup panel reads `catalog/items.json`; imported markers are named
`item_<eId>_<DispName>` and the add dropdown lists all items by name.

## Notes

- `DispName` is used for UI; `Name` is the Japanese in-game name (kept in
  `items.json` as `name`).
- Type values: 0 weapon, 2 consumable, 5/15/17 upgrade, 8 money, 9 viscera,
  14 grenade, 16/18 DLC pass, etc.
- The table is static game data. Re-run the builder after a game update.
