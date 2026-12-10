# ItemInsta shipped-phase usage (2026-12-10)

Status: complete. `catalog/item_usage.json` records which aliases appear in
actual shipped phases; the addon marks and blocks risky ones.

## Method

`tools/build_item_usage.py` extracts every phase DAT from the **untouched**
original tree and parses each inner `*_ItemInsta.bxm`:

```text
data001.cpk   ph1..ph7, pha, phe      93 phases
data106.cpk   phe/pe21..pe50, phf     31 phases
data107.cpk   phc (Sam DLC)           18 phases
data108.cpk   phd (Wolf DLC)          20 phases
                                     162 phases, 61 with ItemInsta
```

Scanning `MGR_ModCopy` is invalid: its `phe/pe01.dat` is the custom level and
would make user-added aliases look used.

## Result

```text
31 known aliases
21 used by shipped phases
17 used by base phases (safe for the VR phase)
 4 used only by Sam/Wolf DLC phases (DLC-only)
10 never used in any shipped phase (unused)
```

Base-used (safe):

```text
LifePack, EnergyPack, RPG, Stinger, Grenade, SmokeGranade,
ChaffGranade, EMPGranade, InfoChip(S/M/L), HddDrive, VRPda,
Freepaper, Dambole, DrumCan, LifeExtension
```

DLC-only (blocked by default):

```text
357255851  DLC3_BladeKnife   only phd/pd21,pd30,pd40,pd50
641428910  DLC2_HDD          only phc/pc10..pc50
1287641665 EnelgyExtension   phc/phd
1362910520 DLC3_HDD          phd/pd10,pd30,pd50
```

Unused (blocked by default):

```text
747163277   EneLoop
1225355094  Pepshi
921712353   FallViscera
1584914257  FallVisceraMeca
1864603368  CyborgLefthand
1699998191  AntiAirLauncher
506391446   DLC2_Pass_1
414882104   DLC2_Pass_2
1407601309  DLC2_Pass_3
1764350720  DLC3_Pass_1
```

`EneLoop` and `Pepshi` point at `ObjId itf000`, which is not present in the
base archives, so they are the most likely crash cause when added to an
ItemInsta.

## Crash build audit

The build at `2026-12-10 19:34` had 16 units (base 9 + 7 added):

```text
LifePack       598144365  base-used
DLC3_BladeKnife 357255851 DLC-only
EneLoop        747163277  UNUSED
HddDrive       1977049061 base-used
InfoChip(M)    506665947  base-used
Pepshi         1225355094 UNUSED
Freepaper      575669821  base-used
```

The three risky additions are `DLC3_BladeKnife`, `EneLoop` and `Pepshi`.

## Addon behavior

- `[UNUSED]` / `[DLC-only]` appended to the item label.
- `mgr.add_item` refuses risky aliases unless `Allow risky item` is enabled.
- **Remove Risky Pickups** deletes all risky markers in one click.
- **Delete Selected Pickup** removes the active marker and gizmo.
- Import/export of existing units is unchanged.

Rebuild usage:

```powershell
python -X utf8 reversing/addon/tools/build_item_usage.py
```
