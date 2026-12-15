# Phase 8 — Enhancements: detailed plan

Phase 8 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget from `90`: **1–3 person-months**, open-ended.
Input: the one executable and launcher of Phase 7 ([`9b-phase7.md`](9b-phase7.md)), the native EOB1/EOB2 of Phase 4
([`98-phase4.md`](98-phase4.md)) with their sync events and replays, the native EOB3 of Phase 5
([`99-phase5.md`](99-phase5.md)), the enhancement surface of [`80-unified-engine.md`](80-unified-engine.md) §5, and
the owner's requirements: the game starts in VGA with AdLib and the mouse (2026-11-12); the graphics mode (VGA, EGA
or CGA, the original's own render paths) is a game option that takes effect when the game is restarted, with no live
switch (2026-11-19). Planned and started 2026-11-19 on the owner's go-ahead ("start and complete phase 7 and 8, do
not stop between tasks until you need me to answer a question"); the choices of §8 are taken as recommended and can
be revised by the owner.

## 1. What this phase delivers

Every enhancement is **off by default**: with the defaults the games are the originals, and every replay of every
suite passes unchanged (the check that nothing leaks). What the player can switch on:

1. **Game rules** (EOB1): the Unofficial Patch 1.9.2's fixes as four switches, read from the player's own copy of the
   patch (nothing of it is shipped): restored rooms and passages, fixed items, the recruitable NPCs' records
   (Beohram a paladin), the spells' names;
2. **graphics modes**: EOB1 in EGA, CGA or Tandy and EOB2 in EGA ("256K EGA"), the original's own drivers ported as
   the VGA one was, the PC drawing the modes' own memory; chosen in the settings, applied at the next start;
3. **presentation**: the picture's scaling (integer, 4:3 aspect, fill) and filter (sharp, smooth, scanlines);
4. **key remapping**: the player's keys for the games' keys, per game, in `eob.ini` and the launcher;
5. **quick-save**: one key saves at once through the game's own save code, into the game's save (EOB1), a quick
   slot (EOB2) or EOB3's own save slot;
6. **MIDI music** for EOB3: its MT-32 sequences sent to a MIDI device of the system (an MT-32, Munt, or a General MIDI
   synthesiser with the MT-32's programs mapped);
7. **accessibility**: the game's speed, a larger launcher, the automap's high-contrast colours, no flashing.

The AESOP bug switches of `90` are not needed (§4.8).

## 2. Targets

The supported versions of Phase 7 (`9b` §2). The game rules need the Unofficial Patch 1.9.2's folder as well (the
launcher recognises it, `9b` U2). The graphics modes exist for EOB1 (EGA, CGA, Tandy) and EOB2 (EGA); EOB3 has VGA
only (the AESOP runtime has one video driver, `MCGA.DLL`). MIDI music is for EOB3 (EOB1 and EOB2 have AdLib, the PC
speaker and Tandy sound only).

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| E1 | **Game rules**: `[eob1] rules=` (any of `levels`, `items`, `npcs`, `spellnames`) with `patch=` the patch's folder; each rule takes its part of the patch's files (checked by SHA-1) and nothing else; off: the original | headless runs with each rule: the level's walls, the items, the NPCs' records and the spell names as the patch has them (inspector, files); the suites with no rule unchanged |
| E2 | **Graphics modes**: `graphics=ega|cga|tandy` (EOB1), `ega` (EOB2): the game runs its own driver of that mode, ported to C; the PC shows the mode's memory (EGA planes, CGA and Tandy interleaved banks, their palettes); the launcher offers them; applied at the next start | the oracle's replays `eob1-ega`, `eob1-cga`, `eob1-tga`, `eob2-ega` in the port suite (equal state digests and files); frames against DOSBox-X's (headless) |
| E3 | **Presentation**: `scale_mode=integer|aspect|fill`, `filter=sharp|smooth|scanlines` | headless frame dumps of each |
| E4 | **Key remapping**: rows `key.<host key>=<game key>` in the game's section; the launcher lists and changes them | unit test of the parse; a scripted run with a remapped key |
| E5 | **Quick-save**: F12 (remappable) saves through the game's own save function when the game can save (in the dungeon, nothing open); EOB1 `EOBDATA.SAV`, EOB2 slot 5 named `QUICK SAVE`, EOB3 slot 11; the save loads through the game's own Load menu | headless runs: quick-save, then the game's load of that save; the saves equal to the game's own (save codec round trip) |
| E6 | **MIDI music** (EOB3): `music=opl|mt32|gm`, `midi_device=`; the MT-32 sequence the game asks for, played to the device (General MIDI: program map) | the MIDI stream of a scripted run written to a file and compared |
| E7 | **Accessibility**: `speed=` (50–200 %), launcher scale, the automap's `high_contrast`, `no_flash` | headless runs |
| E8 | **No regression**: with the defaults all suites pass (`tests/run.py --dec`, `--port --inspect --automap`, AESOP, cut-scenes), the launcher's script | the suites |
| E9 | **Playable**: the owner tries the switches (§6.1) | owner |

