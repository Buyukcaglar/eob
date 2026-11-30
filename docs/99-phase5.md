# Phase 5 — EOB3 / AESOP native: detailed plan

Phase 5 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget from `90`: **4.5–7.5 person-months**. Input:
the AESOP analysis ([`10-aesop.md`](10-aesop.md), [`11-aesop-vogons-thread.md`](11-aesop-vogons-thread.md)), the EOB3
program set ([`50-eob3.md`](50-eob3.md)), CHGEN's matching C of Phase 3 (`derived/dec/eob3/chgen`), and Phase 4's
native platform ([`98-phase4.md`](98-phase4.md)). Planned and started 2026-11-13 on the owner's go-ahead ("Start
Phase 5, do not stop until it is fully completed unless you have to ask questions for me"); the choices of §8 were
taken as recommended and can be revised by the owner.

## 1. What this phase delivers

Eye of the Beholder III (GOG "4.1.60") as one native program for Windows (Linux and macOS: Phase 10, `90`). EOB3 is not Westwood code: its
game logic is 376 classes of AESOP bytecode in `EYE.RES`, run by John Miles' AESOP/32 virtual machine
(`INTERP.EXE`), with three 16-bit helpers chained through a launcher stub: `CINE.EXE` (cut-scenes), `CHGEN.EXE`
(character generation, Westwood EOB2 code) and `CHARCOPY.EXE` (EOB2 party import). The port:

1. **runs the user's unmodified `EYE.RES`** on a new AESOP VM written in portable C (the bytecode is the game; saves
   depend on its class ordinals and instance layouts, `10` §11);
2. **is checked against the original VM step by step**: the original `INTERP.EXE` runs in a new 32-bit protected-mode
   oracle (§4.1); under a replay the native VM receives the inputs the original's VM received and must reproduce its
   message dispatches, its object state and its screens (§4.2);
3. replaces the helper processes by in-process code: a native cut-scene player checked frame by frame against
   `CINE.EXE`, CHGEN through Phase 4's pipeline, and the EOB2 party import.

## 2. Targets

| Program | Native form | Source of the C | Check |
|---|---|---|---|
| `INTERP.EXE` (AESOP/32 VM, Watcom LE) | the AESOP VM `src/aesop/` + the EOB3 natives `derived/port/eob3/natives/` | new C from the public-domain manual, the runtime source as reference | VM trace against the 32-bit oracle |
| `MCGA.DLL`, VFX/GIL2VFX (graphics) | software 320×200 framebuffer, VFX shapes and fonts | new C | frames at every screen refresh mark |
| AIL/32 + `A32*.DLL`, MODSND32 (sound) | XMIDI player on Nuked-OPL3, a 4-voice 8 kHz PCM mixer | new C | the natives' calls (which sound when); by ear |
| `CINE.EXE` + `XVA.DRV` + `*.GFF` | native GFF cut-scene player `derived/port/eob3/cine/` | new C from the analysis of `CINE.EXE`/`XVA.DRV` | frames against `CINE.EXE` in the 16-bit oracle |
| `CHARGEN\CHGEN.EXE` | Phase 4 pipeline: `derived/dec/eob3/chgen` + `derived/port/eob3/chgen` | Phase 3 C + ports of its assembler | schedule check as N4 (replay `eob3-chgen`) |
| `CHARCOPY.EXE` + `XFER.OBJ` | "import EOB2 party" in the host + the XFER natives | new C | `TRANSFER.SAV` → party equal to the oracle's |
| `AESOP.EXE`, `DOS4GW.EXE`, `SOUND.EXE`, drivers | dropped: `launch()` becomes an in-process call, settings are the host's | — | — |

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| Q1 | **Native build**: the host `eob3` builds with clang on Windows from `src/aesop/`, `derived/port/eob3/` and `src/platform/`; no assembler; it loads the user's `EYE.RES` unmodified | `tools/port/build.py`; suite `port` |
| Q2 | **32-bit oracle**: GOG `INTERP.EXE` runs headless and deterministic under the oracle (LE loader, DOS/4GW and DPMI services, VFX/AIL code as shipped); replays of EOB3 record hashes like EOB1/EOB2's, reproducibly | `tools/oracle` replays `eob3-*`; two runs equal |
| Q3 | **VM parity**: for every EOB3 replay, the native VM fed the oracle's VM inputs (§4.2) reproduces the original's sequence of dispatched messages, the digest of every object's statics after each dispatched event, and the frame at every mark | `tools/aesop/check.py`; suite `port` |
| Q4 | **Start to finish**: the replay set covers a new game (CHGEN and the EOB2 import), play, camp, spells, combat, saving and loading, a level change, and the ending (from a prepared save); Q3 holds for all of them | `tests/replays/eob3-*` |
| Q5 | **Saves**: the saves the native program writes (`SAVEGAME.DIR`, `ITEMS_ss.BIN`, `LVLll_ss.BIN`, the `.TMP` working copies) are byte-identical to the original's for the same replay, and the original's load natively | the check's file comparison |
| Q6 | **Cut-scenes**: the native player shows `INTRO`, `LICH`, `DARK` and `FINALE.GFF` frame-identical (palette and 320×200 indices) to `CINE.EXE`, at the same pacing | `tools/aesop/cine_check.py` against the 16-bit oracle |
| Q7 | **Helpers in process**: CHGEN (checked as N4 of `98`) and the cut-scenes run inside the one process; `launch()` returns to the VM as the original's restart does (`resume_level`) | replays `eob3-newgame`, `eob3-intro` |
| Q8 | ~~**Windows and Linux**~~: moved to Phase 10 (owner, 2026-11-13, R6); Q1, Q3, Q5, Q6 are checked on Windows here | — |
| Q9 | **Playable**: SDL3 window (as Phase 4: icon, About box, OS theme), keyboard and mouse, music (XMIDI on OPL) and sound effects, at the original's speed; the owner plays it | manual test recorded in §6 |

