# Phase 10 — Linux and macOS ports: detailed plan

Phase 10 of [`90-roadmap.md`](90-roadmap.md) in working detail. Input: the one executable `eob` of Phase 7
([`9b-phase7.md`](9b-phase7.md)) with the enhancements of Phase 8 ([`9c-phase8.md`](9c-phase8.md)), which run the
three games on Windows; Phase 4's Linux check of EOB1 and EOB2 in the pinned Debian VM ([`98-phase4.md`](98-phase4.md)
N7, `tools/vm/port_vm.py`); Phase 5's criterion Q8 (EOB3 on Linux), moved here by the owner on 2026-11-13 ("Linux
and macOS ports are Phase 10 items themselves": macOS first, Linux last). Planned and started 2026-11-28 on the
owner's go-ahead ("complete all rest of the open tasks"; the owner's manual tests of the earlier phases were closed
the same day: the owner plays and reports problems as they meet them). The choices of §8 are taken as recommended
and can be revised by the owner.

## 1. What this phase delivers

1. **One source tree for three systems**: everything `tools/port/build.py` builds on Windows (the program libraries
   of EOB1, EOB2 and EOB3's CHGEN, the one executable with the launcher, the AESOP VM, the cut-scene player, the
   inspectors, the automap, the enhancements) builds with clang on Linux and on macOS, on x86-64 and on ARM64
   (Apple silicon), with no source file of its own per system beyond the window chrome.
2. **The same checks on each system**: the port suite (EOB1 and EOB2 against the oracle's schedules, the graphics
   modes included), CHGEN's check, the AESOP VM's trace check, the cut-scene player's, the inspector's views, the
   automap's models and scripted UI, the launcher's scripted UI, the unit tests; all against the oracle's records
   of the Windows machine (the oracle is deterministic across systems, `91` E2).
3. **What Windows has in its own way**, in a portable form: the window's icon, the About box with the licences, the
   EOB2 import in EOB3, MIDI output, the settings' and saves' places.
4. **Packages**: a `.tar.gz` for Linux and an application bundle (`EOB64.app`, zipped) for macOS, beside Windows'
   zip, made by one tool.

## 2. Targets

| System | Compiler | SDL3 | Checked on |
|---|---|---|---|
| Linux x86-64 | Debian 13's clang 19 (clang only: the build uses its `-nostdlibinc`) | 3.4 or later: built from the pinned source release (`tools/port/sdl_build.py`; Debian 13 has 3.2) | the pinned Debian 13 VM under QEMU (`tools/vm/port_vm.py`) |
| Linux ARM64 | the same clang, `--target=aarch64-linux-gnu` (`EOB_TARGET`) | the same source, built without window systems | the same VM: built there, run by `qemu-user` (stands for the ARM64 questions of Apple silicon as far as Linux can) |
| macOS 12 or later, ARM64 and x86-64 | Apple clang (Xcode command line tools) | Homebrew's `sdl3` | a Mac: `tools/port/hostcheck.py` with the records bundle (§4.5) |

The games' versions are Phase 7's (`9b` §2).

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| X1 | **Builds everywhere**: `tools/port/build.py` builds every program library and `eob` on Linux x86-64, Linux ARM64 and macOS (both architectures), from the sources Windows builds | the build step of `tools/port/hostcheck.py` |
| X2 | **Linux, the games**: in the Debian VM the port suite (all replays `tools/port/check.py` runs on Windows, `eob3-chgen` included), the AESOP suite and the cut-scenes are equal to the oracle's records; `status.py --check`; this is also Phase 5's Q8 | `tools/vm/port_vm.py` |
| X3 | **Linux, the rest**: the inspector's views, the automap's level models and scripted UI, the launcher's scripted UI, the Phase 8 checks (rules, quick-save, MIDI stream) and the unit tests that do not need the DOS tool chain pass in the VM | `tools/vm/port_vm.py` (hostcheck's further steps) |
| X4 | **ARM64**: X2 holds for the ARM64 build run under `qemu-user` | `tools/vm/port_vm.py --arch arm64` |
| X5 | **macOS**: X1–X3 on a Mac | `tools/port/hostcheck.py --bundle` on the Mac, its result file |
| X6 | **System parts**: window icon, About box (licences), EOB2 import, MIDI, full screen and remembered windows work without Windows' API; settings and saves live beside the executable or, for an installed program, in the user's own folder | scripted runs on SDL's dummy drivers; the code paths shared with X2/X3 |
| X7 | **Packages**: `tools/port/package.py` writes the system's package; the unpacked package starts and passes a headless run of one replay | in the VM; on the Mac |
| X8 | **No regression** on Windows: all suites as at Phase 8's exit | the suites |
| X9 | **Playable**: the owner plays each game on macOS and on Linux | owner; as decided 2026-11-28, by reports as problems are met, not a checklist |