## 4. Design decisions

### 4.1 Where an enhancement lives

In the platform, the host and the front end (`src/`), never in `derived/`: `derived/dec/` must stay the originals
byte for byte. Where the game's own code must be reached (quick-save, the rules' variables), it is reached the way
Phase 6's inspector reaches it: through the program library's tables that `tools/port/build.py` generates from
`derived/port/<game>/sched.tsv` (new kinds `rule` and `call`).

### 4.2 Game rules (E1)

Measured 2026-11-19 (`01` §3): the patch changes `EOBDATA3.PAK` (`LEVEL1.MAZ`-`LEVEL3.MAZ`), `EOBDATA4.PAK`
(`LEVEL4.MAZ`), `EOBDATA6.PAK` (`ITEM.DAT`, `LEVEL9.MAZ`) and 69 bytes of `EOB.EXE`'s DGROUP: the spell names
(DGROUP 2A54h-2C00h: "M's Acid Arrow" → "Acid Arrow", "Cure Light Wnds" → "Cure Light", "Protect-Evil" → "Protect
Evil") and the recruitable NPCs' records (72A9h-7A57h: classes, statistics, hit points; Beohram's class 5 → 8,
paladin). No code. The rules:

| Rule | What it takes from the patch |
|---|---|
| `levels` | `LEVEL1.MAZ`-`LEVEL4.MAZ`, `LEVEL9.MAZ` ("restored blocked rooms and passages") |
| `items` | `ITEM.DAT` ("fixed all faulty items and identifications", the poisons marked) |
| `npcs` | the NPC records' bytes (Beohram a paladin, the NPCs' statistics) |
| `spellnames` | the spell-name bytes ("protect evil", "acid arrow", "cure/cause wounds") |

Nothing of the patch is stored in the repository: at the start of `EOB.EXE` the host reads the player's patch files
(their SHA-1 known from `data/file_hashes.tsv`, variant `unofficial-patch-1.9.2`), takes the members of a rule from
the patch's PAK into a PAK the DOS layer serves in place of the game's (the other members the game's own), and writes
the DGROUP bytes that differ between the game's `EOB.EXE` and the patch's, inside the rule's ranges, into the
variables that hold them (sched.tsv kind `rule`: the spell-name strings and the NPC table by name). The rules are
read when a program starts; the launcher shows them under Settings (EOB1). A save made with `levels` or `items` keeps
what it has (the maze state is in `LEVELS.TMP`): the rules are meant to be chosen before a new game, as the roadmap
says, and the launcher says so.

### 4.3 Graphics modes (E2)

The original drivers (`derived/asm/eob1/{ega,cga,tga}/driver.asm`, `eob2/xga/driver.asm`) go to C as
`eob1/mcga/driver.c` did (`derived/port/<game>/<driver>/driver.c`, assembler by origin, Phase 4 §4.4), and
`tools/port/build.py` links the chosen one (`DRIVERS` per mode; the programs load a driver by the name START or
`EOSPREFS.DAT` gives). The PC (`src/platform/pc/`) gains the modes' display: EGA mode 0Dh (four planes, the
sequencer's map mask, the graphics controller's write modes, latches, bit mask, the attribute palette), CGA mode 4
(two interleaved banks, two bits per pixel, palette and background), Tandy mode 9 (four banks, four bits per pixel,
the Tandy palette); the window shows the mode's picture through the same scaling. The host passes the mode to START
(EOB1: its video question's answer) and `EOSPREFS.DAT` (EOB2: driver code 5 for EGA). Checks: the oracle's replays of
these modes (Phase 1-2, `tests/replays/eob1-ega.txt` ...) join the port suite (`NOT_PORTED` shrinks); the oracle does
not emulate the planes, so the pictures are checked against DOSBox-X's frames (headless, `tools/oracle/dosbox_ref.py`).

As built (2026-11-19):

* **The drivers**: `derived/port/eob1/{ega,cga,tga}/driver.c`, `derived/port/eob2/xga/driver.c`, each with its
  header in `include/`. Video memory (A000h-BFFFh) goes through `DT_VPUT` and `DT_VGET` (`dtpc.h`, the drivers'
  `vput`, `vget`, `vxchg`): plain bytes in the arena, as the oracle keeps them, and the PC's model of the card beside
  them (`src/platform/pc/video.c`: the EGA's four planes, latches, write modes 0-2, map mask, bit mask, rotate and
  function, read modes 0 and 1; the attribute controller's palette, port 3C0h). A load returns the plain byte in a
  check against the oracle (the oracle's reads are the RAM's) and the card's (the read map, the colour compare) when
  played or with `--ega-planes`. EOB1's Tandy memory (INTRO seg05, EOB seg23: the original moves DOS's memory blocks
  to put the 32K screen below 640K) asks the host for the top of the far heap instead (`dt_mem_top`).
* **The picture**: `video_hash` (`video.c`) is the oracle's frame hash in every mode ('G' 13h with the DAC, 'E'/'H'
  EGA, 'C' CGA, 'J' Tandy, 'T' text), used by the marks of both checks; the window draws mode 0Dh, 0Eh, 4 and 9 from
  the planes and banks with their palettes.