Retail data (the AESOP/16 `EYE.RES` with GIL bitmaps and fonts, `10` §4.3) is supported as far as it can be without an
AESOP/16 oracle: the VM detects the generation (CRFD with or without `aprint`, bitmap headers) and runs the reconstructed
file through the main menu and the first level (smoke test, not an exit criterion).

## 4. Design decisions

### 4.1 The 32-bit oracle (`tools/oracle/`, GPL-2.0-or-later like the harness)

`INTERP.EXE` is an LE executable bound to DOS/4GW. The oracle loads it itself and does not run DOS/4GW: an LE loader
(objects, page map, fixups) places it in a flat 32-bit address space under Unicorn (`UC_MODE_32`, a GDT with flat code
and data selectors, the first megabyte as real-mode memory for the BIOS data area, the mode-13h framebuffer at
0xA0000 and DPMI real-mode buffers). What DOS/4GW provides is high-level emulation in Python, as the 16-bit harness
does for DOS (`93`): INT 21h with DOS/4GW's 32-bit extensions (file I/O through the harness' virtual files), INT 31h
DPMI (memory blocks, selectors, real-mode interrupt simulation for INT 33h and INT 10h, real-mode callbacks for the mouse
handler, protected-mode interrupt vectors for IRQ0 and IRQ1), INT 33h, INT 10h and INT 16h as the 16-bit harness models
them. VFX (`MCGA.DLL`, loaded by the program's own DLL loader from the game directory) and AIL/32 (`A32ADLIB.DLL`,
`A32SBDG.DLL`) run as shipped, against the harness' PIT, PIC, VGA, OPL and Sound Blaster models. Time is the instruction
count, as in the 16-bit harness, so runs are deterministic.

The oracle finds the VM's functions by the runtime's objects: the 15 `.OBJ` files of `runtime.zip` match
`INTERP.EXE` byte for byte (`10` §14), so their public symbols give the addresses of `RT_execute`, every native, the
event queue and the object list. Hooks there record the VM-level trace (§4.2) without changing the program.

### 4.2 The check: the VM's inputs as the schedule