## 4. Design decisions

### 4.1 One POSIX path, no Objective-C

The hosts already separate Windows' API from the rest (`#ifdef _WIN32` with a POSIX branch: `dlopen`, `opendir`,
`nanosleep`). Phase 10 keeps two families, Windows and POSIX; macOS takes the POSIX branch and differs only where
the system does (`__APPLE__`): the libraries' suffix (`.dylib`), the place of the user's files, the way a URL is
opened (SDL does both for us: `SDL_GetPrefPath`, `SDL_OpenURL`). Nothing is written in Objective-C: what the window
needs beyond SDL's own (an About box, a file chooser) is done with SDL3 (`SDL_ShowMessageBox`,
`SDL_ShowOpenFileDialog`), so the same C is compiled and checked in the Linux VM.

### 4.2 The window chrome without Windows

`src/platform/host/win_chrome.c` (title bar theme, system menu, About dialog) stays Windows' own. The other systems
get `sdl_chrome.c` with the same interface: the window's icon from the PNG the launcher already carries
(`fe_assets.c`), the About box as a message box with the version, the licences' summary and a button that opens the
repository's page, and the EOB2 import through SDL's file dialog. They are reached by keys, since there is no
system menu to extend: Ctrl+F1 About (F1 alone is a key of the games), Ctrl+I import (EOB3, as on Windows).

### 4.3 Files' places