* **Two causes of difference found by the replays**, both fixed in the platform, not in the games: the far heap's
  block headers are Borland's (size, previous block; `src/platform/rtl/heap.c`), since EOB1 copies past the end of a
  block (storeVcn: 0FA00h bytes of a 0CB20h block) and in EGA and CGA mode those bytes are on the screen; and EOB1 and
  EOB2's `specialWallAction` ends without a return, its caller (processButtonList) taking AX, the wall handler's
  result: `DT_RETURN_LEFT(res)` (`dt.h`: nothing for Borland, the value for the host). Also from the replays: EOB2's
  `generateVcnMask` walks its source with a 16-bit offset that wraps (`DT_WRAP64K`, `dt.h`).
* **The check's end**: the state digests of the IRQ0s after the oracle's last sync event are left out
  (`tools/port/check.py`, reported as such): the oracle takes them where its run stops, the native program at its
  next sync event, which no schedule has (eob1-ega: 217 IRQs during a level's loading).
* **Results**: `eob1-ega`, `eob1-cga`, `eob1-tga`, `eob2-ega` equal (states, marks, files) in the port suite, with
  one known difference, pinned by both hashes in `check.py` (`KNOWN_MARKS`): eob2-ega's frame at mark `loaded`, 98
  bytes at A000:FC95-FCFF, EGA tiles past the level's tile count that `loadVcnData` converts from stale heap bytes
  behind its data; those bytes depend on Turbo C++'s free list and DOS's memory block headers (which the host's heap
  does not keep; writing DOS's header where the heap's top moves made EOB1's replays drift by a sync event, so it is not written). The level never draws those tiles; every state digest, the visible page and the files are
  equal. Against
  DOSBox-X (`dosbox_ref.py --machine tandy`, `--seed` for EOB2's EGA preferences): every picture the game holds
  matches (EOB1 EGA, CGA, Tandy; EOB2 EGA, whose 640-wide mode 0Eh DOSBox-X halves by its left pixels:
  `EOB_EGA_LEFT` in the host gives that form for the comparison).

### 4.4 Presentation (E3)

In the host's SDL renderer only: `scale_mode` (integer: the largest whole factor; aspect: 320×200 shown 4:3 as on a
CRT, 320×240 square pixels; fill: the window), `filter` (sharp: nearest; smooth: linear; scanlines: every other line
darkened, drawn as a texture over the picture). The automap panel is beside the picture as before.

### 4.5 Key remapping (E4)

Rows `key.<host key>=<game key>` in the game's section of `eob.ini` (SDL key names on both sides, `key.W=Up`; the
game key `quicksave` is the quick-save), applied in the host before the PC's keyboard (EOB1/EOB2) or the VM's event
queue (EOB3) (`src/platform/host/keymap.c`); the automap's own keys (Tab, the panel's) are kept apart. The launcher's
Settings page lists and changes them.

