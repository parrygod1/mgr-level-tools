# Cuttable props + enemy spawn models (2026-12-12)

Status: decoded in the EXE and against the full catalog; implemented as
display-only information in the Blender addon. No game data is written by
either feature.

## Cuttable = `<model>_DRInfo.bxm` (DamageRigid), model-side

There is **no cuttable flag in LY2** (all 45 groups in r301/r302 have
`flags_a = flags_b = 0`, and the per-instance words vary within a group).
The Havok `breakableBody` field in every `*_col.hkx` is just the generic
`hkpEntity` layout — a red herring.

The real mechanism:

- Loader `FUN_00aa94c0`: if `<model>_DRInfo.bxm` exists in the model DAT it
  is parsed (`FUN_0092b4e0` → `DamageRigidList`) and the object becomes a
  DamageRigid (`|0x80000`). The command parser `FUN_0092aeb0` handles
  `DEL`, `DELALxx`, `RTIME`, `BULLET`, `CUTOFF`.
- DRInfo levels `Lv0..Lv4` carry `Hp`, `ColList`, `MeshList`, `Command`.
  Examples: `bm0034` rock `Hp 1 → DELAL02`; `ba0021` palm `Hp 5 → CUTOFF`
  (cuts in half, stump remains); `bm017b` police car `Hp 5 → DEL00`.
- `<model>_param.bxm` key `EnemyNoBreak` (218 models, all `"1"`): enemies
  will not break it, the player still can. `CutZanMode` exists in the same
  loader but is set by 0 of 1322 shipped models — useless as a signal.
  `CutFixed` (7 models) has no EXE xref; semantics unverified, not used.

Catalog scan (all 1322 extracted DATs): DRInfo present in **192** models
only (`bm` 151, `bh` 24, `ba` 17; `em/pl/wp/it/et` none).

Discrepancy worth knowing: `ba0053` (the accepted p118 beach gate) has no
DRInfo — only `_col.hkx` + a minimal `_param.bxm` — so by this mechanism it
is **not** DamageRigid-breakable, despite notes calling it "cuttable"
(presumably it reads as a dynamic rigid body). The addon therefore reports
it as "Not cuttable (no DRInfo)".

Implementation: `prop_info.drinfo_info()` parses `_DRInfo.bxm` (Lv0 Hp,
first break Command) and `EnemyNoBreak`, cached per model. The details box
for the **list-selected entry in the MGR Prop Catalog panel** shows e.g.
`Cuttable - cuts in half (CUTOFF HP 5)` or `Not cuttable (no DRInfo)`;
actor/item categories report `n/a`. Scene prop selection shows no prop
details in the Level Editor panel.

## Enemy spawn model = `emXXXX` encoded in the SetInfo Id

SetInfo parser stores `atoi(Id)` and `SetType`; the enemy-class test is
`(id & 0xF0000) == 0x20000`. The model id is exact:

```text
model = f"em{int(Id) & 0xFFFF:04x}"        (Id = 0x20000 + int(suffix, 16))
```

Verified: 131125→em0035 Desperado Gekko, 131440→em0170 Heavy/Berserker,
131392→em0140 Green Cyborg, 131396→em0144 Desperado Cyborg,
131394→em0142 Tan Cyborg, 131200→em0080 GRAD, 131185→em0071 Desperado
Mastiff, 131360→em0120 Slider, 131120→em0030 Green Gekko. Ids outside the
`0x2xxxx` block (e.g. p118 `262191 = 0x4002F`) have no formula model.

`SetType` does not change the body; for cyborgs it selects weapon/behaviour
(empirically em0144 SetType 1 = gun; SetType 15 = shield is **not**
confirmed in the EXE). `SubPhase PlayerPos` spawns carry no enemy Id —
only enemy SetInfo markers can show a model automatically; spawn markers
accept a manually typed model id for display.

Implementation: `phase.enemy_model_for()` / `enemy_label()` give the model
and friendly name; `enemy_preview.py` merges **every non-variant part** of
the model into one mesh (materials + UVs kept) under the marker, unselectable
and non-rendering by default. Do not drop parts by vertex count: that kept
damage decals and cut real body parts (Gekko lost its upper legs, cyborgs
lost arms/armour), which is what made the first previews look wrong.
Previews (and prop-handle conversion) run **automatically on Import
Level** — including for already-imported collections in an existing scene;
there are no panel buttons for them. Per marker, the Model ID field +
Apply/Toggle buttons in the
"Enemy/Spawn Model Preview" section allow overrides. Previews are never
exported — phase export reads only positions/yaw, as before.

## Evidence files

`reversing/_scratch/cuttable_ghidra.txt`, `enemynobreak_ghidra.txt`,
`cutkeys_ghidra.txt`, `cut_catalog_scan.json` (1322-model scan),
`probe_cut_catalog_scan.py`; EXE dumps in
`level-structure/ghidra/enemy-unit-deep.txt`.

## Spawn panel (2026-12-12)

`MGR Enemies` adds new `SetInfo` records; see `docs/ENEMIES.md`. The Id class
test is the whole `0x2xxxx` block (`(Id & 0xF0000) == 0x20000`), which also
covers `0x21010 -> em1010` and `0x2D000 -> emd000`. Export rebuilds from the
pristine `work/phase_current/pe01.dat` plus the blend markers, so add/delete is
idempotent; the three custom `GROUP_00` positions are carried by the markers.

