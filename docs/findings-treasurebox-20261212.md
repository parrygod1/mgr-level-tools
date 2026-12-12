# Breakable TreasureBox encoding (2026-12-12)

Status: decoded from the EXE + 154 vanilla boxed units; implemented in the
Blender addon (`items.py`) and verified by an export/re-read round trip.
In-game confirmation of a toggled box is still pending (user Build & Install).

## Where it lives

Only in the ItemInsta unit: `InstaUnit.eFlag` in `pe01_ItemInsta.bxm`.
It is **not** an LY2 prop property, not a TRG record, and not a model choice:

- Parser `FUN_0094a410@0x94a410` reads `eAlias->+0x48`, `eFlag->+0x4c`,
  `ePos->+0x10`, `eRoom->+4`, `eWork1->+0x5c`.
- Spawn gate `FUN_00954e90@0x954e90`: when `(eFlag & 0x40000000) == 0` the
  pickup spawns plain; otherwise it requests the `"TreasureBox"` entity
  (`0x71000`; DLC2 `0x71002`, DLC3 `0x71004`) and initialises it with the
  InstaUnit. The box mesh comes from that entity template — `ba5041`
  ("VR Box") is an unrelated static prop.
- Break gate `FUN_005ebf50@0x5ebf50`: if the lock bit below is set the box
  cannot break (`return 0`) until the lock is cut. Damage rejection is in
  `FUN_005ebe20`; lock creation in `FUN_005ebbd0` (entity `"TreasureBoxLock"`
  `0x71001`), which is what reads the predicate `FUN_0094a210`:
  `(*(uint*)(p+0x4c) & 0x4000000) != 0`.
- On break `FUN_005e8b40@0x5e8b40` spawns the contained item from the same
  unit's alias at the same position. There is no second unit or link record.

## Values (toggle only these two bits)

| Panel option | eFlag bits | Meaning |
|---|---|---|
| None | clear both | plain pickup, no box |
| Red | `\| 0x40000000` | box opened by simply attacking it |
| Blue | `\| 0x40000000 \| 0x04000000` | locked box; precise cut first |

Vanilla tally: 154 boxed units = 110 unlocked (red), 44 locked (blue).
All other `eFlag` bits (e.g. `0x80000000`, `0x01000000`, `0x00800000`) are
consumed elsewhere in spawning and must be preserved when toggling.
`eWork1` is **not** the colour: for money items it is the amount.

Current custom phase: `item_05_InfoChipM` has `eFlag=0x40000000` (red) and
`item_03_SmokeGranade` is also red; the other seven units have no box.

## Addon implementation

- `items.py`: `BOX_BITS`, `box_type_for_eflag()`, `eflag_for_box()` (clears
  only `0x44000000`, preserves every other bit), `marker_box_type()`.
  Import stores the original `eFlag` as a hex string (Blender ID ints cannot
  hold values >= 2^31) and sets the marker's box type. `_update_unit` writes
  the toggled bits (preserving the rest); brand-new units get exactly the
  box bits. `_changed()` notices box-only edits so moving nothing still
  exports the toggle.
- Panel: **Breakable box** dropdown (None / Red box / Blue box) appears
  **only in the spawn settings for a new pickup** in the MGR Pickups panel
  (Scene enum `mgr_item_box_type`, read by `mgr.add_item`). It deliberately
  does **not** appear for selected/placed pickups — those keep the box they
  were imported or spawned with (still stored per marker and exported).
  There is no pickup-details/box UI in the MGR Level Editor panel.
- Because the setting lives on the ItemInsta unit, LY2 props have no
  breakable-box setting anywhere — setting it on a prop root would have no
  effect in game. Prop details (name, cuttable, stats, …) live in the MGR
  Prop Catalog panel for the list-selected entry, not in the Level Editor
  panel on scene selection.

## Evidence files

`reversing/_scratch/treasurebox4.txt`, `DumpTreasureBox4.java`,
`vanilla_boxes.txt`, `tally_box_flags.py`, `check_pe01_box.py`,
`verify_box_export.py` (untouched export keeps all 9 eFlags; toggles write
`0x40000000` / `0x44000000` and preserve `0x80000000` on HDD/VRPda).