**Key schemes** (GitHub issue #3, "Modern controls?", 2026-12-11). The rows belong to a named scheme, which each game
chooses with `keys=<name>` in its section:

* two templates are built in (`settings.c` `scheme_templates`): **Original**, no rows (the games' own keys), and
  **WASD**: `W`, `S`, `A`, `D`, `Q`, `E` as the keypad's 8, 2, 4, 6, 7, 9 (forward, back, the side steps, the
  turns). The keypad's keys are the ones all three games move by: EOB1's and EOB2's arrow buttons take the keypad
  and the grey keys alike (`buttonDefs` 50-55; the host gives both the same make code, `scancode_of`); EOB3's
  dungeon waits for the keypad's 7, 8, 9, 4, 6, 1, 2, 3, 5 and the grey arrows, but not for the grey Home or Page Up
  (its notification requests, measured on `eob3-camp`, 2026-12-11);
* the player's own schemes are sections `[keys.N]` with `name=` and the `key.<host>=<game>` rows; the three games
  share them. A template is never changed: the launcher's change to one makes a copy (`My WASD`, `My keys` for
  Original), which the game then uses; New scheme copies the scheme shown, Rename and Delete act on the player's
  (a deleted scheme's games go back to Original). An older `eob.ini`'s rows in a game's section become a scheme
  `EOB1 keys` (`EOB2 keys`, ...) at the load, which that game keeps using;
* **typing**: a row of a key that types text (letters, digits, punctuation, Space) applies only while the game is at
  its dungeon's input, so that the characters' names and the saves' titles can still be typed with W: EOB1 and EOB2,
  the dungeon's input hook (`hooks.tsv` id 1, `processInput`) less than a second ago; EOB3, the VM waits for the
  keypad's 8 and for no key whatever (a text, the camp and the menus wait for any key: `ev_requests`). A key's
  release (and its repeats) gives the game what its press gave (`keymap_event`), so no key is left down in the game.
  WASD's letters are those of the games' keyboard-only mode (`mouse=0` in EOB1 and EOB2: E, S, D, C move the
  highlight), which keeps Original.

### 4.6 Quick-save (E5)

The host does not save the process: it asks the game to save, with the game's own function, at a point where the
game itself could. The quick-save key is F12 by default (a key row `key.F12 = quicksave`, remappable as any other).

* **The safe point**: `derived/port/<game>/hooks.tsv` names a function (EOB1 and EOB2: `processInput`, the dungeon's
  input, called once a turn of the main loop and only there: no menu, camp or dialogue is open), and
  `tools/port/build.py` has `lower16` put `rtl_hook(id)` at the start of its body. `rtl_hook` calls the host through
  `PcApi.hook` (version 4); the host acts only while a quick-save is wanted. A row's fourth column `skip` makes it
  `if (rtl_skip(id)) return;` (version 6): the host's value leaves the function out (`checkPassword`, docs/9d-phase10.md).
* **The game's functions**: `sched.tsv` rows of kind `call` (`saveGame`, `printWarning`) are exported by the program
  library as the table `dt_calls` (`pcapi.h` `PcCall`), generated as the state table is.
* **EOB1**: `saveGame()` writes `EOBDATA.SAV`, the game's one save, as the camp's Save does; `printWarning` says
  "Game saved (quick-save)." in the text box.
* **EOB2**: the slot names (`saveSlotNames`, a `rule` row) get slot 5 named `QUICK SAVE`, then `saveGame(5)` writes
  `EOBDATA5.SAV`; the game's Load menu lists it.
* **EOB3**: the host calls the VM's `save_game` native (`derived/port/eob3/natives/eye.c` `eob3_quicksave`) for slot
  11, titled `QUICK SAVE`, on the level the inspector reports, and writes the save directory; refused outside the
  dungeon. The window's title says it for three seconds.
* `--quicksave N` (EOB1/EOB2: at the N-th turn; EOB3: at timer tick N) is the checks' way to ask for one.

Loading is the game's own Load menu (owner decision D4).

### 4.7 MIDI music (E6)

EOB3's `play_sequence` names a sequence for each driver (`src/aesop/sound.c`: MT-32, AdLib, PC speaker). With
`music=mt32` or `music=gm` (the launcher's Music row) the host takes the MT-32 sequence and the XMIDI player
(`src/aesop/music.c`) sends its channel messages to `music_midi` instead of the OPL: Windows' `midiOutOpen` on the
device named by `midi_device` (or the default one), at the music's own pace (the clock, 120 ticks a second at the
game's speed). XMIDI's own controllers (loops, callback triggers, banks: 110-120) stay in the player. `mt32` also
sends the sequences' system exclusive messages (the MT-32's timbre set-up); `gm` maps the MT-32's 128 preset programs
to General MIDI's (a table, `mt32_gm`, by the presets' names). Without a device the music stays on the OPL with a
message. EOB1/EOB2: no MIDI (their music is AdLib only). Linux and macOS: Phase 10.