Phase 4 replayed interrupts at fine-grained sync events because the native C's instructions differ from the
original's. Here the boundary is simpler: AESOP bytecode reaches the outside world only through natives. The oracle
records, in order, the result of every native whose result depends on time, input or the machine (`peek_event` and
the event records it returns, `get_x`/`get_y`/`getkey`-style polls, the timer `tick`, `rnd` if its seed is time-based,
file and memory queries), and a digest of every object's statics after each dispatched event plus the screen at each
mark. The native VM, given that record, answers those natives from it and must produce the same sequence of
dispatches and the same digests (Q3). All other natives (graphics, text, sound, objects, strings, saves) run natively
and are checked through their effects: the statics, the frames, the files. A difference names the event, the message,
the object and the first differing static (by EXPT name).

The schedule therefore does not depend on the native program's speed; the interactive mode feeds the same natives from
SDL and the wall clock (60 Hz timer, 30 Hz `SYS_TIMER` coalescing as `INTRFACE.C`).

### 4.3 The VM (`src/aesop/`, GPL-3.0-or-later)

Written from the public-domain AESOP/32 Language Reference (`docs/data/aesop_doc_AESOP.txt`: bytecode, RES, thunks,
instances, natives) and the opcode table (`docs/data/eob3_aesop_opcodes.tsv`), with the runtime source as a reference
for behaviour, never copied (`10` §1.1). Its parts:

* **RES**: the whole file in memory, no moving cache; dictionaries (ROED, CRFD, MSGD, IMPT/EXPT) by the RES layout.
* **Addresses**: SOP values carry raw 32-bit pointers (`LEAA/LESA/LEXA/LECA`, `RCRS`, `SOLE`, strings). The VM keeps
  one 32-bit virtual address space with a base ≥ 0x01000000, so both the original `& 0xFF000000` and the DAESOP-patched
  `> 0xFFFF` pointer tests in `menu` see pointers (`10` §16.2); instances, code, strings and tables live in it; native
  "addresses" are indices into the native table; handles are indices.
* **Objects and thunks**: the 2,048-slot object list, instances as byte arrays laid out by EXPT offsets (saves stay
  byte-compatible), thunks with sorted message vectors (`PASS` takes the next entry), single inheritance.
* **Interpreter**: the 88 opcodes, 4-byte cells, the top cell as accumulator, `THIS` at `fptr-2`, natives called with
  `(argcnt, args…)`; arithmetic exactly as the 386 code does it (32-bit wrap, signed division as `idiv`, shifts).
* **Events**: the 128-entry queue and 768 notification requests with `EVENT.C`'s semantics (re-queueing of system events
  while application events wait), the 30 Hz `SYS_TIMER` coalescing.
* **Saves**: the binary context format (`0x1A`, `CDESC` records), `SAVEGAME.DIR`, the `.TMP` files.

### 4.4 The EOB3 natives and the helpers (`derived/port/eob3/`)

The SSI-specific natives (`EYE.C`: movement, distance, spell lists, the EOB2 effects `magic_field`/`do_dots`/`do_ice`,
save plumbing, `launch`) and `XFER.OBJ`'s five are re-implemented from their observed behaviour and the documentation;
their source's provenance is unclear (`10` §1.1), so the new C lives beside the other binary-derived code in
`derived/port/eob3/natives/`, outside the GPL. So do the cut-scene player (`cine/`, from the analysis of `CINE.EXE`,
`XVA.DRV` and the GFF format) and CHGEN's port (`chgen/`).

### 4.5 Graphics, text and sound

