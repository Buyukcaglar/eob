# Phase 6 — Inspector and native automap: detailed plan

Phase 6 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget from `90`: **1.5–2.5 person-months**. Input:
the analyses of ASE ([`40-ase.md`](40-ase.md)) and ASE3 ([`60-ase3.md`](60-ase3.md)), the inspector interface of
[`80-unified-engine.md`](80-unified-engine.md) §3, the native EOB1/EOB2 of Phase 4 ([`98-phase4.md`](98-phase4.md))
with the named globals and types of Phase 3 (`derived/dec/<game>/include/types.h`), and the native EOB3 of Phase 5
([`99-phase5.md`](99-phase5.md)) with the names of `EYE.RES`'s export dictionaries. Planned and started 2026-11-13 on
the owner's go-ahead ("move on to next phase"; Phase 5's manual test Q9 is left to the owner for later); the choices
of §8 are taken as recommended and can be revised by the owner.

## 1. What this phase delivers

An automap inside the native games, for all three, with the feature set of ASE (EOB1/EOB2) and ASE3 (EOB3) but
without their weaknesses: no process scanning, no hand-made symbol tables, no one-door-per-cell limit, no
stair-transition errors. It rests on:

1. **an inspector**: one read-only C interface to a running game's state (level, party, map, walls, objects,
   monsters, items, characters), implemented per core: for EOB1/EOB2 over the program's named globals, for EOB3 over
   the VM's objects by their export names. It never writes game memory, so every replay of Phases 4 and 5 stays
   identical with the automap on;
2. **an exact map model**: each cell face classified from the engine's own data (wall types and flags, the level's
   wall mapping and decorations, the script's triggers; for EOB3 the map and the level objects' classes);
3. **the automap UI** in the games' window: full map and side panel, exploration, notes, layers, tooltips, peek, level
   browser, export (an optional textured style, asked for on 2026-11-13 and built in M8c, was withdrawn by the owner on 2026-11-14, §4.5);
4. **debug tools** (off by default): teleport, reveal, identify, and editors for characters, inventory and spells,
   acting through the game's own code paths.

## 2. Targets

| Game | State read from | Map model from |
|---|---|---|
| EOB1 (`EOB.EXE` 1.7) | the program's globals (`currentLevel`, `currentBlock`, `currentDirection`, `levelBlockProperties[1024]`, `monsters[30]`, `items[]`, `party[6]`, `levelDecorationProperties[]`, `specialWallTypes[]` …; `types.h`) | `walls[4]` per block + the wall-type flags + the level's INF (wall mapping, decorations, script triggers) |
| EOB2 (`START.EXE` 1.1) | the same globals in EOB2's forms (10-byte blocks, EOB2's monster and item records) | as EOB1, with EOB2's INF extensions |
| EOB3 (GOG `EYE.RES`) | the VM's objects by export name: `kernel.party_*`, `dungeon.lvlmap[1024]`, `dungeon.lvlobj[3072]`, `entities.x/y/lvl/region/next`, `NPC.hitpts`, `items.*`, `PC.*` | `lvlmap` cells + level objects (1000–1999) by class (doors, stairs, teleporters, levers, niches, solid and illusionary walls) |