On Windows the settings (`eob.ini`) and the saves (`save/<game>/`) are beside the executable, and stay there. A
macOS bundle and a Linux package installed system-wide cannot be written to, so on the other systems: beside the
executable when `eob.ini` is there or the directory can be written and is not inside an application bundle (the
build tree, a package unpacked in the user's folder), otherwise the user's folder
(`~/Library/Application Support/EOB64/`; `$XDG_DATA_HOME/EOB64/` or `~/.local/share/EOB64/`):
`src/frontend/settings.c` `data_directory()`, unit test `tests/unit/test_frontend.py` `UserFolder`.

### 4.4 ARM64

The port's C is 16-bit code lowered to fixed-width C (`98` §4.2) and built with `-fwrapv -fsigned-char
-fno-strict-aliasing`; x86-64 is the only processor it has run on. What can differ on ARM64 and is not visible to a
compiler: shifts by the width or more, division by zero (no trap on ARM), unaligned or type-punned access, calls
through function pointers of another type (Apple's ARM64 passes variadic arguments on the stack), `char`'s sign,
`long double`. The replays are the check: the ARM64 build must pass them (X4). (Runs with
`-fsanitize=undefined` were planned as a first look and not made: the ARM64 replays answer the question directly.)

Looked at for Apple's convention, which Linux ARM64 cannot show (2026-11-28): every declaration of the 15 functions
defined with `...` in the games' C and the run-time library is variadic too; the 89 calls through pointers declared
without a prototype (`drawLineFunc`, `printTextFunc`, `copyBlockFunc`, `fillRectFunc`, `copyPageFunc`,
`endCallback`) all reach functions with fixed arguments, which Apple passes as Linux does.

Found by the ARM64 run (2026-11-28): five EOB2 replays differed (`eob2-camp`, `-combat`, `-ega`, `-newparty`,
`-saveload`: decorations drawn that the original does not draw, then the timing after them). EOB2 writes past the end
of `wllVmpMap[46]` (wall types up to 80) into the variables after it in DGROUP (`illusionWallsShown`,
`wllVmpMapRest`); the native build had other neighbours there, which differ by system: x86-64 aligns an array of
16 bytes or more to 16, ARM64 packs, so the writes landed in different entries of `wllShapeMap` (on x86-64 in
entries that the replays did not show). Now `tools/port/lower16.py` gives every initialised file-scope variable of
the games' C without pointers alignment 1, and the games' C is compiled with `-fno-zero-initialized-in-bss`: the
initialised data keep the original's order, sizes and neighbours on every system.

### 4.4a Constant data the games write (macOS)

The games change what C calls constant: Borland keeps literals and `const` data in DGROUP (`98` §4.3). On Windows
and Linux the program library's read-only data is made writable when it is loaded (`src/platform/rtl/image.c`). A
Mach-O library keeps them in `__TEXT`, which can never become writable, so for macOS the games' C is compiled with
`-fwritable-strings -Dconst=` (`tools/port/native.py` `DATA_FLAGS`): nothing of it is read-only and `image.c` has
nothing to do. `EOB_DATA_FLAGS=1` builds that way on any system; the Linux VM's port suite passes built so (22 of
22, 2026-11-28), which is the check of this path short of a Mac.

### 4.5 Checking on a machine without the oracle's tool chain

`tools/port/hostcheck.py` is what the VM ran from a shell script until now, as one tool for any host: build, status
table, unit tests, each suite with `--reuse`, a result line per step. It needs the repository, and a **records
bundle** (`tools/port/bundle.py`, a tar): the games' working copies, the rebuilt executables whose headers the
build reads, the seeds and the oracle's records of every replay. The VM gets the bundle from the host over HTTP as
before; a Mac gets it as a file (`hostcheck.py --bundle FILE`). The bundle holds game files: it is never committed
or published.

The Mac run (X5, X7 on macOS), on a Mac with the private repository (`eob-dev`) checked out:

    xcode-select --install                       # the compiler, once
    brew install sdl3 pkgconf                    # SDL3 3.4 or later
    python3 -m venv build/venv && build/venv/bin/pip install unicorn==2.1.4
    build/venv/bin/python -I tools/port/hostcheck.py --bundle eob-records.tar -j 4

`eob-records.tar` is written on the Windows machine by `python -I tools/port/bundle.py build/eob-records.tar` and
carried over by hand. The result is `build/hostcheck/result.txt` (one `<STEP>-RESULT` line a step, `HOSTCHECK
PASSED` at the end); the package is `build/package/EOB64-v<version>-macOS-<arch>.zip`.

### 4.6 Packages

`tools/port/package.py` writes `build/package/EOB64-v<version>-<system>-<arch>` (`x64`, `arm64` or `universal`, since v1.0.0, §4.8): Windows the zip of `eob.exe`,
`SDL3.dll`, the program libraries and `LICENSE` (as the first release was made by hand); Linux a `.tar.gz` of
`eob`, the libraries, `libSDL3.so.0` (the pinned build; `eob` looks beside itself, `$ORIGIN`), `LICENSE`, the
third parties' licences, a README, a `.desktop` file and the icon; macOS
`EOB64.app` (`Contents/MacOS/eob` with the libraries beside it, `Info.plist`, `eob.icns` written from the icon's
PNG, SDL3 copied into `Contents/Frameworks` with the executable's load path set), zipped. No game files in any.
Signing and notarisation need the owner's Apple developer identity and are left to the owner (an unsigned bundle
runs after the user's confirmation; a locally built one runs as is). `package.py --check` unpacks the package and
runs `eob --detect` and one replay's check with the unpacked executable (X7).

### 4.7 The first Mac build (2026-11-30, v1.0)

On the owner's Mac mini M4 (macOS 27, Apple clang 21), a universal build (arm64 and x86-64, macOS 12 or later):

    # SDL 3.4.18 from the pinned source (not tools/port/sdl_build.py), by CMake with
    #   -DCMAKE_OSX_ARCHITECTURES="arm64;x86_64" -DCMAKE_OSX_DEPLOYMENT_TARGET=12.0 into build/sdl3/universal
    #   (Homebrew's sdl3 is arm64 only)
    export MACOSX_DEPLOYMENT_TARGET=12.0 CC="cc -arch arm64 -arch x86_64"
    export PKG_CONFIG_PATH=$PWD/build/sdl3/universal/lib/pkgconfig
    python3 -I tools/port/build.py
    EOB_CODESIGN_IDENTITY="Developer ID Application: ..." EOB_NOTARY_PROFILE=<profile> \
        python3 -I tools/port/package.py    # signs, notarises, staples, zips build/package/macOS/ again

`build/asm/<game>/<program>/*.EXE` (the MZ headers the build reads) are the originals from `_extracted/`, which the
rebuilt executables equal byte for byte (tools/build/build.py's SHA-1s). Found by the first build, fixed:

1. **Unaligned pointers in initialised data**: the games' C is packed (`#pragma pack(1)`), so a struct with a
   pointer field (EOB1's `FileData fileData[204]`) leaves 8-byte pointers at odd addresses. ARM64's chained fixups
   cannot rebase them and ld64 refuses; the game libraries are linked with `-Wl,-no_fixup_chains` (classic rebase
   opcodes, which x86-64's ld64 falls back to by itself): `tools/port/native.py` `link_flags`.
2. **The residue's BSS labels** (`_program.c`'s assembler) need Mach-O's leading underscore: `tools/port/build.py`.
3. `src/platform/pc/dos.c`'s `undelete` clashed with macOS' `unistd.h`: now `dos_undelete`.
4. `tools/port/package.py`: `-universal` in the name of a fat build, the build machine's run paths taken out of
   `eob`, signing with `$EOB_CODESIGN_IDENTITY` (hardened runtime, timestamp; no entitlements needed: no JIT, the
   program libraries carry the same team).

The zip's top holds `EOB64.app` and `recomplauncher.json` (outside the bundle, whose signature stays whole), without
extended attributes (no `._` files). The notarised v1.0 archive is a file of the private repository's release `v1.0-macos` (never committed: the tree
takes no binaries, `tools/check_tree.py`).

### 4.8 Game launchers and listings (added 2026-11-30, release v1.0.0)

The owner asked for the release to suit the launchers that install ports from GitHub releases and the sites that list
them. What each one reads, and what the project gives it:

| Launcher or site | Reads | The project gives |
|---|---|---|
| RecompLauncher (recomplauncher.com) | one file per system named `<Name>-v<x.y.z>-<System>-<arch>`, a `v` tag; `recomplauncher.json` at the top of the package (its schema, `format` 1) | the package names of §4.6; `tools/port/recomplauncher.json` in every package: the three games (`games`), each with its own optional folder input (`check.file` EOBDATA1.PAK, DARKMOON.CPS, EYE.RES) passed as `--game=DIR` (`src/frontend/eob.c` splits `--name=value`; a folder the player did not choose drops the argument, and the game's folder comes from `eob.ini`), the saves `{install}/save` and `{install}/eob.ini`; for macOS (2026-11-30, the Mac) the program also as
`EOB64.app/Contents/MacOS/eob` (the schema's own form for a bundle, valid before its Beta 55) and the saves also in
`{home}/Library/Application Support/EOB64` (where the bundle keeps them, §4.3; the schema has no macOS placeholder of
its own). Validated against the published schema |
| Quiver | the GitHub release; the system and processor from the file's name | the package names |
| Decomp Buddy | the repository link (a submission form); no format | — |
| sp00nznet's recomp-launcher | `launcher/launcher.json` and a setup command; its installers are built by its reusable workflow | `launcher/launcher.json` and `launcher/setup.ps1` (fetches the newest Windows package into the folder and names the chosen game folder in `eob.ini`). The workflow is not added: it runs that repository's code at `main` with write access to the releases, which is the owner's call |
| recomp.fyi | `.recomp.json`, `.recomp-2.json` ... at the repository's root, one row each | one `.recomp.json` for the trilogy as one entry (game "Eye of the Beholder Trilogy", owner 2026-12-01; until then one file per game) (`tools/public/`, put at the public root by `tools/public_tree.py`) |

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Baseline**: the VM run on today's tree; what does not build or pass on Linux since Phase 4 | this file's §6 |
| WP2 | **hostcheck and bundle**; the VM tool on them, with a development mode (a VM that stays up, reached by ssh) | `tools/port/hostcheck.py`, `tools/port/bundle.py`, `tools/vm/port_vm.py` |
| WP3 | **POSIX build and fixes** until X2 holds | `tools/port/`, `src/` |
| WP4 | **System parts** (§4.2, §4.3), MIDI on the other systems | `src/platform/host/sdl_chrome.c`, hosts, `src/frontend/` |
| WP5 | **The other suites** on Linux (X3) | tools, tests |
| WP6 | **ARM64** (X4) | `tools/vm/port_vm.py --arch arm64` |
| WP7 | **macOS**: build path (`.dylib`, SDL3 from Homebrew or the framework), bundle | `tools/port/native.py`, `build.py`, `package.py` |
| WP8 | **Packages** (X7) | `tools/port/package.py` |
| WP9 | **Final runs** on Windows and in the VM (X8), documentation (`00`, `90`, READMEs) | |
| WP10 | **The Mac run** (X5): decided 2026-11-28, on the owner's Mac mini M4 (Apple silicon, arm64), where the macOS port is developed further; an Intel (x86-64) macOS build stays unchecked until such a Mac is at hand | result file |

## 6. Status

Started 2026-11-28.

| Exit criterion | Status |
|---|---|
| X1 | met for Windows, Linux x86-64 and Linux ARM64 (2026-11-28); macOS universal (arm64 and x86-64) 2026-11-30 on the Mac mini M4 (§4.7) |
| X2 | met 2026-11-28: clean `tools/vm/port_vm.py` run, HOSTCHECK PASSED (port 22/22, AESOP 9/9, cine 4/4, `status.py --check`); Phase 5's Q8 with it |
| X3 | met 2026-11-28 in the same run: inspect 22/22, levels, automap, launcher, rules, unit (with `UserFolder`, run as a plain user) |
| X4 | met 2026-11-28: `port_vm.py --arch arm64`, HOSTCHECK PASSED, after the DGROUP layout fix (§4.4) |
| X5 | partly 2026-11-30 (§4.7): `eob1-intro` equal on arm64 and on x86-64 (Rosetta), `eob2-newparty` equal on arm64, the oracle run on the Mac; the full `hostcheck.py` run is open |
| X6 | met on Linux 2026-11-28 (icon, Ctrl+F1 About, data folder rule by `test_frontend.UserFolder`, MIDI and EOB2 import on the shared code paths); macOS with X5 |
| X7 | met for Windows and Linux (x86-64, aarch64 tarballs; the package check plays `eob1-intro` equal) 2026-11-28; macOS: `EOB64-1.0.0-macOS-universal.zip`, signed, notarised and stapled, 2026-11-30 (§4.7) |
| X8 | met 2026-11-28: Windows hostcheck PASSED with all Phase 10 changes (port 22/22, AESOP 9/9, cine 4/4, inspect 22/22, the rest) |
| X9 | by the owner's reports (2026-11-28) |

WP1–WP9 done 2026-11-28; WP10 (the Mac run) open. The phase closes with X5 and the owner's reports (X9).

2026-11-30: **v1.0.0** released on the owner's order (public repository) with one package per system and its
`.sha256`: `EOB64-v1.0.0-Windows-x64.zip` (Windows hostcheck PASSED on the release's tree),
`EOB64-v1.0.0-Linux-x64.tar.gz` (`port_vm.py --ref` the release's commit, HOSTCHECK PASSED in the VM) and
`EOB64-v1.0.0-macOS-universal.zip` (first the Mac's notarised build of §4.7 from 5cd4cdc, renamed; it lacked the
sidebar border, `--name=value` and `recomplauncher.json`. Rebuilt the same day on the Mac from the release's tree with
the macOS entries of §4.8: notarised, stapled, `eob1-intro` and `eob2-newparty` equal on arm64 and x86-64; the
launcher's scripted UI not run there, its seeds are in the Windows records bundle). Not released: Linux ARM64, whose package carries the console-only SDL3 of the checks (no window
system); a desktop build needs SDL3 cross-built with X11 and Wayland. The release's changes: the
launcher's sidebar marks the chosen game with the gold border of the other lists instead of a bar at its left; the
launchers' files of §4.8; the README's screenshots (`tools/port/readme_shots.py`, `docs/images/`). With the
rebuilt macOS zip, the Windows and Linux packages were repacked with the same `recomplauncher.json` (only that file
changed; public tree 4e7c035). Submitted the same day: RecompLauncher and PlayPorted (one entry a game) and recomp.fyi
(neurocontrarian/recomp-board#445, which reads `.recomp.json`; the daily read adds `.recomp-2.json` and `-3`).
sp00nznet's shared GitHub workflow is left out for good (owner): it runs their code with write access to releases.

2026-12-01: **v1.0.1** on the owner's order: the project is named *Eye of the Beholder Trilogy 64bit* (the
launcher's window and top bar, the About boxes, the executable's ProductName, the macOS bundle's display name, the
Linux menu entry, `recomplauncher.json`, the `.recomp*.json` files, the README; EOB1's own window keeps "Eye of the
Beholder 64bit", and the short name EOB64 of the packages, the bundle and the settings folders stays), and the
program's icon is the owner's "Eye of the Beholder Trilogy Icon" (`src/platform/host/res/eob.ico`,
`tools/port/make_icon.py`, replacing the three icons as one picture; the games' own icons stay). Windows and Linux
x86-64 released first; the Mac builds the macOS package from the same tree and adds it to the release. Added the
same day: `EOB64-v1.0.1-macOS-universal.zip` built on the Mac from 8109063 (§4.7), notarised and stapled
(`eob1-intro` and `eob2-newparty` equal on arm64 and x86-64; Gatekeeper accepts the downloaded app).

2026-12-01: **v1.0.2**, a fix release (player report: the game froze when a mage cast Fireball, at the castle's
entrance in EOB2). Any Fireball crashed: its flying shape is `thrownItemShapes[9]`, which in the original runs on into
`thrownLargeShapes[0]` (DGROUP e404 + 9 x 4 = e428); the native residue block laid the two arrays out apart, so the
read found the padding's NULL and `drawFlyingObjects` faulted (`ovl01.c`). `ovl01.c` and `ovl06.c` now declare the
13 entries `ovl13.c` already did, and `build.py` takes a pointer array's largest declared extent, so
`thrownLargeShapes` is set inside it at the host's offset of index 9 (the only layout change in the five programs).
Checked with replays from a level-7 party's save: Fireball, Melf's Acid Arrow, Lightning Bolt, Ice Storm, Magic
Missile and Haste cast and draw; without the fix the Fireball replay ends in an access violation. Released
2026-12-03 for Windows and Linux. Known since at least v1.0.1 (the v1.0.1 binaries give the same): the inspector's
view of `eob1-ega` differs at mark `loaded`, after the oracle's last sync event (the level's loading, section 4.3 of
docs/9c-phase8.md), with every state digest equal; the host check's inspect step reports it.

2026-12-02, owner's request: **ALL ATTACK** for EOB1 and EOB2, as EOB3 has it, each with a launcher option
(Settings, "All Attack", on by default; `eob.ini` `[eob1]`/`[eob2]` `all_attack`). `src/platform/host/allattack.c`:
a button in the play screen's style in the stone under the arrows, and Space where the game has no use for it (not
with a spell book open), make every party member use the weapons in their hands through the game's own
`gui_processWeaponSlotClickRight` at the dungeon's input (`sched.tsv` call rows, `hooks.tsv` id 1); shields, books
and symbols are skipped, the back rows' close weapons left out (no reach), an empty hand fights with the fist. The
games differ only in the party record (EOB1 0F3h bytes, the hands at 77h; EOB2 159h, at 0DDh), by which the host
tells them apart, and in the play screen's colours. The button is drawn into the window's picture, never into the
game's memory: states, saves and replays are unchanged. `EOB_ALL_ATTACK_TURN=N` presses it at the N-th turn of a
headless run (the button then also in `--frames`); checked with `eob1-combat` (Ann's two hands, Bob's thrown dagger)
and `eob2-combat`.

2026-12-03, owner's request: **new characters at their best** in all three games, a launcher option for each
(Settings, "New characters' stats", on by default; `eob.ini` `max_stats` in `[eob1]`, `[eob2]`, `[eob3]`).
`src/platform/host/maxstats.c`: each character generator (EOB1's EOB.EXE, EOB2's START.EXE, EOB3's CHGEN.EXE) lets
the player raise a rolled character's stats in Modify within its race's and class's limits; with the option a roll
comes out at those limits: strength (18/00 where the race and class allow the percentile), intelligence, wisdom,
dexterity, constitution and charisma at the game's own `chargenMaxStats` (just set by `setStatLimits`), the armour
class the game's for that dexterity (10 + `getDexArmorClassModifier`), the hit points the most Modify allows (EOB1's
`maxHitpoints`, EOB2's and EOB3's `getCharacterMaxHp`). Safe points (`hooks.tsv`, new for EOB3): id 2 at
`generateStats`' start marks a roll, id 4 at `statsAndFacesMenu`'s start (only a new character's first roll leads
there) writes the stats before they are shown, id 3 at `printStats` ends the mark, so that Reroll rolls the dice as
the original does (owner, 2026-12-03) and Modify works as before. Off in replays and checks; `EOB_MAX_STATS=1|0` sets it for a run. Checked with
`eob1-newparty`, `eob2-newparty` (STR 18/00, the others 18, AC 6, HP 42 and 98 for level-3 and level-7 fighters) and
`eob3-chgen` (the elf's DEX 19 and CON 17, the dwarf's CON 19 and CHA 16, the non-warriors' STR 18).

2026-12-03, owner's reports. **The music stuttered** (EOB2's character generator): the host made the OPL's samples
only at the chip's writes, so a held note left the device without samples until the next write, which then made the
whole gap at once and lost what went beyond the queue's half second. Now the samples are also made up to the
virtual time at every picture (`on_vsync`), an empty queue gets 40 ms of silence as a cushion, and the queue is held
to a quarter of a second by leaving out only what goes beyond. Measured on a real-time run of `eob2-newparty`
(SDL's disk audio driver): before, the queue ran dry and overflowed every second; after, neither. **The pointer
behind the ALL ATTACK button**: the game draws its pointer into its picture, the button was drawn over it; the
host keeps the stone under the button while the pointer is away, and with the pointer near, the pixels that differ
from that stone (the pointer, a carried item) stay above the button. The scripted runs' mouse goes through the
button's handler too (off in the replays), so `--frames` checks can show it.

2026-12-03, owner's report: **EOB2's rocks on the forest floor were drawn as lockpicks** (and showed as rocks once
picked up). The floor's and the air's item shapes are `largeItemShapes[dscItemShapeMap[icon]]`; the map's 15 and up
run on into `smallItemShapes` (DGROUP de20 + 60 = de5c; ScummVM's `_smallItemShapes[i - 15]`), as with Fireball's
`thrownItemShapes` in v1.0.2. The native residue block put `smallItemShapes` one pointer further (16-byte padding
after 15), so every small item was drawn as the one before it: some 300 items over the 16 levels (rocks, daggers,
rings, potions, scrolls, wands, the Eye and Hilt of Talon), on the floor, in niches and in flight. `ovl01.c` now
declares `largeItemShapes[41]`, and build.py sets `smallItemShapes` inside it at index 15. Checked: the other
pointer tables of the five programs are declared as far as the code indexes them; EOB1's `largeItemShapes[15][4]`
(480 bytes) runs into its `smallItemShapes` without padding, and its map's largest index (37) stays inside;
a forest replay's frame shows the rock (lockpicks without the fix); the EOB2 replays EQUAL.

2026-12-07: **v1.0.2's packages rebuilt** (player report, public issue #2: EOB1 could not save on Linux; an empty
`EOBDATA.SAV` in the save folder made it work). EOB1's `saveGame`, the camp menu's Save and the title's Load first
open `EOBDATA.SAV` to read it, and ask for "the disk containing EOBDATA.SAV" without end when it is missing: the CD
ships one in the game's directory, GOG only in `__support/save` (laid over the game by its DOSBox), so every GOG copy
was hit, on every system. Played in the window without one, the host now writes an empty `EOBDATA.SAV` into the save
directory (`seed_eobdata_sav`, as `seed_levels_tmp`): the save writes it whole, a load of it says "Unable to load your
saved game!", and the launcher lists no slot for an empty file. Built from v1.0.2's commit with this fix only (the
version stays 1.0.2); the port suite's 20 replays equal on Windows. Added the same day:
`EOB64-v1.0.2-macOS-universal.zip` built on the Mac from fa3da17 (§4.7), notarised and stapled (`eob1-intro` and
`eob2-newparty` equal on arm64; Gatekeeper accepts the app).

2026-12-07: **v1.1.0** on the owner's order, from the Mac: the work since v1.0.2 on `main` (ALL ATTACK for EOB1 and
EOB2, new characters at their race's and class's best, the music's stutter, Reroll, the pointer above the ALL ATTACK
button, EOB2's small items drawn as themselves, EOB1's save without an EOBDATA.SAV). `PORT_VERSION` 1.1.0. Open on
the Windows side: the launcher goldens (`tests/golden/launcher/ui.hashes` carry the version of the top bar; the
Mac cannot write them), the Windows and Linux packages, and the release's publication (the Mac made the public
release as a draft with its own package).

**Found by the Mac's first run of more replays than two, fixed: the variables' neighbours on macOS** (§4.4,
§4.4a). `-fwritable-strings` makes the literals data, and clang writes each into `__DATA,__data` where its function
stands, between the variables around it. EOB1's `giveDefaultItems` reads `classDefaultItemsList[-1]` for a class
with fewer than four first items: in the original the end of `alignmentMenuMasks` (item 511, slot 0, which is taken:
nothing happens); on macOS the literal "CHARGENB" (slot 66: a write far outside the inventory, and
`duplicateItem` of item 20037). v1.0.0 to v1.0.2's macOS builds wrote into the party's memory there
(`eob1-newparty` DIFFERS at the first state after the party's making); main's build crashed (`eob1-newparty`,
`eob1-combat`, `eob1-camp`: SIGSEGV in `duplicateItem`). Now a macOS build's game files get `tools/port/macho_data.h`
(`#pragma clang section data`): the variables lie in `__DATA,__gdata` in the original's order with their
neighbours, the literals stay in `__data` (`native.py` `DATA_FLAGS`; no other system's build changes). The Linux
check of the macOS way (`EOB_DATA_FLAGS=1`) did not show it: ELF's layout of the literals differs. Checked on the
Mac (arm64), the oracle run here: the 20 EOB1 and EOB2 replays of `tests/replays/` that the native programs play EQUAL
(all but `eob2-setup`, whose SETUP.EXE the port does not carry); `hostcheck.py`'s steps `status` and `unit` PASSED. EOB3 has no working copy on the
Mac and is not checked there.

2026-12-08: **v1.1.0 released** (public repository, one commit and the tag `v1.1.0`) with the three packages: `EOB64-v1.1.0-macOS-universal.zip` from the Mac, `EOB64-v1.1.0-Windows-x64.zip` and `EOB64-v1.1.0-Linux-x64.tar.gz` built here from 81ad45f (Windows: hostcheck, every step but inspect's known `eob1-ega` difference at mark `loaded`; Linux: `port_vm.py --ref 81ad45f --steps sdl,build,port,package`, HOSTCHECK PASSED, the 22 replays equal).

2026-12-12: **v1.2.0 released** on the owner's order (public repository, one commit and the tag `v1.2.0`): the key schemes of public issue #3 (docs/9c-phase8.md section 4.5: the templates Original and WASD, the player's own schemes shared by the three games, the letters' rows only at the dungeon's input). `EOB64-v1.2.0-Windows-x64.zip` and `EOB64-v1.2.0-Linux-x64.tar.gz` built here from 9bbcdb1 (Windows: hostcheck, every step but inspect's known `eob1-ega` difference at mark `loaded`; Linux: `port_vm.py --ref 9bbcdb1 --steps sdl,build,port,package`, HOSTCHECK PASSED). Open: the macOS package, built on the Mac from 9bbcdb1 and added to the release.

2026-12-15, public issue #4 (a player with GOG's copy: "why is the copy protection enabled?"): **Disable Copy
Protection**, a launcher option for each game (Settings, off by default on the owner's order; `eob.ini`
`disable_copy_protection` in `[eob1]`, `[eob2]`, `[eob3]`). The port is built from the CD's pristine code, so EOB1 and
EOB2 ask for a word of the manual as the original does and end after three wrong answers, whatever copy the player
has: GOG's crack is a byte of its executables (`01` section 2), which the port does not run. EOB3's crack is in
`EYE.RES`, which it does read (`10` section 4.3), and the same byte is set for retail data: any wrong word passes there.
With the option on the question is not asked at all. EOB1 and EOB2: `hooks.tsv` id 5 at `checkPassword`'s start, of the
new kind `skip` (`rtl_skip`; `PcApi.hook` returns a value, version 6): the function returns at once, as after the right
word. EOB3: `res_no_copy_protection` (`src/aesop/vm.c`) sends the `camp` class's handler of message 313 to its own early
END. Off in replays and checks; `EOB_NO_COPY_PROTECTION=1|0` sets it for a run of EOB1 or EOB2. Checked by calling
`checkPassword` from the dungeon in `eob1-combat` and `eob2-combat` (off: the question; on: play goes on), and message 313
after `eob3-combat` on GOG's and the retail `EYE.RES` (off: the dialog; on: no native call).

2026-12-15: **v1.3.0 released** on the owner's order (public repository, one commit and the tag `v1.3.0`): Disable Copy Protection. `EOB64-v1.3.0-Windows-x64.zip` and `EOB64-v1.3.0-Linux-x64.tar.gz` built here from f772fb7 (Windows: hostcheck, every step but inspect's known `eob1-ega` difference at mark `loaded`; Linux: `port_vm.py --ref f772fb7 --steps sdl,build,port,package`, HOSTCHECK PASSED). Replaced the same day, see below.

2026-12-15: **v1.3.0's packages replaced** on the owner's order, the version kept: the automap's rotatable oblique view (`9e-automap-perspective-study.md`) merged into `main`. Both packages built here from f29c3bb (Windows: hostcheck, every step but inspect's known `eob1-ega` difference at mark `loaded`, and the EOB1, EOB2 and EOB3 replays equal with `EOB_AUTOMAP_TEST=5`; Linux: `port_vm.py --ref f29c3bb --steps sdl,build,unit,port,levels,automap,package`, HOSTCHECK PASSED, the plain view's scripted screens equal to Windows'). The public tag `v1.3.0` moved to the new commit. Not merged: `exp/eob2-imagegen`, the parked HD experiment. Open: the macOS package, built on the Mac from f29c3bb and added to the release (v1.2.0 has none either).

## 7. Order

The owner's order is macOS first, Linux last. The work for both is the same POSIX code, and the only machine here
that is not Windows is the Linux VM, so the shared work (WP1–WP6) is checked there first; the macOS parts (WP7) are
written alongside and the Mac run (WP10) closes the macOS port. Linux's package and exit come after the macOS
parts are written.

## 8. Owner decisions (taken as recommended on 2026-11-28; revisable)

1. **D1 SDL only, no Cocoa code** (§4.1): one portable chrome for macOS and Linux, less native than a macOS menu
   bar entry, but checked on every build. A native macOS menu can be added later.
2. **D2 Ctrl+F1 opens the About box** on macOS and Linux (§4.2).
3. **D3 Files beside the executable when possible, else the user's folder** (§4.3); Windows unchanged.
4. **D4 SDL3 bundled** in the Linux package (built from the pinned source: the distributions' SDL3 is still
   older than 3.4) and in the macOS application (Homebrew's).
5. **D5 No signing** of the macOS bundle by the project's tools (§4.6). Revised by the owner 2026-11-30: the v1.0
   bundle is signed with the owner's Developer ID and notarised (`EOB_CODESIGN_IDENTITY`, §4.7).
6. **D6 ARM64 Linux under emulation** as the stand-in for Apple silicon until a Mac runs the check (§4.4).

## 9. Risks

1. No Mac is reachable from the development machine, and no cross compiler for macOS is installed on it: the
   macOS-only lines (`__APPLE__` in `settings.c`, the hosts' library path, CoreMIDI in `eob3_main.c`, `native.py`
   and `package.py`'s bundle) are compiled and run for the first time on the Mac. They are kept few (§4.1), and
   hostcheck reports each step.
2. Apple's ARM64 calling convention for variadic functions differs from Linux's: a call through a mismatched
   function pointer that works on Linux ARM64 can fail on a Mac. Looked at in §4.4: none found.
3. SDL's software renderer or text rasteriser giving other pixels on another system would break the scripted UI
   hashes (launcher, automap): the pictures are drawn by our own code into a buffer, so only the scaling could
   differ; such hashes are taken before SDL's scaling.