GIL2VFX's API is the natives' graphics model: up to 50 windows and panes over the 320×200 screen, VFX shapes (RLE,
the `"1.10"` table) and fonts (`"2."`), palettes with 11 fade tables, text windows with `print/sprint/aprint` formatting,
the software mouse pointer with region exclusion. Pixels must equal VFX's, so the shape, font, line and fade code is
written to the VFX 1.10 formats and checked by frames. Sound: XMIDI (`FORM XDIR/CAT XMID`) sequences played through
AIL's AdLib model on Nuked-OPL3 with the `STDPATCH.AD` timbres from the user's game; 8-bit 8 kHz PCM effects mixed on
4 voices. The OPL stream is not compared with AIL's (AIL is not reimplemented instruction for instruction); the
check compares which sequence and which effect start when (the natives' calls).

### 4.6 Launch and the helpers in one process

`launch(dir, prg, arg1, arg2)` suspends the game to the `.TMP` files and exits 127 so `AESOP.EXE` can run the helper,
which then runs `aesop.exe eye start` again. Natively, `launch` runs the helper in process (the cut-scene player or
CHGEN's library through Phase 4's program loader), then restarts the VM as `INTERP.EXE` would start (`create_program(
"start")`), so the bootstrap's own `resume_level` path runs as in the original. The check covers the restart: the
oracle runs the chain (its process model is extended with exit code 127 and `0000:04FA`, `AESOP.C`).

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **LE loader and DPMI/DOS4GW HLE**: `INTERP.EXE eye start` to the main menu headless, deterministic; the chain `AESOP.EXE` → `INTERP` → `CINE`/`CHGEN` → `INTERP` | `tools/oracle/le32.py`, `dpmi.py`; `93` addendum |
| WP2 | **Oracle symbols and VM trace**: OMF matching of the runtime objects → addresses; hooks: dispatch, natives' inputs, statics digests, frames | `tools/oracle/aesop_trace.py`, `docs/data/eob3_interp_symbols.tsv` |
| WP3 | **EOB3 replays and scenarios**: autoplay through menus, new game (import and CHGEN), play, camp, combat, save/load, level change; a prepared save near the end and the ending | `tools/oracle/scenarios/eob3-*.py`, `tests/replays/eob3-*`, golden hashes |
| WP4 | **VM core**: RES, address space, objects, thunks, interpreter, events, saves | `src/aesop/`, unit tests |
| WP5 | **Generic natives** (RTCODE, EVENT, RTOBJECT, INTRFACE) | `src/aesop/natives_*.c` |
| WP6 | **Graphics and text** (GRAPHICS, GIL2VFX semantics, VFX shapes/fonts, mouse pointer) | `src/aesop/gfx*.c` |
| WP7 | **Sound**: XMIDI on OPL, PCM mixer | `src/aesop/sound*.c` |
| WP8 | **EOB3 natives and XFER** | `derived/port/eob3/natives/` |
| WP9 | **The check**: native VM against the oracle's trace (Q3, Q5) | `tools/aesop/check.py`, suite `port` |
| WP10 | **Cut-scenes**: analysis of `CINE.EXE`, `XVA.DRV`, GFF; native player; frame check against the 16-bit oracle | `docs/` addendum to `50`, `derived/port/eob3/cine/`, `tools/aesop/cine_check.py` |
| WP11 | **CHGEN native** through Phase 4's pipeline; in-process launch | `derived/port/eob3/chgen/`, `tools/port/build.py` |
| WP12 | **Host**: `eob3` executable (VM + helpers), SDL3 front end (Phase 4's), icon, About box, saves beside the binary, `eob3.ini` | `src/platform/host/`, `tools/port/build.py` |
| WP13 | ~~**Linux** (Q8)~~: moved to Phase 10 (R6) | |
| WP14 | **Documentation**: this file's §6, `00`, `90`, `10`/`50` addenda, READMEs | |

## 6. Status

Started 2026-11-13.

**Exit criteria** (2026-11-13; on Windows, R6):

| # | Status |
|---|---|
| Q1 | met: `tools/port/build.py` builds `eob3.exe` (and `vmrun`, `cinerun`) with clang from `src/aesop/`, `derived/port/eob3/`, `src/platform/`; no assembler; GOG's `EYE.RES` unmodified |
| Q2 | met: the 32-bit oracle runs `INTERP.EXE` headless; every `eob3-*` replay reproduces its golden hashes |
| Q3 | met: `tools/aesop/check.py --suite` PASSes all 9 AESOP replays (quickstart, newgame, summon, camp, spells, combat, tomb, intro, ending) |
| Q4 | met: the set covers a new game (CHGEN, the EOB2 import), play, camp, spells, combat, save and load, a level change and the ending (M6c) |
| Q5 | met: each check compares the files the native VM writes (`SAVEGAME.DIR`, `ITEMS_ss.BIN`, `LVLll_ss.BIN`, the `.TMP` copies) with the oracle's |
| Q6 | met: `tools/aesop/cine_check.py --suite`: INTRO, LICH, DARK, FINALE equal on every record |
| Q7 | met: CHGEN and the cut-scenes run in the process; replays `eob3-newgame`, `eob3-intro`, `eob3-ending` cross launches |
| Q8 | moved to Phase 10 (R6); met there 2026-11-28 as X2 (`9d-phase10.md` §6) |
| Q9 | **closed 2026-11-28**: the owner's manual test (checklist §6.1), begun 2026-11-27: steps 1 to 6 pass; steps 7-12 closed by the owner's decision: the checklist is not walked step by step; the owner plays the games and reports problems as they meet them |

* **WP1** (done; the chain with the helpers: Q7 below): the 32-bit oracle runs `AESOP.EXE eye start` headless and deterministically to the main menu
  (tick 63, 3.5 virtual seconds; 4 s on the host), with the Sound Blaster digital driver and the AdLib music driver
  detected as configured (`93` §7). The chain is modelled; in the game's replays `CINE.EXE` is skipped
  (`helpers=skip`); it runs on its own in the 16-bit oracle (WP10). The EOB3 work copy now has `CHARGEN\` and the
  initial `SAVEGAME\` (GOG ships it in `__support\save`).
* **WP2** (done): `tools/oracle/omf.py` places all 15 runtime objects in `INTERP.EXE` (code and constant segments
  by masked bytes, data and BSS segments through the code's fixups; every reference agrees): 416 symbols in
  `docs/data/eob3_interp_symbols.tsv`. `tools/oracle/aesop_trace.py` (`oracle.py run --vm-trace`) records every
  dispatch (`RT_execute`) and every native call with its arguments and result; the run stays bit-identical with the
  hooks on.
* **WP3** (done; the ending: Q4 below): `eob3-quickstart` (cd76f5e): menu, Continue the Quest, restore of GOG's Quick Start Party,
  a walk in the forest (tick 939); `eob3-chgen` for the CHGEN helper; `eob3-camp` (76b3f48: memorize, pray, a
  refused rest, save into slot 2, restore, break camp; 24623 trace lines) and `eob3-combat` (22daa64: two ghosts
  fought until gone, the spell panel; 39377 lines), both checked by `tools/aesop/check.py` (PASS); `eob3-tomb`
  (916106a: the first level change, Burial Glen to the Warriors' Tomb by the official clue book's map, the grave
  mists fought on the way; 43008 lines, PASS). It found a VM bug: a handler that destroys its own object runs on in
  the original from the freed blocks, so `destroy_instance`'s frees now wait until the outermost message returns.
  Scenarios follow the party's square through the VM's movement events (`eob3lib.walk`: `post_event` 32 arrived,
  46 turned).
* **M6b met** (652a52e): the native VM is checked through the first level, the Burial Glen, out of it into
  the Warriors' Tomb, with all of Q3: `tools/aesop/check.py --suite` (run by `tests/run.py --port`) runs each AESOP
  replay on the oracle with the VM trace (its hashes equal to the golden ones) and compares the native VM's trace:
  the dispatched messages and native calls, the statics of every object that changed after each `dispatch_event`
  that follows a dispatch (`S` records), and the frame (screen and DAC) at every mark, taken at the next sync point
  (`K` records). The original's `create_instance` leaves instance data as the heap had it, so bytes the program
  never writes keep old contents (camp: 62 in a re-created panel object); the oracle marks the non-zero bytes still
  unchanged since creation and the check accepts zero there natively. quickstart, camp, combat and tomb PASS.
* **WP4/WP5/WP9** (151a096): the VM core and generic natives in `src/aesop/`; `tools/aesop/check.py ORACLE_OUT` runs
  `vmrun` with the oracle's inputs at the same sync points on a scratch copy of `SAVEGAME\`. On `eob3-quickstart`
  the native VM's trace equals the oracle's on all 8554 lines (every dispatch, every native call with its
  arguments and result) and it writes the same files.
* **WP6** (f449f42, b28b4eb): VFX primitives (`vfx.c`, `tools/aesop/vfxtest.py` against the original library under
  Unicorn), the GRAPHICS/GIL2VFX/text natives (`graphics.c`) and the mouse pointer (`mouse.c`).
* **WP7** (b3c958d natives; ed0c06d, 3a09d0c players): `sound.c` keeps the SOUND natives' state (drivers, enable,
  sample banks, the playing sequence) and hands samples and XMIDI sequences to the host's hooks (`sound.h`). The
  host mixes the sound effects (4 channels at 8000 Hz, averaged as the original) and plays XMIDI on OPL2 through
  AIL's AdLib model with the game's `STDPATCH.AD` timbres (§4.5).
* **WP8** (b3c958d, f28cc39): all 133 natives are implemented. `persist.c` (files under a root, binary
  `save_range`/`restore_range`), `derived/port/eob3/natives/`: `eye.c` (movement, spells, save directory, saves and
  level changes, launch), `effects.c` (`magic_field`, `do_dots`, `do_ice`), `xfer.c` (party transfer from an EOB2
  save). `tools/aesop/effectstest.py` checks the effects and the transfer against INTERP.EXE's code under Unicorn:
  every frame, the windows, the rand state, the transfer file's image and the accessors' results agree.
* **WP11** (969ed99 and the next commit): CHGEN.EXE in C under `derived/port/eob3/chgen/` (the modules EOB2's
  START.EXE shares, retagged; seg01's windowed graphics library translated; the FAR_DATA residues), built by
  `tools/port/build.py eob3/chgen` into `eob3_chgen.dll` (the matching build stays identical: 152512 bytes). The schedule
  check `tools/port/check.py tests/replays/eob3-chgen.txt` is equal: 1111 state digests, 2 marks, E 8980579, and the
  files `CREATE.SAV` and `EOSPREFS.DAT`. `eob3.exe` embeds the PC (`main.c` with `PC_EMBED`): when the game launches
  `CHARGEN\CHGEN.EXE` it runs in the game's window, writes `CREATE.SAV` to the save directory's `CHARGEN\`, and the VM
  starts again. Smoke test: `tools/aesop/hostrun.py tests/smoke/eob3-gather.txt OUT --chgen
  build/port/runs/eob3-chgen/events.txt` (after `tools/port/run.py tests/replays/eob3-chgen.txt`): Gather a New
  Party, CHGEN's four characters, the game in the forest with them. The PC's free and interactive modes now skip time on
  every 8th read of a polled port instead of every read after the 8th, so a loop that counts reads (the retrace
  calibration's 10000 of 3DAh, EOB2's START.EXE too) no longer takes 5 s.
* **WP10** (c653aad oracle; c039fd7 the player): `CINE.EXE` runs in the 16-bit oracle (unchained mode 13h,
  the Sound Blaster) and records the screen and DAC at every music trigger (`tools/oracle/cine.py`). The native
  player `derived/port/eob3/cine/` (the ACF interpreter and the parts of `XVA.DRV` it uses, `50` §7) is checked by
  `tools/aesop/cine_check.py --suite` (also in `tests/run.py --port`): replays `eob3-cine-intro`, `-lich`, `-dark`,
  `-finale` on the oracle, `src/aesop/cinerun.c` natively on the oracle's clock (an infinitely fast CPU, the music at
  AIL's 120 Hz PIT rate, flips at the 70 Hz retrace, the first op at 821/1400 s); every record equal: INTRO 725
  triggers, LICH 152, DARK 146, FINALE 767, and the end (Q6). `eob3.exe` plays the scene the game launches in its
  window, paced by the song's triggers as the music is heard; a key ends the intro as in the original (the other
  scenes switch CINE's keyboard handler off); fades and dissolves take the time they took on a fast 486. Headless
  (`EOB3_CINE_CLOCK=wall`, SDL's dummy drivers) the intro runs 115.5 s and the game goes on to its menu.
* **Q7** (helpers in process): the oracle's chain runs a launched `CINE.EXE` as the scene's replay on the 16-bit
  oracle with `config helpers=cine` (`tools/oracle/oracle32.py`), as CHGEN with `chgen=`. Replay `eob3-intro`:
  power-on, the bootstrap launches `cine.exe 1 1` at tick 17 (the intro, `eob3-cine-intro`'s records), the game
  starts again and shows its main menu (the frame of `eob3-quickstart`'s menu); the native VM's check across the
  launch PASSes (98 lines). In `eob3.exe` both helpers run in the process (CHGEN since WP11, the cut-scenes since
  WP10) and the VM starts again as after the original's exec of `aesop.exe`; `eob3-newgame` covers CHGEN's chain.
* **Q4, the ending** (M6c): replay `eob3-ending` (scenario `tools/oracle/scenarios/eob3-ending.py`) starts from a
  prepared save. The replay names GOG's slot 1 (the Quick Start Party) and level 14's initial state by SHA-1 and patches
  them (`seed SAVEGAME/... sha1=... patch=OFFSET:HEX,...`, `92`): the party on the Temple of Lathander's last level in
  front of the mask door, the door unlocked, and the solid wall the shadow of death holds disabled. The front row is
  made strong enough (999 hit points, level 25, 18/00 strength, 18 dexterity, +3 weapons: the big evil bad guy has
  AC -7, casts hold and death spells, and PC's `roll to hit` misses it with less than +2). The big evil bad guy and the
  level's hounds and knights get 1 hit point (NPC's `restore` rolls them only for -1). The boss stands next to the
  teleporter's arrival square, and the chamber's guards are moved out. The party opens the door and steps into teleporter
  1013: `templvl4` launches `cine.exe 3 1` (DARK, through the chain as `eob3-cine-dark`) and the game starts again in
  the chamber; two rounds of the front row's weapons kill the boss, whose `die` launches `cine.exe 4 1` (FINALE, as
  `eob3-cine-finale`), and the game ends on the heroes' hall. The native VM's check PASSes on all 111795 lines. It
  needed one fix: until `init_graphics`, the restarted program's frame is the oracle's blank text screen, which
  `vmrun` now reports. LICH (`cine.exe 2`, launched by `kernel`) is checked on its own (`eob3-cine-lich`), not inside
  a game replay.
* **WP12** (20fdc68): `eob3.exe`, the VM and the EOB3 natives in Phase 4's SDL3 front end (icon, About box, saves in
  `save/eob3` beside the executable, seeded from the game's `SAVEGAME\`).

### 6.1 Q9: the owner's manual test (checklist)

`build/port/bin/eob3.exe` (since Phase 7 `eob.exe --play eob3`, or the launcher; `eob3.ini` beside it names the game's directory; saves go to `build/port/bin/save/eob3/`,
seeded from the game's `SAVEGAME\` at the first start). Each step: works, or what went wrong.

1. **Start**: the window opens with the EOB3 icon, the OS theme and the About box (the window's system menu); the
   intro starts with its music.
2. **Intro**: watch it a while (pacing, music, fades); a key or a click ends it and the main menu appears.
3. **New party**: Gather a New Party: the character generator in the same window; make four characters, PLAY; the
   game starts in the forest with them.
4. **Quick start**: Continue the Quest, "Quick Start Party": the forest with Sir Mikeal, Stonebeard, Salina and Lady
   Reeya.
5. **Moving**: the arrow buttons by mouse and the keyboard (cursor keys / keypad); turns, side steps, the compass.
6. **Combat**: walk into the forest until something attacks; right-click the front row's weapons; the hit numbers on
   the portraits; monsters die.
7. **Spells**: Camp, Memorize (Salina: Magic Missile), Rest; cast it from her spellbook at a monster.
8. **Sound**: music in the menus and the game; the effects (steps into walls, weapons, spells, doors).
9. **Save and load**: Camp, Save Game into a free slot with a name; close the window; start again; Continue the
   Quest, that slot: the same place, party and items.
10. **EOB2 import**: Ctrl+I (or the system menu's "Import EOB II Party..."), pick an EOB2 save (`EOBDATA*.SAV` from
    `save/eob2/` after saving in `eob2.exe`, or from the GOG EOB2); then Summon the Heroes of Darkmoon: the EOB2
    party, then the forest.
11. **A level change**: from the Burial Glen's start, north then east to the Warriors' Tomb; Yes to "enter the
    mausoleum?"; the first level of the tomb.
12. **Speed and feel**: movement, monsters and animations at the original's pace; no stutter; the window's scaling and
    aspect; closing the window quits cleanly.

Results (the owner, on `eob.exe` of 2026-11-27, the Windows-subsystem build with the redesigned launcher):

| Step | Result |
|---|---|
| 1 Start | ok (2026-11-27) |
| 2 Intro | ok (2026-11-27) |
| 3 New party | ok (2026-11-27), after two fixes found by it: MODIFY's crash in CHGEN (docs/98-phase4.md, `DT_READ0`) and the launcher's "ended with an error" after a session that had started CHGEN (the launch's exit code 127 was left over at a normal quit) |
| 4 | ok (2026-11-27) |
| 5 | ok (2026-11-27) |
| 6 | ok (2026-11-27) |
| 7-12 | not walked: closed by the owner on 2026-11-28: the checklist is not walked step by step; the owner plays the games and reports problems as they meet them |

## 7. Order

WP1–WP2 first (the oracle decides how the check works), WP3 alongside; then WP4–WP6 with WP9 (the VM to the main
menu, checked), WP8, WP7; then WP10 and WP11, WP12, WP14 alongside. Milestones are committed on `main` (not
pushed): M6a (the 32-bit oracle runs EOB3), M6b (the native VM checked through the first level), M6c (start to
finish with the helpers), the exit.

## 8. Owner decisions (taken as recommended on 2026-11-13)

1. **R1 Where the code lives**: the generic AESOP VM in `src/aesop/` (GPL, written from the public-domain manual); the
   EOB3-specific natives, XFER, the cut-scene player and CHGEN's port in `derived/port/eob3/` (outside the GPL, like
   all binary-derived code).
2. **R2 The oracle**: GOG `INTERP.EXE` under a new 32-bit harness (not DOSBox, not the 2007 `ARUN.EXE`, not a relink).
3. **R3 Sound check**: by the natives' calls, not by the OPL stream (AIL is not cloned).
4. **R4 Copy protection**: the bytecode runs unmodified; with GOG's data the prompt accepts any answer (its one-byte
   crack, `10` §4.3); retail data asks as the original did.
5. **R5 Working mode**: continuous, as in Phases 1–4; commits at milestones on `main`, never pushed.
6. **R6 Linux and macOS are Phase 10** (the owner, 2026-11-13): the Linux and macOS ports are a phase of their own
   (`90` Phase 10: macOS first, Linux last), not Phase 5's. WP13 and Q8 leave Phase 5; its gates are checked on Windows.
   The EOB3 additions to `tools/vm/port_vm.py` wait, uncommitted, for Phase 10.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| DOS/4GW and the VFX/AIL code use services the HLE does not model | the oracle stops | add them as they are met (the 16-bit harness grew the same way); log every unmodelled call |
| The VM's natives are called with pointers into the moving cache | values differ by address | the trace compares statics by content and pointer-valued statics by what they point at (the address space differs) |
| Timing-dependent bytecode (`tick` reads, polling loops) | dispatch counts differ | the polled natives are in the schedule (§4.2) |
| `rnd` seeded from the clock | different dice | record the seed (or every `rnd` result) in the schedule |
| VFX drawing details (clipping, scaling, fades) | frame differences | frames at marks show them; the VFX 1.10 formats are documented (`convert.h`) |
| The full game is long | the ending replay takes hours | a prepared save near the end, as EOB2's |
| CINE/XVA formats are undocumented | the player is late | `CINE.EXE` runs in the 16-bit oracle: its frames are the reference at every step |