The automap code is new and GPL (`src/automap/`, `src/inspect/`); EOB1/EOB2 need no accessor in `derived/`: the
program library already hands its state variables to the host by name (§4.1). ScummVM's
EOB automap (GPLv3, 2026.4.0) and Thirdeye may be read and, being GPL, reused in `src/` with attribution
(`95-prior-art.md`); ASE's code and curated data are not used (`40` §9).

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| A1 | **Inspector parity**: for every replay of the suites (EOB1, EOB2 of Phase 4; EOB3 of Phase 5), the inspector's view of the native game (level, party square and facing, the map's cells and faces, monsters with square and hit points, items on the floor, characters) equals the same view read from the oracle's memory at every mark | `tools/inspect/check.py --suite` (new) |
| A2 | **Exact map**: every level of each game renders fully revealed from the game's data; the map agrees with the replays (every square the party stood on is drawn walkable, every refused step faces a drawn wall, door or object); door, button, lever, stair and teleporter faces come from engine data, not a hand-made table | `tools/inspect/levels.py` exports all levels (EOB1 12, EOB2 16, EOB3 14) with golden hashes; the replay consistency check in A1's tool |
| A3 | **Exploration**: the reveal rule (the party's square and the faces it sees; EOB3 by the VM's own view lists), stored per save slot beside the save (never inside the original's files), restored with the slot; the original saves stay byte-identical (N6, Q5) | unit tests; the suites' file comparisons unchanged |
| A4 | **Automap UI**: full-screen map and side panel; zoom; layers (monsters, items, notes, buttons, illusionary walls); hover tooltips (monsters with hit points, items with the game's identified/unidentified names, notes); notes on cells; peek; level browser of visited levels; PNG export; coordinates and level name; keyboard and mouse; on in the games' SDL3 window | headless scripted UI tests (`--events` with automap keys, shots compared to golden); the owner's manual test (A8) |
| A5 | **Withdrawn** (owner, 2026-11-14; §4.5). Was: a textured style, the map drawn with the game's own textures, toggled by the player | — |
| A6 | **No influence on the game**: with the automap open, used and closed, every replay of the suites passes unchanged; the automap's keys and clicks never reach the game | the suites run with the automap enabled and exercised (`tests/run.py --port --automap`) |
| A7 | **Debug tools** (off by default, behind a setting): teleport, reveal level, identify items, character/inventory/spell editors, each through the game's own code paths or data rules; a save made after using them is marked | unit tests on the inspector's write paths; editors round-trip through the save codec |
| A8 | **Playable**: the owner uses the automap in all three games (manual test recorded in §6) | owner |

ASE/ASE3 extras that are not exit criteria: importing ASE/ASE3 `Explored_NN.dat` files (WP10, optional), the
clue-book hints (never shipped; an optional loader for a user-supplied hint file only, §8 D4).

## 4. Design decisions

### 4.1 The inspector (`src/inspect/inspect.h`)

The interface of `80` §3, extended to what the UI needs: `game()`, `level()`, `party_pos()`, `map_size()`,
`cell()` (four faces and the cell's flags, already classified, §4.2), `objects_at()` (doors, levers, niches, stairs,
teleporters with their state), `monsters()`, `items_at()`, `party()`, and an event stream (moved, turned, level
changed, saved, loaded) so the automap updates when the game changes, not by polling. The views are plain structs
(`cell_view`, `monster_view`, `item_view`, `member_view`), the same for all three games.

* **EOB1/EOB2** (as built, `src/inspect/inspect.c`): the program library of Phase 4 already writes the game-state
  digest's variables (`derived/port/<game>/sched.tsv`, kind `state`: `party`, `currentLevel`'s block, `items`,
  `monsters`, `levelMap` …) in the original's layout for the check against the oracle. The same function, extended
  by the rows of kind `inspect` (what the inspector needs and the digest leaves out), is handed to the host with the
  variables' names and sizes (`PcApi.set_inspect`, API version 2; `rtl_inspect_bytes`/`rtl_inspect_vars` in
  `src/platform/rtl/state.c`, the table generated by `tools/port/build.py`). The inspector reads the views from those
  bytes by the records' offsets of `types.h`. Each program sets it at its start and the PC drops it when the program
  ends, so EOB1's START → INTRO → EOB changes are followed without stale pointers.
* **EOB3** (`src/inspect/inspect3.c`): the VM's objects (RTOBJECT's `objlist`), each variable found by the names the
  class and its ancestors export (`EXPT` dictionaries, as `10` §7 and `60` §9 propose), at its offset in the
  instance's statics, the root class's first; nothing hard-codes offsets or object numbers. The dictionaries are
  read from `EYE.RES`'s bytes, never loaded into the VM's arena (A6).
* **The oracle side** (for A1): `tools/inspect/views.py` writes the same text from the oracle's memory: EOB1/EOB2
  from the same digest bytes as the schedule recorder reads them (`tools/oracle/schedule.py`), EOB3 from the oracle's
  object list (`HD_entry`: data, size, …, `user` = the class) and the same dictionaries (`tools/inspect/eyeres.py`).
  Both sides write their views at each replay mark, at the same sync point as the mark's frame (`EOB_INSPECT=1` for
  the oracle; `--inspect-out` for the hosts and `vmrun`); `tools/inspect/check.py` compares them line by line.

### 4.2 The map model (`src/automap/model.c`)