### 4.8 AESOP bug switches

`90` names the `launch()` argument check (`50` §3: it tests `argn1` before copying `argn2`, harmless because the
scripts always pass both) and the AESOP audio/mouse defects reported on VOGONS. The native VM has no `launch()` of a
process (an in-process call since Phase 5), and the defects belong to the 2007 `ARUN.EXE` rebuild and the DOS sound
drivers (`50` §5, `95`), which the native VM does not use; the one VM bug found (a handler destroying its own object,
`99` §6) is fixed as the original behaves. No switch is needed; noted here and in `90`.

### 4.9 Accessibility (E7)

`speed` scales the PC's timer (EOB1/EOB2: the PIT's rate the programs see; EOB3: the VM's clock) for slower or faster
play, 50-200 %, off the replays' path; `launcher_scale`; the automap's `high_contrast` palette (`src/automap/`);
`no_flash` holds the palette flashes of hits and spells to a dimmer change (the host's palette filter).

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Settings** for all of it in `eob.ini` and the launcher | `src/frontend/settings.c`, `launcher.c` |
| WP2 | **Presentation**: scale modes and filters | `src/platform/host/main.c`, `eob3_main.c` |
| WP3 | **Key remapping** | `src/frontend/keys.c`, hosts |
| WP4 | **Game rules** (EOB1) | `src/frontend/rules.c`, `src/platform/pc/dos.c` (served files), sched.tsv kind `rule` |
| WP5 | **Quick-save** | sched.tsv kind `call`, `tools/port/build.py`, hosts, `src/aesop/` |
| WP6 | **MIDI music** (EOB3) | `src/aesop/`, `eob3_main.c` |
| WP7 | **Graphics modes**: the EGA, CGA, Tandy and EOB2 EGA drivers in C; the PC's modes | `derived/port/eob1/{ega,cga,tga}/`, `derived/port/eob2/xga/`, `src/platform/pc/` |
| WP8 | **Accessibility** | hosts, `src/automap/` |
| WP9 | **Final run** (E8) and documentation | |
| WP10 | **The owner's test** (E9): checklist §6.1 | |

## 6. Status

Started 2026-11-19.

| Exit criterion | Status |
|---|---|
| E1 | met: `src/platform/host/rules.c`; `tools/port/rules_check.py`: eob1-newparty with each rule, none and all four, each taking its members (levels LEVEL1-4.MAZ and LEVEL9.MAZ, items ITEM.DAT, npcs npcPresets, spellnames the two spell lists) and nothing else; the suites with no rule unchanged |
| E2 | met: the drivers in C (`derived/port/eob1/{ega,cga,tga}/`, `eob2/xga/`); `eob1-ega`, `eob1-cga`, `eob1-tga`, `eob2-ega` in the port suite, equal (eob2-ega with the one known off-screen difference of §4.3, pinned); frames against DOSBox-X (§4.3) |
| E3 | met: `src/platform/host/present.c`; `tests/host/test_phase8.c` (via `tests/unit/test_frontend.py`): fit, integer, aspect, fill, sharp, smooth, scanlines on SDL's software renderer |
| E4 | met: `src/platform/host/keymap.c`, rows `key.<host>=<game>`; `test_phase8.c`: the parse, F12 freed when another key quick-saves, removal; the launcher's Keys rows. Key schemes (issue #3, 2026-12-11): `test_phase8.c` `key_schemes` (the templates, `[keys.N]`, an old file's rows made a scheme, the typing keys outside the dungeon, a release as its press, copy, rename, delete, saved and read back); `launcher_ui.py` screens `keys_*` (WASD chosen, a key added in its copy, the copy renamed; eob.ini checked) |
| E5 | met for EOB1 and EOB2: `tools/port/quicksave_check.py` (quick-save, the game's own load of it, saved again: equal; EOB1 EOBDATA.SAV, EOB2 EOBDATA5.SAV); EOB3: slot 11's files written in a scripted run (`--quicksave`), its load through the game's menu in the owner's test |
| E6 | met: `src/aesop/music.c` `music_midi`, `music_gm`; `tools/aesop/midi_check.py`: the four cut-scenes' songs as mt32 and gm (notes, programs, controllers; GM: programs through mt32_gm, the rest equal; the same on a second run) |
| E7 | met: `speed=`, `no_flash`, `high_contrast`, launcher scale; `test_phase8.c`: the ini's parse and clamping, no_flash's limited rise |
| E8 | met 2026-11-19: dec gate all identical; port suite 20/20 equal (with the mode replays), AESOP 9/9, cut-scenes 4/4, inspector and automap; unit tests 71 OK; launcher UI 17 screens (goldens updated for the Settings page's new rows) |
| E9 | **closed 2026-11-28**: closed by the owner on 2026-11-28: the checklist is not walked step by step; the owner plays the games and reports problems as they meet them (§6.1 stays as a guide) |

### 6.1 E9: the owner's test (checklist)

`build/port/bin/eob.exe`, the launcher's Settings page of each game (applied at the game's next start). Each step:
works, or what went wrong.

1. **Graphics**: EOB1 Graphics EGA, then CGA, then Tandy; EOB2 Graphics EGA: the game starts in that mode (the
   intro's and the dungeon's colours as the mode has them: CGA four colours, EGA sixteen) and plays (walk, fight, the
   inventory, a save and its load); back to VGA.
2. **Presentation**: Scale mode integer, aspect (the picture taller, 4:3), fill; Filter smooth, scanlines; resize the
   window and go full screen in each.
3. **Keys**: on the Keys page add a key (W as Up, say) and play: the key does the game's; set the quick-save key to
   another key.
4. **Quick-save**: F12 in the dungeon: "Game saved (quick-save)." (EOB1), the slot QUICK SAVE in EOB2's and EOB3's
   Load menus; load it from the game's own menu: the party where it was. F12 in the camp or a menu: the save waits
   for the dungeon (EOB1, EOB2) or is refused (EOB3).
5. **Game rules** (EOB1, the Unofficial Patch 1.9.2's folder under Patch): each rule on, a new game: levels (the
   restored passages), items, npcs (Beohram a paladin), spellnames ("Acid Arrow" in the spell book).
6. **MIDI** (EOB3): Music mt32 with an MT-32 or Munt, gm with Windows' synthesiser: the music plays on the device;
   with no device, a message and the AdLib music.
7. **Accessibility**: Speed 50 % and 200 %; the launcher's size; the automap's high contrast; No flash (a hit or a
   Magic Missile: the screen does not flash white).

## 7. Order

WP1-WP3 (the host's own, quick), WP4, WP5, WP6, WP7 (the largest, on the Phase 4 pipeline), WP8, WP9-WP10.
Milestones committed on `main` (not pushed): M10a (settings, presentation, keys), M10b (rules, quick-save, MIDI),
M10c (graphics modes), the exit.

## 8. Owner decisions (taken as recommended on 2026-11-19; revisable)

1. **D1 Rules from the player's patch copy**: the Unofficial Patch's changes are read from the player's own copy and
   never stored in the repository (as the games' files are not). The alternative (shipping the differences as our
   own table) would put a fan work of unknown licence into a GPL repository.
2. **D2 Four rules**, by what the patch changes (levels, items, NPCs, spell names), not by its README's ten lines,
   which do not map one to one onto its bytes.
3. **D3 Graphics modes** as ported originals (the drivers' own drawing), not a palette reduction of the VGA picture:
   "the original's own render paths" (owner, 2026-11-19).
4. **D4 Quick-save without quick-load**: a quick-save is a normal save made at once; loading stays the game's own
   (a snapshot of the process is not possible for the native programs without the game's code paths).
5. **D5 MIDI to a system device**, no built-in MT-32 emulator (Munt is GPL and could be added later; it needs the
   MT-32's ROMs, which the player would supply).

## 9. Risks

1. The EGA/CGA drivers write the hardware's registers directly (`out` to 3C4h/3CEh): their C must keep those writes,
   and the PC must model them; mistakes show only in pictures, which the oracle does not check: DOSBox-X's frames
   are the reference.
2. Calling the save function from the host at the wrong moment could corrupt the game's state: the safe point is
   recognised by the game's own input wait and the inspector's view; a save the game itself could not have made is
   refused.
3. MIDI devices differ; without one the setting falls back to OPL with a message.
