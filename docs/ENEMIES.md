# Enemy spawns (EnemySet)

Status: implemented 2026-12-12. The **MGR Enemies** panel creates new
`SetInfo` records in `pe01_EnemySet.bxm` and exports them through the normal
Build & Install phase merge.

## Where enemies live

`phe/pe01.dat` contains `pe01_EnemySet.bxm`:

```text
NewEmSetRoot
  Corps ×32                     CORPS_00 is the active pe01 corps
    CorpsRoot > MemberList
      GroupList                 GROUP_00 … GROUP_511
        Setting                 GenerateType / AddingType / Flag / Difficulty
        diffInfo diff="2"
          EnemyList
            SetInfo             one spawn record
              SetNo             member slot / bit index
```

Each `SetInfo` carries `Id`, `SetType`, `Trans`, `TransL`, `InitialPos`,
`Rotation`, `SetFlag`, `SetWait`, `Hp`, `Room`, `PathNo`, `ParentId`,
`DropItemNormal`/`Stealth`, the Reflex/Scout view fields and the `SetNo`
child. This panel authors the fields that are understood and inherits the
rest from the group's existing records.

## Enemy type = Id

The enemy-class test is the high nibble:

```text
(Id & 0xF0000) == 0x20000
model = f"em{Id & 0xFFFF:04x}"
```

Examples: `131392 (0x20140) -> em0140 Green Cyborg`, `135184 (0x21010) ->
em1010 Gun Camera`, `184320 (0x2D000) -> emd000 Dummy model`. Ids outside the
`0x2xxxx` class (for example `0x4002F`) have no formula model.

`catalog/enemies.json` is built by
`reversing/addon/tools/build_enemy_catalog.py`, which scans the shipped
`*_EnemySet.bxm` extracts. It currently lists **49 proven types**. Names are
resolved live from `catalog.json`/`names_user.json`; thumbnails are the
existing catalog renders.

## What spawns a group

Verified in `reversing/level-structure/findings/findings-enemy-spawn-gap-analysis.md`:

- `cActEnemyGroupByNumber(corps, group)` — TRG action **0x76** — spawns one
  `GroupList`.
- pe01: TRG rec0 at `PE01_START` spawns `GROUP_00` (3 ambient tan cyborgs);
  rec4 (when `GROUP_00` is cleared) spawns `GROUP_01` (1 Gekko + 4 cyborgs);
  the custom TRG also has area-14 → `GROUP_01`.
- Adding a record to an existing group needs **no trigger edit**: the existing
  group spawner walks every `SetInfo` in the group.
- Per group there are 16 member slots (`SetNo` 0…15). The panel refuses more.
- Group `Flag=8` only plays the VR “reinforce” sound; it does not gate spawning.

The enemy panel does **not** author triggers. `GROUP_00` spawns immediately;
`GROUP_01` waits for its existing wave/area trigger. Adding to `GROUP_00` also
means the player must kill the new enemy before the `GROUP_01` wave starts.

## Panel

**MGR Enemies** (3D View → Sidebar → MGR):

1. Search by name / model / Id / hex, or filter by category
   (infantry / vehicle / boss / NPC / gimmick).
2. Select a type. The details box shows the model, `Id`, shipped usage and the
   `SetType` values observed in shipped levels.
3. Spawn settings apply to the **next new enemy only**:
   - **SetType** (0 = default; cyborgs: `1` = gun)
   - **Group / wave**
   - **Yaw**
   - **Drop to floor** (align the preview's feet to world Z=0)
   - **HP** (`-1` = game default)
4. **Add Enemy At Cursor** creates the marker in `MGR_Phase` and builds the
   merged model preview immediately.
5. **Delete Selected Enemies** removes markers plus their previews. (Enemies
   can also be moved/rotated in the viewport; the export writes `Trans` and
   `Rotation`.)

Spawn settings are deliberately not shown for already-placed enemies, matching
the pickups panel.

## Export

`mgr.export_phase` (called by Build & Install) writes
`work/editor/phase_edited/pe01_EnemySet.bxm` from the **blend markers**, using
`work/phase_current/pe01.dat` as the pristine base:

- Existing markers are matched by `mgr_enemy_src` (falling back to
  `mgr_index`). Only changed fields are rewritten: `Trans`, `Rotation`, `Id`,
  `SetType`, `Hp`. `TransL`/`InitialPos` stay untouched for existing records,
  matching the working VR exporter.
- Deleted markers drop their record (guarded by the
  `mgr_enemies_imported` scene flag, so an empty scene does not wipe the base).
- New markers clone the target group's last `SetInfo`, override `Id`,
  `SetType`, `Trans`, `TransL`, `InitialPos`, `Rotation`, `Hp` and `SetNo`,
  and append once.
- `SetNo = max(base SetNo in group) + 1`, capped at 15.
- Every build starts from the pristine base, so repeated exports are
  **idempotent**: no duplicates, and re-imported markers with a source index
  beyond the base are treated as new records again.
- Previews are never exported.

`enemies.backfill_markers()` runs on Import Level for already-imported
collections: it fills missing `mgr_enemy_src`, `mgr_enemy_id`,
`mgr_enemy_type`, `mgr_enemy_hp`, group/corps and `mgr_enemy_orig_*` from the
installed EnemySet without moving anything.

## Limitations

- `SetType` semantics are only partially decoded (cyborg `1` = gun; `15` is
  suspected shield but not confirmed in the EXE).
- `InitialPos` is not fully decoded; new records set it to the spawn position.
- Types not already used by the phase may need a `NeedList`/char-group preload;
  the panel lists all proven types, but visibility of a brand-new type should
  be checked in-game.
- Manual edits to `phase_edited/pe01_EnemySet.bxm` are overwritten; edit
  enemies through the blend markers.