Per face: wall, open, door (closed/open, with its kind), button/lever/switch, niche, keyhole, illusionary wall,
bashable wall, stairs up/down, teleporter, pressure plate, pit/hole, decoration. EOB1/EOB2: the wall number of the
face (`walls[4]`) through the wall-type flags (passable, door, …) and the level's decoration mapping, plus the INF
script: its triggers and the commands they run (teleport, change level, set wall) mark teleporters, stairs and
pressure plates; the INF reader already exists in the game's C and its format is documented (`20`). EOB3: `lvlmap`
(0xFF open; EYE.RES's map resources 5–18, and the replays show the live map never differs from them) and the level's
feature objects by class (`src/automap/eob3.c`). A class is classified by its ancestor right below `features` (`doors`,
`teleporters`, `levers`, `buttons`, `locks`, `niches`, `pressure plates`, `solid wall`, `wall of force`, `spell
projectors`, `grates`). A short table covers the classes that derive from `features` directly (`illusionary wall`,
`maze passage`, `tree`, `movable trees`, `ruins rubble`, secret buttons, wall spikes); everything else on a wall is a
decoration. An object stands on its whole square (`region` 15) or on some of its sides (`region` bits 1 north, 2
east, 4 south, 8 west); `decflags` 0x8000 marks it disabled (an opened wall, a teleporter not yet working).
Statically, the objects are the game's starting files `SAVEGAME\LVLnn_00.BIN` (save_range records). In play, and in
the replay check, they are the objects as they are now. Level names: EOB3's own (its map resources are named,
"Temple of Lathander 4"); EOB1/EOB2 short names of our own (§8 D5).

### 4.3 Exploration (as built in `src/automap/automap.c`)

ASE's rule for EOB1/EOB2 (the party's square, and each neighbour's face toward it; a neighbour's floor when it is
open), extended by what the 3D view shows (the blocks the renderer draws). For EOB3, the VM's own visibility lists
(`dungeon.view_X/view_Y`, `60` §9). Stored per level as bits (floor + 4 faces), per save slot, in a sidecar beside the
save (`save/<game>/automap/slot_NN.map`), written when the game saves and read when it loads (the inspector's saved
and loaded events), so loading an old save brings back that save's map. Notes live in the same file.

As built: the cone of the 3D view (up to three squares ahead and two to each side, through passable squares) for all
three games; for EOB3 the VM's `visible` list is added to it, since that list lags a step and leaves out squares the
view shows. Nothing is marked while the party's square is not passable (the frames of a level load). The sidecar is
text (`EOBAUTOMAP 1 <game>`, `pos L S X Y`, `seen K <2048 hex digits>`, `wallset K ORD`, `note K CELL text`), keyed
by level (EOB2: level * 2 + sub-level). The save events come from the hosts' file layer, by file name: EOB1
`EOBDATA.SAV` (slot 0), EOB2 `EOBDATA0-5.SAV`, EOB3 `SAVEGAME\ITEMS_nn.BIN` (the VM's `save_range`/`restore_range`;
slot 00 is a new game). A write saves the sidecar; an EOB1/EOB2 read is taken on the first frame (within about ten
seconds) the party stands on the sidecar's square, so a read that is not a load changes nothing; EOB3 reads
`ITEMS_nn.BIN` only to load. A new game forgets the map.

### 4.4 The UI (as built: `src/automap/automap.c`, `draw.c`, `font.c`, `am_sdl.c`, the hosts)

Drawn by the host over the game's 320×200 frame at the output resolution (the game's frame buffer is never touched).
**Tab** opens the full map, and the game pauses while it is open: the host stops delivering timer ticks and input,
so nothing in the game advances (§8 D2). A **side panel**
shows a live mini-map when the window is wider than 4:3. Inside the map: ASE's keys where they fit (A note, Z peek,
B/M/I/N/W layers, PgUp/PgDn zoom, Ctrl+M export), the mouse for hover and the level browser. Keys
and clicks the automap takes never reach the game; replays (with `--events`) are unaffected (A6).

