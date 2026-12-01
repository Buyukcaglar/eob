# Phase 7 — Unified engine and front end: detailed plan

Phase 7 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget from `90`: **2–4 person-months**. Input: the
target architecture of [`80-unified-engine.md`](80-unified-engine.md) §2 and its convergence plan §4, the native
EOB1/EOB2 of Phase 4 ([`98-phase4.md`](98-phase4.md)), the native EOB3 of Phase 5 ([`99-phase5.md`](99-phase5.md)),
the inspector and automap of Phase 6 ([`9a-phase6.md`](9a-phase6.md)), and the hashes of every known game file
(`data/file_hashes.tsv`). Planned and started 2026-11-19 on the owner's go-ahead ("start and complete phase 7 and 8,
do not stop between tasks until you need me to answer a question"); the choices of §8 are taken as recommended and
can be revised by the owner.

## 1. What this phase delivers

Until now each game has its own executable (`eob1`, `eob2`, `eob3`, and `eob3pc` for a check), its own `.ini` and
its own way of being set up (EOB1's `START` questions answered by the host, EOB2's `EOSPREFS.DAT` written by the
host, EOB3's sound fixed). Phase 7 makes them one product:

1. **one executable**, `eob` (`eob.exe` on Windows), that runs EOB1, EOB2 and EOB3: started alone it opens the
   launcher; `eob --play <game>` runs a game directly (shortcuts, tests);
2. **the launcher**: the games it found, each identified by its files' hashes (game, version, supported or why not),
   play, settings, saves, party transfer;
3. **settings** in one file, `eob.ini`, replacing `START`, `SETUP` and `SOUND` (graphics, sound, mouse, window,
   automap): the host turns them into what each game expects;
4. **a save manager**: each game's slots with their party, backed up, restored, deleted, imported from a DOS
   installation and exported to one, the automap's sidecars moving with them;
5. **the party-transfer wizard** EOB1 → EOB2 → EOB3: the chosen save is put where the next game's own import reads it
   (EOB2's `TRANSFER EOB I PARTY` reads `EOBDATA.SAV`; EOB3's "Summon the Heroes of Darkmoon" reads `TRANSFER.SAV`),
   and the game's own import screen converts it, as on DOS;
6. **a shared Westwood core** where the C of EOB1 and EOB2 is the same: one source file for both games, proven by both
   games' matching builds (Phase 3) and replays (Phase 4).

## 2. Targets

| Game | Supported version (§8 D2) | Recognised, not supported |
|---|---|---|
| EOB1 | CD 1.7 (`EYE.PAK`'s members) and GOG 1.7 (the same data) | the Unofficial Patch 1.9.2's files (its fixes are Phase 8's game rules) |
| EOB2 | GOG 1.1 English | floppy 1.0, GOG German, GOG Spanish (no translations, `90` §9 item 3) |
| EOB3 | GOG (AESOP/32 runtime, `EYE.RES`) | — |

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| U1 | **One binary**: `eob` runs every supported game; the per-game executables are gone; game, caption, icon and About box are chosen at run time | the suites of U7 run with `eob` only; `tools/port/build.py` builds no other host |
| U2 | **Detection**: a directory is identified by its files' SHA-1 against a table generated from `data/file_hashes.tsv` (game, version, supported); missing or changed files are named | `eob --detect DIR` over the working copies (supported) and the extracted variants (EOB2 1.0/de/es, the Unofficial Patch: recognised, not supported); unit tests |
| U3 | **Settings**: `eob.ini` (per game: game and save folders, graphics, sound, mouse, scale, full screen, automap panel and debug tools); the host gives EOB1 `INTRO.EXE` START's answers from it, writes EOB2's `EOSPREFS.DAT` from it, sets EOB3's sound from it; the old `<game>.ini` files are read once and taken over | unit tests of the file; headless runs with each setting |
| U4 | **Launcher**: an SDL3 window (keyboard and mouse) with the games found, Play, Settings, Saves, Transfer, Add folder; a game runs in a child process of the same executable and the launcher comes back when it ends | scripted UI (`--launcher-script`, screens hashed like the automap's, `tests/golden/launcher/`); the owner's test (U8) |
| U5 | **Saves**: list every slot (name, party, level), back up, restore, delete, import from a DOS installation, export to one; byte copies (saves stay DOS-compatible), the automap's sidecars with them | unit tests over scratch directories; scripted UI |
| U6 | **Party transfer**: EOB1 slot → EOB2, EOB2 slot → EOB3, each checked (size, the game's format) before it is put in place; the next game's own import reads it | unit tests; a headless EOB2 run that reaches its transfer screen with the wizard's file; `eob3-newgame` (the import) unchanged |
| U7 | **Shared Westwood core and no regression**: every module whose C is the same in EOB1 and EOB2 lives once (`derived/dec/ww/`, `derived/port/ww/`); all programs still identical to the originals (`tests/run.py --dec`), the port suite 13/13, AESOP 9/9, cut-scenes 4/4, the inspector and automap checks, all with the one binary | `tests/run.py --dec`, `tests/run.py --port --inspect --automap` |
| U8 | **Playable**: the owner starts each game from the launcher, changes a setting, moves a party with the wizard | owner (manual test recorded in §6) |

## 4. Design decisions

### 4.1 One executable

`src/platform/host/main.c` (the Westwood host: the PC and its programs' libraries) and `eob3_main.c` (the AESOP
host) stay separate files; their `main`s become `ww_main(game, argc, argv)` and `aesop_main(argc, argv)`, and
`GAME_ID`/`GAME_CAPTION` become run-time values. `src/frontend/eob.c` has the program's `main`: `--play eob1|eob2`
→ `ww_main`, `--play eob3` → `aesop_main`, `--play eob3pc` (CHGEN.EXE alone, the oracle check) → `ww_main` with game
`eob3`; `--detect DIR`; nothing → the launcher. The programs' libraries (`eob1_eob.dll` …, `eob3_chgen.dll`) stay
beside the executable, loaded by name as before. Icons: all three in the resources; the window's icon and the About
box follow the game. A game started from the launcher is a child process (`eob --play <game>` with the settings'
options): each game starts from a clean process as before, and a crash cannot take the launcher with it.

On Windows `eob.exe` is a program of the Windows subsystem (2026-11-27, the owner's request; `tools/port/native.py`
`link_exe(gui=True)`: `/subsystem:windows` with the entry `mainCRTStartup`, so the program's `main` stays): no
console window opens with the launcher or with a game. Its output is not lost: redirected (a pipe or a file, as
every tool and test runs it) it is written as before; started from a console without redirection it attaches to that
console (`eob.c`, `use_parent_console`). A shell does not wait for a program of this kind, so by hand `eob --detect
DIR` is `start /wait eob --detect DIR` in cmd or `eob --detect DIR | Out-Host` in PowerShell. A window that cannot
be opened is reported in a message box as well as on stderr.

### 4.2 Detection (`src/frontend/detect.c`)

`tools/frontend/gen_hashes.py` writes `src/frontend/hashes.inc` from `data/file_hashes.tsv`: for each variant the
files the native game reads (data files; the original executables are not read by the native build and are left
out, except where they are the only file that tells two variants apart), name, size and SHA-1. Hashes are facts
about the files, not their content. A directory is matched by name and size first, then SHA-1; the variant with
the most matching files wins; it is *supported* when it is a §2 target and none of its required files is missing or
changed. GOG installs keep EOB1/EOB2's files in the game's folder and EOB3's in its own; the launcher also looks one
level down (a GOG folder holding several games).

### 4.3 Settings (`src/frontend/settings.c`, `eob.ini`)

INI sections `[launcher]`, `[eob1]`, `[eob2]`, `[eob3]`; keys `game`, `save`, `graphics` (`vga`; Phase 8 adds `ega`,
`cga`), `sound` (`adlib`, `off`), `mouse`, `scale`, `fullscreen`, `automap_panel`, `automap_debug`. Relative folders
are the executable's (saves stay in `save/<game>/` beside it). The hosts read their section; command-line options
override it. The old `eob1.ini`/`eob2.ini`/`eob3.ini` are merged into `eob.ini` at the first start and left in place.

The windows (2026-11-27, `src/platform/host/winstate.c`): each of the four sections has `window=x,y,w,h,max`, the
place and size its window was left with (the launcher's, and each game's; EOB3's character generator draws in
EOB3's window). It is written when the program ends and applied at the next start if its title bar is still on a
display; a scripted or headless run neither reads nor writes it. Changing a game's Window size setting drops the
kept size (not the place). Alt+Enter changes any of the four windows between full screen and windowed (also in the
full-screen automap and the cut-scenes); the key does not reach the game. Full screen itself is not remembered: the
`fullscreen` setting decides the start.

### 4.4 Launcher (`src/frontend/launcher.c`)

Our own screens: the game list (title, version, status, folder), and the pages Settings, Saves, Transfer. Keyboard
(arrows, Enter, Esc, Tab) and mouse. Folders are chosen with SDL's folder dialog. A script (`--launcher-script FILE
--launcher-shots DIR`: keys, clicks, shots) drives it for the tests, as the automap's.

Redesigned 2026-11-27 on the owner's request (the first version was 640×400 logical in the automap's 5×7 font,
scaled up). Now:

* **The frame is the window's own pixels.** The pages are laid out in units of 960×600 and the units grow with the
  window (and with the display's scale at the first start), so text and shapes stay sharp at every size; the bars at
  the top (the program, the four pages, the version) and the bottom (the last message, or the page's keys) stay at
  the window's edges.
* **Drawing** is `src/frontend/ui.c`, still our own software drawing into an ARGB frame with no window system (so
  the scripted screens can be hashed): round boxes with smooth edges, glows, pictures scaled by area, and text in two
  faces of **Source Sans 3** (Adobe, SIL Open Font License 1.1) rasterised by **stb_truetype** (public domain or MIT).
  Both are pinned in `tools/toolchain.lock`; `tools/port/build.py` (`build_assets`) compiles the two font files and
  each game's icon (the largest PNG of `src/platform/host/res/*.ico`, decoded by SDL) into the executable, on every
  system. The About box names both and shows the font's licence (resource 5). Text is UTF-8; pair kerning is off.
* **Games** is three cards side by side, each with **the game's title picture**: EOB1's `TITLE-V.CMP` with
  `TITLE-V.COL`, EOB2's `MENU.CPS` with the main menu's five lines written into its box as the game writes them
  (the folder's `FONT8.FNT`; not the version mark "V 1.1"), EOB3's main menu as the game draws it (`EYE.RES`: "Backdrop" 190, "Menu shapes"
  188 over it, "Title palette" 334). `src/frontend/covers.c` reads them from the player's own game folder when the
  launcher starts and when a folder changes; nothing of them is in the executable or the repository. A game without
  a folder, or whose files are not as expected, shows its icon instead. Under the picture: the name, "Ready to play"
  with the version (or why not), the folder, Play and Folder…. Left/Right (and Up/Down) choose, Enter plays, a
  double click on a card plays.
* **Settings** and **Saves** have the three games at the left (icon, name, version) and the rows at the right:
  settings that are on or off show a switch, values of several show ‹ › when chosen, and the list scrolls (12 rows;
  the saves 6 slots) with the selection or the wheel. **Transfer** lists the saves under "game → next game".
* The window is drawn again only after an event, not every frame.

Not checked by a test: the window itself (its size, resizing, the mouse's hover and wheel); the script drives the
same drawing and actions in a 960×600 frame.

### 4.5 Saves and transfer (`src/frontend/saves.c`)

The slots per game: EOB1 `EOBDATA.SAV` (one slot), EOB2 `EOBDATA0.SAV`–`EOBDATA5.SAV`, EOB3 `SAVEGAME\` slots
(`SAVEGAME\SAVEGAME.DIR` and each slot's files). The party's names, the level and the slot's name are read from the
files by the save formats' known offsets (`types.h`, `60` §9). Backups go to `save/<game>/backup/<date-time>/`.
Transfer: EOB1 → EOB2 copies the chosen slot to EOB2's save folder as `EOBDATA.SAV` (33,101 bytes, EOB1's format);
EOB2 → EOB3 copies to EOB3's save folder as `TRANSFER.SAV` (46,891 bytes, as `eob3_main.c`'s import does). Nothing is
converted by the launcher: the games' own code does that.

### 4.6 The shared Westwood core

The convergence of `80` §4, step 2, at module level: a module whose C (comments and address tags aside) is the same
in EOB1 and EOB2 moves to `derived/dec/ww/` or `derived/port/ww/`, listed in their `uses.tsv` (`file`,
`game/program`, `module`) as Phase 3's `common/` files are for the programs of one game. `tools/build/build.py`
(`ww_uses`, `dec_uses`, `dec_source`) and `tools/port/build.py` (`common_file`) find them after the game's own
`common/`; each game compiles the file with its own compiler and headers. The address tags are the first row's
(EOB1's); `tools/dec/names.py` moves them to EOB2's addresses by name through EOB2's `hints.tsv` (`by_name`: the two
compilers' assembler does not pair instruction for instruction, so the twin map of one game's programs does not
apply). Moved 2026-11-19: `block.c`, `retrace.c`, `wait.c` (C) and `tandy.c`, `farcopy.c`, `vretrace.c`,
`rndbyte.c` (the assembler's C); 23 functions.

Function-level merging and step 3 (per-game tables) are not done: they would split the matching modules, which
Phase 3 keeps whole. `tools/dec/wwmap.py` writes the map for a later merge, `data/ww_functions.tsv` (every function
of both games by name and text: 23 shared, 154 the same text in modules that differ, 496 one name with two texts,
190 EOB1's only, 299 EOB2's only); `--check` keeps it current.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **One executable**: `ww_main`/`aesop_main`, run-time game id, caption, icon; `eob --play` | `src/frontend/eob.c`, hosts, `tools/port/build.py` |
| WP2 | **Tools on the one binary**: run.py, check.py, hostrun.py, inspect, automap_ui, cine | `tools/` |
| WP3 | **Detection** | `src/frontend/detect.c`, `hashes.inc`, `tools/frontend/gen_hashes.py`, `eob --detect` |
| WP4 | **Settings** and their use in the hosts | `src/frontend/settings.c`, `eob.ini` |
| WP5 | **Launcher** and its scripted test | `src/frontend/launcher.c`, `tools/frontend/launcher_ui.py`, `tests/golden/launcher/` |
| WP6 | **Saves** and **transfer** | `src/frontend/saves.c`; unit tests |
| WP7 | **Shared Westwood core** | `derived/dec/ww/`, `derived/port/ww/`, build and names tools; `data/ww_functions.tsv` |
| WP8 | **Final run** (U7) and **documentation** (this file's §6, `00`, `90`, `80`, READMEs) | |
| WP9 | **The owner's test** (U8): checklist §6.1 | |

## 6. Status

Started 2026-11-19.

| Exit criterion | Status |
|---|---|
| U1 | met: `tools/port/build.py` builds one host, `build/port/bin/eob.exe` (`src/frontend/eob.c`: the launcher, `--play eob1/eob2/eob3/eob3pc`, `--detect`); the hosts are `ww_main` (`src/platform/host/main.c`) and `aesop_main` (`eob3_main.c`), with the game, caption, icon (resources 11-13) and About box chosen at run time; the inspector's two builds share the binary under prefixes (`src/inspect/inspect.h` `INSP_WW`/`INSP_A3`, `dispatch.c`); `tools/port/run.py`, `tools/aesop/hostrun.py` and the suites run `eob --play` |
| U2 | met: `src/frontend/detect.c` with `hashes.inc` (`tools/frontend/gen_hashes.py` from `data/file_hashes.tsv`); `eob --detect` names the supported working copies and EOB2 floppy 1.0, German and Spanish as not supported (`tests/unit/test_frontend.py`) |
| U3 | met: `src/frontend/settings.c`, `eob.ini` (sections `launcher`, `eob1`-`eob3`; unknown keys kept; an old `<game>.ini` taken over once); EOB1's START answers (sound, mouse), EOB2's `EOSPREFS.DAT`, EOB3's sound, the window's scale, full screen and the automap panel come from it |
| U4 | met: `src/frontend/launcher.c` (Games, Settings, Saves, Transfer; keyboard and mouse; a game in a child process of the same executable); `tools/frontend/launcher_ui.py` drives it by script over scratch folders, 17 screens hashed in `tests/golden/launcher/ui.hashes`. Redesigned 2026-11-27 (§4.4: `ui.c`, `covers.c`, the cards with the games' title pictures) and `eob.exe` made a program of the Windows subsystem (§4.1); the same script passes, its 17 hashes written again |
| U5 | met: `src/frontend/saves.c` (slots with name, party and level; back up, import, export, delete, the automap's sidecars with them, a backup before every change); the scripted UI checks the files |
| U6 | met: the transfer puts an EOB1 slot in EOB2's folder as `EOBDATA.SAV` and an EOB2 slot in EOB3's as `TRANSFER.SAV` after a size check (scripted UI); replay `eob2-transfer` (EOB2's own TRANSFER EOB I PARTY over such a file, the four EOB1 characters shown) in the port suite; `eob3-summon` (EOB3's import) unchanged |
| U7 | met: `derived/dec/ww/`, `derived/port/ww/` (§4.6); `tests/run.py --dec` all programs identical; port suite, AESOP 9/9, cut-scenes 4/4, inspector and automap with `eob.exe` (§6.2) |
| U8 | **closed 2026-11-28**: closed by the owner on 2026-11-28: the checklist is not walked step by step; the owner plays the games and reports problems as they meet them (§6.1 stays as a guide) |

### 6.1 U8: the owner's manual test (checklist)

`build/port/bin/eob.exe` (`eob.ini` beside it; saves in `build/port/bin/save/<game>/`). Each step: works, or what
went wrong.

1. **Launcher**: start `eob.exe` alone (a double click): no console window; the window "Eye of the Beholder Trilogy 64bit"
   with the three games as cards, each with its title picture, its version and "Ready to play" (the folders of the
   old `eob1.ini`...`eob3.ini` taken over). Resize the window: the page grows with it and stays sharp.
2. **Find games**: Find games in a folder... (or Folder... on one game): a folder with a game in it is
   recognised; one without says so; EOB2 floppy 1.0 or a translation, if you have one, says "Not supported" and why.
3. **Play each game** from the launcher (Play, Enter or a double click on its card): the game's own window, icon
   and About box, no console window; quit the game: the launcher comes back.
4. **Settings**: for EOB2 set Sound to Off, play: no music or effects; set it back. For EOB1 set Mouse Off: the game
   plays by keyboard, with no pointer. Window size and Full screen take effect at the next start; the automap side
   panel goes away when set Off.
5. **Saves**: the Saves page lists each game's slots with the party and level; Back up makes a copy (Open folder shows
   it under `backup/`); Delete asks first and keeps a copy; Export to DOS... and Import from DOS... on a DOS or GOG
   installation's folder.
6. **Transfer**: choose an EOB1 save: EOB2's main menu, TRANSFER EOB I PARTY, shows that party; choose an EOB2 save:
   EOB3's Summon the Heroes of Darkmoon imports it.
7. **Shortcuts**: `eob.exe --play eob1` (`eob2`, `eob3`) starts the game directly.

### 6.2 The final run (2026-11-19)

With Phase 8's changes in the same tree: `tests/run.py --dec` all programs identical; `tests/run.py --port --automap
--inspect -j 4`: the port suite 20 replays equal (`eob2-transfer` among them), AESOP 9/9, cut-scenes 4/4, inspector
and automap checks; `tests/run.py --unit-only` 71 tests OK; `tools/frontend/launcher_ui.py` 17 screens equal.

## 7. Order

WP1–WP2 first (everything after runs in the one binary), then WP3–WP4 (what the launcher shows and changes), WP5–WP6,
WP7 (independent of the rest), WP8–WP9. Milestones committed on `main` (not pushed): M9a (one binary, U1), M9b
(launcher, settings, saves, transfer: U2–U6), M9c (shared core and final run: U7), the exit.

## 8. Owner decisions (taken as recommended on 2026-11-19; revisable)

1. **D1 One executable** named `eob` (`eob.exe`); the per-game executables go. A game started from the launcher
   runs in a child process.
2. **D2 Supported versions** as §2: what Phases 4–5 were checked against. Other variants are recognised and shown
   as not supported, with the reason.
3. **D3 Settings file** `eob.ini` beside the executable; saves stay in `save/<game>/` beside it.
4. **D4 Transfer** puts the original file where the next game reads it; the games' own import converts it.
5. **D5 Convergence** at module level only (§4.6); no function-level split of the matching modules.

## 9. Risks

1. Two hosts in one process share the PC's and SDL's global state: the Westwood host already runs inside the AESOP
   host for CHGEN (`PC_EMBED`), so the combination is tried; a game per child process keeps the launcher clean.
2. Moving modules to `ww/` touches Phase 3's tooling (names, tags, `uses.tsv`): `tests/run.py --dec` guards it.
3. The launcher is new UI: the scripted test guards drawing and input, the owner's test (U8) its use.