As built: the core draws into an ARGB frame with no window system (`draw.c`, our own 5x7 font in `font.c`, a stored
PNG writer); `am_sdl.c` is the SDL3 side (the map screen's loop, which pauses the game by not returning, and the side
panel). Keys: Tab/Esc close, M I W B N layers (default items, notes, buttons), A note (on the hovered square or the
party's), Z peek, PgUp/PgDn and the wheel zoom, arrows pan, `[` `]` browse the visited levels, Home back
to the party, Ctrl+M a PNG of the level in `<save>/automap/`. Tooltips: monsters with hit points (EOB3 by class
name), items by the game's own names (EOB1/EOB2 `ITEM.DAT`, identified or not), notes. The hosts: EOB1/EOB2
(`src/platform/host/main.c`), EOB3 (`eob3_main.c`, `vmrun.c` for the checks). Tests drive the core with a script
(`am_script`: keys, typed text, mouse, levels, shots) run when a replay ends (`--automap-script`, `--automap-shots`).

### 4.5 The textured style (withdrawn)

Built in M8c (WP9): each solid square drew the nearest front wall of its wall set (EOB1/EOB2 `.VCN`/`.VMP`/`.PAL`,
EOB3 the `X walls` shapes of the set its script stores in `dungeon.wallset`) and each floor the floor before the
party, toggled with T. The wall art is drawn for the 3D view's perspective and looked wrong seen from above; a raised
variant (block tops from the picture's top band, the face squeezed onto the south side) was tried on 2026-11-14.
The owner withdrew the style the same day: the automap has the plain style only, T is unused, and
`<save>/automap/settings.txt` is no longer written or read.

A separate oblique renderer was implemented on `codex/pseudo-3d-automap` on 2026-12-03 after a new visual study.
It uses upright texture planes and source-ground sampling, keeps plain mode, and restores T as the view toggle;
Q/E rotate by 90 degrees and F1 shows controls. Presentation preferences use `automap/view.cfg` separately
from exploration. See [the implementation and study](9e-automap-perspective-study.md).

### 4.6 Debug tools

Off unless enabled in the settings. Teleport and level change go through the game's own routines (EOB1/EOB2: the
movement and level-change functions of the game's C; EOB3: `change_level` and the kernel's update flags), never by
raw writes to the position. Editors are generated from the type information (`types.h` for EOB1/EOB2, export
dictionaries for EOB3) and validate against the game's own tables (race/class/alignment). A save made after using
them gets a mark in the sidecar.

As built (`src/inspect/inspect.h` "debug tools", `src/automap/automap.c` `debug_key`): off unless the host's setting
allows them (`automap_debug=1` in `<game>.ini`, or `--automap-debug`); F2 in the map opens their panel.

* **Writes.** EOB1/EOB2 write through the program library's state table, the same variables the views are read from
  (`PcApi.set_inspect_write`, API version 3; `rtl_inspect_write` maps the original's layout to the host's and refuses
  a write over a record's pointer). EOB3 writes the VM's statics by the variables' export names, as it reads them.
* **Character editor** (`insp_member_set`): hit points (at most the maximum; -10 is the game's dead), maximum hit
  points (a lower maximum lowers the hit points), food 0-100, the six statistics 3-25 (current and maximum together).
  H heals to the maximum.
* **Spells** (`insp_spells_restore`): the memorised spells ready again, as a rest makes them (EOB1/EOB2: a cast
  spell's number is negative until the rest; EOB3: `spell_cnt` set from `spell_stat`, `60` §6).
* **Items** (`insp_identify`): the items the party carries identified (EOB1/EOB2: flag 40h, what the game's identify
  sets). EOB3: not offered; the identified bit of `items.itmflags` is not known (`60` §12, question 7).
* **Reveal**: every square of the level shown counted as seen (the automap's own record, nothing in the game).
* **Teleport** (`insp_teleport`, G with the mouse on an open square of the party's level): EOB1/EOB2 set
  `currentBlock` and `sceneUpdateRequired`, the redraw a turn asks for (a row of kind `inspect` in `sched.tsv`);
  EOB3 sets `kernel.party_x/party_y` (and the characters' squares where they are entities) and `update`/`plr_update`.
  The square's own events are not run, as with the game's own teleports onto a square. No level change: the level
  loaders are the game's and are not called from outside it.
* **The mark**: once a tool changed the game, the next save's sidecar says `debug 1`, and loading that save keeps the
  mark (the map's title shows `[debug]`); a new game or a save without the mark clears it.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Inspector API** and its EOB1/EOB2 implementation: the program libraries' state table, the host side, events | `src/inspect/inspect.h`, `inspect.c`; `PcApi.set_inspect` |
| WP2 | **EOB3 inspector**: by export names over the VM | `src/inspect/inspect3.c` |
| WP3 | **Oracle views and the parity check** (A1) | `tools/inspect/views.py`, `eyeres.py`, `check.py` |
| WP4 | **Map model**: EOB1/EOB2 wall classification and INF triggers; EOB3 class table | `src/automap/model.h`, `model.c`, `eob12.c`, `eob3.c`, `wwfile.c` |
| WP5 | **Level export and golden renders** (A2), the replay consistency check | `tools/inspect/levels.py`, `tests/golden/automap/` |
| WP6 | **Exploration and sidecar storage** (A3) | `src/automap/explore.c` |
| WP7 | **Renderer, plain style**: icons, party, monsters, items, notes; legend | `src/automap/render.c` |
| WP8 | **UI in the three front ends**: map screen, side panel, input routing, tooltips, notes, peek, layers, browser, export | `src/automap/ui.c`, `src/platform/host/` |
| WP9 | **Textured style** (A5), withdrawn by the owner on 2026-11-14 | — |
| WP10 | **Debug tools** (A7), optional ASE/ASE3 explored-file import | `src/automap/debug.c` |
| WP11 | **No-influence check** (A6): the suites with the automap exercised | `tests/run.py --automap` |
| WP12 | **Documentation**: this file's §6, `00`, `90`, `40`/`60` addenda | |

## 6. Status

Started 2026-11-13.

| Exit criterion | Status |
|---|---|
| A1 | **met 2026-11-14 (M8a)**: `python -I tools/inspect/check.py --suite -j 4` (also `tests/run.py --inspect`): 22 replays (EOB1 7, EOB2 6, EOB3 9), views equal at every mark (89 marks), the port check's digests and files and the AESOP VM traces equal in the same runs |
| A2 | **met 2026-11-14 (M8b)**: `python -I tools/inspect/levels.py` builds every level's model from the game's files and checks it against `tests/golden/automap/` (EOB1 12, EOB2 22 with the sub-levels of levels 1, 3, 7, 8, 11 and 16, EOB3 14); `levels.py --replays` (also in `tests/run.py --inspect`): at all 67 marks of the 22 replays that are in a game, the model built with the live walls (EOB1/EOB2) or the live objects (EOB3) draws the party's square walkable, and EOB3's live map equals EYE.RES's. Deviation: the views are taken at marks only, so a refused step is not observable and that clause is not checked; the live-map equality is checked instead |
| A3 | **met 2026-11-14 (M8c)**: the reveal rule and the sidecars as §4.3; `tools/inspect/automap_ui.py` (also in `tests/run.py --inspect`) hashes the sidecars the save/load replays leave (EOB1 `eob1-saveload`, EOB2 `eob2-saveload`, EOB3 `eob3-camp`: written at the save, taken back at the load) and those of the debug cases; the original saves are unchanged (the suites' file comparisons in A6's run). Deviation: checked through the replays' saves and loads rather than separate unit tests, which would only restate the code |
| A4 | **met 2026-11-14 (M8c)**: `automap_ui.py` drives the map in six replays (two a game) with a script after the replay ends (`--automap-script`: open, layers, a typed note and its tooltip, hover, peek, zoom, pan, the browser, reveal, the side panel, a small window, close) and compares every screen's SHA-1 with `tests/golden/automap/ui.hashes` (162 files since the textured style was withdrawn; 222 at M8c). Deviation: the script runs at the replay's end instead of inside `--events`, since an event is the game's input and the automap's keys must never be (A6); the SDL side (`am_sdl.c`: the window's keys, the pause, the panel) is the owner's test (A8) |
| A5 | **withdrawn 2026-11-14** by the owner (met in M8c, then removed; §4.5). `automap_ui.py` still renders every level of the three games (EOB1 12, EOB2 22, EOB3 14) fully revealed, hashed with the rest |
| A6 | **met 2026-11-14 (M8c)**: `tests/run.py --port --automap -j 4` (the automap opened, used and closed every 5 frames): the port suite 13/13 equal (digests and files), the AESOP suite 9/9 (traces and files), the cut-scenes 4/4. The automap's keys go to it only (`pump` takes Tab when no events are scripted; the map's loop takes the rest) |
| A7 | **met 2026-11-14**: §4.6 as built; the debug cases of `automap_ui.py` change a character's hit points and strength in each game and read them back (`state`), heal, restore spells, identify, reveal, teleport (EOB2, EOB3; EOB1's party faces a wall there and the refusal is checked), then save: the sidecar is marked. Deviations: no inventory editing (moving items needs the game's own item chains, `60` §9) and no level change in the teleport; EOB3 has no identify |
| A8 | **closed 2026-11-28**: closed by the owner on 2026-11-28: the checklist is not walked step by step; the owner plays the games and reports problems as they meet them (§6.1 stays as a guide) |

* **WP1 done**: `src/inspect/inspect.h` (views `InspPos`, `InspCell`, `InspMonster`, `InspItem`, `InspMember`;
  events moved/turned/level/program by `insp_poll`), `inspect.c` for EOB1/EOB2 over the program libraries' state
  table (`PcApi.set_inspect`, API version 2; rows of kind `inspect` in `sched.tsv` join the digest's), linked into
  `eob1`/`eob2`; the hosts write the views at each mark with `--inspect-out FILE` (free and schedule modes). EOB1's
  square fields: `assignedObjects` holds the items and `drawObjects` the INF script offset (`loadLevel`), the reverse
  of EOB2's names.
* **WP2 done**: `src/inspect/inspect3.c` over the VM, in `vmrun` (`--inspect-out`); the views list every object of the
  current level (`entities.lvl`), with hit points where the class has `hitpts`, and the party from `kernel.player[6]`.
* **WP3 done**: `tools/inspect/views.py` (EOB1/EOB2 from the schedule recorder's bytes, EOB3 from RTOBJECT's
  `objlist`: `HD_entry.user` at +20 is the class), `eyeres.py`, `check.py`; `tools/port/check.py` and
  `tools/aesop/check.py` take the views along (`inspect=True`, `--inspect`); unit tests `tests/unit/test_inspect.py`.

* **WP4 done**: `src/automap/`: `model.h` (squares, faces, features incl. pits), `eob12.c` (the executable's wall
  presets, the INF's wall mapping and doors, EOB2's sub-levels, the trigger scripts scanned for stairs, pits,
  teleporters, plates, messages, spinners, damage), `eob3.c` (§4.2), `wwfile.c` (PAK, CPS/LCW), `model.c` (the text).
  EOB3's views gained `flags` (the objects' `decflags`) on both sides; A1 re-run for EOB3, 9/9 equal.
* **WP5 done**: `src/automap/amtool.c` (`--walls`, `--objects`), `tools/inspect/levels.py`, `tests/golden/automap/`
  (hashes only, no game data), `tests/unit/test_automap.py`. Graves were first drawn as obstacles; the replays put the
  party on one, so they are floor decorations now.
* **WP6–WP8 done** (as one module, not the planned `explore.c`, `render.c`, `ui.c`): `src/automap/automap.h`,
  `automap.c` (state, exploration, sidecars, drawing, keys, the script), `draw.c`, `font.c` (our own 5x7 font),
  `am_sdl.c` (SDL3); the hosts `src/platform/host/main.c`, `eob3_main.c`, `src/aesop/vmrun.c`; the file events
  (`pc_on_file` in `dos.c`, `aesop_on_file` in `persist.c`); the replay frame (`pc_on_replay_irq0`).
  `tools/inspect/automap_ui.py`, `tests/run.py --automap`. Found on the way: an EOB1/EOB2 load was taken only when the
  party's square jumped; it is now taken on the first frame the party stands on the save's square.
* **WP9 done, then removed** (2026-11-14, the owner): `src/automap/textures.c`, `amtool --textures`, `am3_wallset`
  and the sidecars' `wallset` lines are gone; the inspector keeps `InspPos.wallset`.
* **WP10 done** (without the optional ASE/ASE3 import): the debug tools (§4.6); `PcApi` version 3.
* **WP11 done**: the final run on the committed M8c code (`0ed7fdf`), `tests/run.py --port --automap --no-unit -j 4`
  on 2026-11-14: the port suite 13/13 equal (digests and files), the AESOP suite 9/9, the cut-scenes 4/4.
* **WP12 done**: `00-README.md`, `90-roadmap.md` (Phase 6 done), `40-ase.md` §8.5 and `60-ase3.md` §9 (as built).

### 6.1 A8: the owner's manual test (checklist)

`build/port/bin/eob1.exe`, `eob2.exe`, `eob3.exe` (since Phase 7 one `eob.exe`: its launcher, or `eob --play <game>`, with `eob.ini`; their `.ini` beside them names the game's directory; saves in
`build/port/bin/save/<game>/`, the automap's sidecars in its `automap/`). In a window wider than 4:3 for the side
panel. For steps 9-10 add `automap_debug=1` to the game's `.ini`. Each step, in each of the three games: works, or
what went wrong.

1. **Open and close**: in the dungeon, Tab: the full map, the game stopped (monsters and timers wait); Tab or Esc:
   back, the game goes on where it was; the key never reaches the game.
2. **Exploring**: walk a few corridors; the squares and walls seen appear, the squares stood on are lighter;
   stairs, doors (open/closed), buttons, levers, niches, teleporters and pressure plates where the game has them.
3. **Side panel**: a window wider than 4:3 shows the live mini-map beside the game, following the party.
4. **Layers and tooltips**: M (monsters), I (items), W (illusionary walls), B (buttons), N (notes); the mouse over a
   square names its monsters (hit points), items (the game's names, unidentified until identified) and notes.
5. **Notes, zoom, browse**: A writes a note on the square under the mouse (Enter keeps it); PgUp/PgDn or the wheel
   zoom, the arrows pan, Home comes back; after a level change, `[` and `]` show the levels visited.
6. **Export**: Ctrl+M writes the level's PNG into `save/<game>/automap/`.
7. **Save and load**: explore, save into a slot, explore more, load that slot: the map is as it was at the save;
   quit and start again, load: the same map; a new game starts with an empty map.
8. **Debug tools**: F2 in the map: change a character's hit points and a statistic (Left/Right), H heals, S restores
   spells, I identifies the carried items (EOB1/EOB2), R reveals the level, G with the mouse on an open square moves
   the party there and the 3D view follows; `[debug]` shows in the title.
9. **The mark**: save after using them, load: `[debug]` is still there; the game's own save loads in DOS as before.
11. **Feel**: the map opens at once, the game's speed after closing it is the same; nothing in the game changes from
    looking at the map.

## 7. Order

WP1–WP3 first (the inspector and its check are what everything else reads), then WP4–WP5 (the map is right before it
is drawn), WP6–WP8 (the usable automap), WP9 (textured, later withdrawn), WP10–WP11, WP12 alongside. Milestones committed on `main` (not
pushed): M8a (inspector parity, A1), M8b (exact maps of every level, A2), M8c (the automap playable in the three
games, A3–A6), the exit.

## 8. Owner decisions (taken as recommended on 2026-11-13; revisable)

1. **D1 Where the map is shown**: in the game's window: a full-screen map on Tab and a live side panel when the
   window is wider than 4:3; no separate window (ASE's docking becomes unnecessary).
2. **D2 Time while the map is open**: the game is paused (the host stops its clock), so looking at the map is safe in
   combat; the side panel does not pause.
3. **D3 Exploration storage**: a sidecar per save slot beside the saves (`save/<game>/automap/`), never inside the
   original save files, so saves stay interchangeable with DOS.
4. **D4 Hints**: none shipped (ASE's are SSI's clue book); an optional loader for a hint file the user supplies.
5. **D5 Level names**: EOB3's own; for EOB1/EOB2 our own short names, written for this project.
6. **D6 Spoilers**: monsters and items are shown only on explored cells, and the monster layer starts off;
   illusionary walls stay walls until found unless the layer is on.
7. **D7 Debug tools**: off by default, enabled in the settings; saves made after their use are marked.
8. **D8 Name**: "Automap", not "All-Seeing Eye" (ASE's author's name for his tool, `40` §9); credit ASE/ASE3 as the
   inspiration in the docs and the About box.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| EOB1/EOB2 triggers (teleporters, stairs, pressure plates) live in INF scripts | some faces misclassified | read the scripts' trigger commands; a small per-level override table of our own as a last resort, checked by A2's replay consistency |
| Reading globals across a program change (EOB1's three programs) | stale pointers | the accessor table is taken again on each program load; the inspector is idle between programs |
| The side panel needs a wider window | no mini-map at 4:3 | the full map on Tab always works |
| Pausing the game while the map is open | a replay could differ | the pause is the host's (no ticks delivered); A6 runs the suites with the map exercised |
