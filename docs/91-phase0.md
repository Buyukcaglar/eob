# Phase 0 — Foundation: detailed plan

Phase 0 of [`90-roadmap.md`](90-roadmap.md) in working detail: what is built, in which order, what each piece must
prove, and what the project owner has to provide. Budget: **0.5–1 person-month** (≈ 2–4 weeks for one person).
Scope is the two Westwood games (16-bit real mode). The EOB3 / AESOP track starts in parallel but has its own phase
(Phase 5); Phase 0 only prepares its tools.

## 1. Why this phase exists

Every later phase is judged by one question: *does the rebuilt program behave exactly like the original?* Phase 0
builds the means to answer it mechanically:

1. a **reproducible original run**: the unmodified `EOB.EXE` / `START.EXE` running in an emulator we control, with
   deterministic time, so the same input always gives the same frames;
2. a **replay format** that records input once and plays it back against the original and, later, every rebuild;
3. **hashes** (files, frames, OPL register writes, later game-state digests) that turn "behaves the same" into a
   yes/no check;
4. the **toolchain and compilers** that Phases 1–4 build with.

## 2. Exit criteria (all must hold)

| # | Criterion | How it is checked |
|---|---|---|
| E1 | EOB1 (v1.7 pristine `START.EXE` → `INTRO.EXE` → `EOB.EXE`) and EOB2 (v1.1 en-US `START.EXE`) boot to their main menu inside the oracle harness, with the MCGA/VGA driver | scripted run; the menu frame's hash matches the reference capture (E3) |
| E2 | One recorded replay per game (intro skipped, new party started, a few steps walked) reproduces **identical frame-hash and OPL-log sequences on two consecutive runs**, and on a second machine | `tests/` runner, hashes compared byte for byte |
| E3 | The harness agrees with DOSBox-X on the **sequence of distinct frames** for the scripted boot to the menu (timing may differ; the content and order of distinct frames may not) | comparison script, frame dumps from both |
| E4 | `tools/gamedir.py` identifies every supported installation from `file_hashes.tsv` and refuses unknown or modified files | unit test over the user's `_references/` |
| E5 | Toolchain pinned: every tool's version, source URL and SHA-256 recorded in `tools/toolchain.lock`; a fresh machine can be set up from it | `tools/check_toolchain.py` passes |
| E6 | Route decided (owner decision §9.2): either the original compilers are installed in a pinned DOS image and pass the **compiler fingerprint test** (§4.5), or Route T is recorded as the plan | entry in `90` §9 |
| E7 | Repository hygiene enforced: a check fails if game data, extracted text or anything under `_references/` / `_extracted/` is staged | pre-commit hook + `tools/check_tree.py` |

## 3. Status (2026-11-03)

| Work package | State |
|---|---|
| WP1 Repository and licence | **done** (commit `ceb90f8`): GPLv3, README, skeleton, `derived/` split, SPDX headers |
| WP2 Owner decisions and contacts | open, see §5 |
| WP3 Toolchain | **done**: all tools in `tools/external/`, pinned in `tools/toolchain.lock`, `tools/check_toolchain.py` passes (Munt deferred) |
| WP4 Original compilers | **done**: TC++ 1.00 and BC++ 2.0 in `tools/external/` (owner-supplied, not in git), fingerprint test passed, Route M decided |
| WP5 Version catalogue and game-directory tool | **done**: `tests/golden/versions.tsv` (9 variants), `tools/gamedir.py`, `tests/unit/test_gamedir.py` |
| WP6 Static API survey | **done**: `tools/re/dosapi_scan.py`, `docs/data/dosapi_*.tsv`, summary in `20` §9 |
| WP7 Replay format | **done**: `docs/92-replay-format.md`, `tools/oracle/replay.py` |
| WP8 Oracle harness | **done**: `tools/oracle/` (run, view, record), HLE specified in `docs/93-hle.md` |
| WP9 Reference environment (DOSBox-X) and validation | **done**: `tools/dosbox/*.conf`, `dosbox_ref.py` (headless), `compare_frames.py` |
| WP10 Test runner and hygiene checks | **done**: `tests/run.py`, `tools/check_tree.py`, `tools/hooks/pre-commit` |

Exit criteria:

| # | State | Evidence |
|---|---|---|
| E1 | **met** | `tests/replays/eob1-newparty.txt` (mark `menu`, tick 1900) and `eob2-newparty.txt` (mark `menu`, tick 3900) reach the main menu with MCGA / MGA; the menu frames match DOSBox-X (E3) |
| E2 | **met** | `tests/run.py` runs each replay in a fresh process and compares with `tests/golden/*.hashes` made by an earlier run: all equal (frames, OPL, marks, instruction count). Second machine: `tools/vm/e2_vm.py` boots a headless Debian 13 VM (QEMU + WHPX, Linux 6.12, Python 3.13.5, Unicorn 2.1.4 Linux wheel; the host runs Windows 11, Python 3.14.2) on commit `3a002df`; all three replays PASS against the committed golden hashes (2026-11-03). The VM shares the host's CPU, so a run on separate hardware remains a useful extra check, not a requirement |
| E3 | **met** | `compare_frames.py`: EOB1 boot to the menu, the first 46 s of the EOB1 intro (`eob1-intro.txt`) and EOB2 boot to the menu: every stable frame (≥ 0.2 s) of each run appears in the other, in order, pixel for pixel. Frames caught mid-drawing differ in timing only (`92` §6) |
| E4 | **met** | `tests/unit/test_gamedir.py`: all 9 variants identified, modified, unknown and missing files refused |
| E5 | **met** | `tools/check_toolchain.py` passes |
| E6 | **met** | Route M decided by the owner 2026-11-03, recorded in `90` §9 item 2. Turbo C++ 1.00 (EOB1, `-O`) and Borland C++ 2.0 (EOB2, `-O -G`) are pinned in `tools/toolchain.lock`, run in headless DOSBox-X, and pass the fingerprint test (§5 item 6) |
| E7 | **met** | `tools/check_tree.py` as pre-commit hook (`git config core.hooksPath tools/hooks`) |

Findings on the way: EOB2 swallows keys during the skippable wait after its menu fades in (a replay must press a
key to end it first); EOB2 needs `EOSPREFS.DAT` (written by `SETUP.EXE`), supplied with the replay's `seed` line;
DOSBox-X ZMBV motion vectors may point past the frame edge (the codec border reads as zero), which the decoder now
handles. Speed: about 5–13 million emulated instructions per second, so the whole suite (three replays, two minutes of
virtual time, run in parallel) takes under a minute.

## 4. Work packages

### WP1 — Repository and licence (done)

Layout in `90` §3. Own work is `GPL-3.0-or-later`; tools that import Unicorn are `GPL-2.0-or-later`; `derived/` is
outside the project licence. Commits only on the owner's request.

### WP2 — Owner decisions and contacts

Nothing technical blocks on these, but WP4 does, and Phases 1–3 depend on the route.

* **Compilers (decides Route M vs Route T).** Recommended: obtain Turbo C++ 1.00 and Borland C++ 2.0. They are what
  makes the readable C provably equivalent.
* **Contacts**, in priority order:
  1. nixheb: licence and build scripts for `eob2-sources`. If they are usable, EOB2's Phase 3 shrinks by 2–4 PM.
  2. Joonas Hirvonen: the ASE/ASE3 data tables, and permission to reuse the UX.
  3. The owner of the encrypted Amiga source archives: the password.
  4. VOGONS / mirekluza: the MHT archive of the deleted original AESOP thread.
* **Supported versions** beyond the primary targets (`90` §9.3). They don't affect Phase 0, but they change the
  replay set in Phase 2.

### WP3 — Toolchain

Everything is installed inside the repository under `tools/external/<name>-<version>/` (ignored by git). The
original archives are kept in `tools/external/_downloads/`. Every download is recorded in `tools/toolchain.lock`
(TSV: name, version, file, SHA-256, hash source, licence, folder, probe file, URL) and checked against the
publisher's hash where one exists. Archives are unpacked with 7-Zip or tar; no installer is run. Ghidra and Visual
Studio stay where they were installed before (`C:\Tools`, `Program Files`). Downloads need the owner's OK, stating
the file name, source and size.

| Tool | Purpose | Licence | Source | State |
|---|---|---|---|---|
| Ghidra 12.2 + JDK 25 | analysis DB (Phase 1) | Apache-2.0 / GPL+CE | — | installed |
| Visual Studio 2026 Pro (MSVC, bundled CMake/Ninja, clang) | native builds, C oracle | proprietary / Apache-2.0 | — | installed (CMake not on PATH: use a VS developer shell) |
| Python 3.14, capstone 5.0.7, unicorn 2.1.4 | survey tools, harness prototype | PSF / BSD / GPL-2.0 | — | installed |
| 7-Zip, Git 2.45 | archives, VCS | LGPL / GPL-2.0 | — | installed |
| **DOSBox-X** 2026.10.01 (vsbuild win64 portable) | reference runs, debugger, frame capture, building with the original compilers | GPL-2.0 | github.com/joncampbell123/dosbox-x releases | installed |
| **QEMU** 11.1.0 (build 20260811) + **FreeDOS 1.4** LiteUSB image | for Borland tools that fail under DOSBox (protected-mode TLINK/BCC paths) | GPL-2.0 | qemu.weilnetz.de (Windows builds), freedos.org (ibiblio mirror) | installed |
| **UASM** 2.57r | MASM-syntax assembler emitting OMF for the reassembly (Phase 2) | Watcom-style / Sybase OSL | github.com/Terraspace/UASM | installed |
| **Open Watcom 2** (snapshot 2026-11-01) | 16-bit C cross-compiler for test stubs; `wdis`/`wlib` OMF tools | Sybase OSL | github.com/open-watcom/open-watcom-v2 releases | installed |
| **SDL3** 3.4.18 (VC devel) | platform layer (Phase 4; the harness viewer in Phase 0) | zlib | github.com/libsdl-org/SDL releases | installed |
| **Nuked-OPL3** (git 765ec96) | OPL reference for audio comparison | LGPL-2.1 | github.com/nukeykt/Nuked-OPL3 (source; copied into `src/third_party/` when first used) | installed |
| Munt (optional) | MT-32, only if EOB2's MT-32 driver is a target | LGPL / GPL | github.com/munt/munt | later |

Deliverables: `tools/toolchain.lock` and `tools/check_toolchain.py`, which checks presence and versions and prints
what is missing.

### WP4 — Original compilers (Route M)

The owner obtains these legally, and they are never committed:

* **Turbo C++ 1.00** (1990) for EOB1. It must be 1.00: 1.01 generates different code (the Keen precedent).
* **Borland C++ 2.0** (1991) for EOB2 and EOB3's `CHGEN.EXE`.
* Optional: **Watcom C/386 9.x**, for relinking `INTERP.EXE` (an EOB3 oracle aid only).

Setup:

1. A DOS disk image per compiler (`tools/external/dos-images/tcpp100.img`, `bc20.img`), installed from the original
   disks. Record the SHA-1 of each compiler binary in `tools/toolchain.lock`.
2. A **pinned DOS date and time** in every build run. TLINK writes the date into overlay data, so a byte-identical
   rebuild needs it. Use the original build date where it can be read from the binaries, or a fixed one.
3. A scripted, headless build driver (`tools/build/dosbuild.py`). It mounts the image plus a shared source folder in
   DOSBox-X (or in QEMU if a tool fails there), runs a generated `BUILD.BAT`, and collects the outputs and the exit
   status.
4. **Compiler fingerprint test** (exit criterion E6). Compile a small probe C file that uses the idioms seen in the
   game: large model, `far` calls, a `switch`, register variables, structure copies, long arithmetic helpers. Check
   that the output reproduces the game's code shapes:
   * the prologue and epilogue forms;
   * the jump-table layout of a `switch`;
   * which RTL helpers are called (`LXMUL@`, `SCOPY@`, `N_LXLSH@` …);
   * the C0 startup sequence in `docs/20` §2, byte for byte.

   This proves we have the right compiler version before Phase 3 starts.

If Route T is chosen instead, WP4 shrinks to recording that decision. Phase 2's byte-identical rebuild doesn't need
the compilers either way (it uses our assembler and linker).

### WP5 — Version catalogue and `gamedir.py`

* `tests/golden/versions.tsv`: one row per supported variant (game, variant id, language, file, size, SHA-1),
  generated from `docs/data/file_hashes.tsv`. It contains hashes only, no data.
* `tools/gamedir.py <dir>` identifies the variant, flags files that are missing or modified, and recognises known
  patches (GOG crack, Unofficial Patch 1.9.2). It also understands EOB1's `EYE.PAK` packaging (via `blast.py`). The
  harness, the test runner and later the front-end use it for version detection.

### WP6 — Static API survey (sizes the HLE)

`tools/re/dosapi_scan.py` scans every Westwood program and driver (with overlays, via `bovl_map.py`):

* For each `int 21h / 33h / 10h / 16h / 1Ah / 2Fh / 67h` site, it finds the constant loaded into AH/AX before the
  call and tabulates the functions used per program.
* It lists every `in`/`out` port constant: PIT 40h–43h, PIC 20h/21h, keyboard 60h/61h/64h, VGA 3C0h–3DAh, OPL
  388h/389h, CMOS 70h/71h, and joystick 201h if present.
* It finds the **sources of non-determinism**: reads of the BIOS tick count (`0040:006C`), INT 1Ah, INT 21h 2Ah/2Ch
  (date and time), PIT counter latches (port 40h reads), and CMOS. These are the inputs the replay header must pin.
* It finds memory-manager use: EMS (`INT 67h`), XMS (`INT 2Fh` 43h), and how the overlay manager falls back when
  neither is present.

Output: `docs/data/dosapi_<program>.tsv`, and a short section added to `docs/20` that lists the HLE surface. This
also tells WP8 which BIOS data area fields must be filled in.

### WP7 — Replay format (`docs/92-replay-format.md`)

The format is line-based UTF-8 text, so it diffs well and can be edited by hand. Version 1:

```
EOBREPLAY 1
game      eob1                         # variant id from versions.tsv
exe       f2bb352fbb1556d03aced278a026886817e4c2df   # SHA-1 of every program file run, one line each
config    driver=MCGA sound=adlib      # the game's own setup choices
clock     1992-01-01T12:00:00          # DOS date/time at power-on (pins RNG seeds)
cpu       ips=4000000                  # virtual instructions per second (defines time)
pit0      divisor-at-start=65536
start     tick=0
# tick = count of IRQ0 interrupts delivered since start (the game's own timebase once it reprograms the PIT)
@120 key   down 1C                     # set-1 scan code, make
@123 key   up   1C
@300 mouse 160 100 L                   # absolute position in mode-13h pixels, buttons
@900 mark  menu                        # named checkpoint: frame hash recorded here
end   @5000
```

Rules:

* **Time is virtual.** It is derived from the instruction count only (`cpu ips`), never from the host clock. IRQ0
  fires whenever the instruction counter crosses the next PIT period, and the vertical retrace (bit 3 of port 3DAh)
  toggles at 70 Hz of virtual time. So a replay reproduces everything, including the timing of the music.
* Input events are delivered at the IRQ0 boundary of their tick. The keyboard goes through IRQ1 and port 60h; the
  mouse is handled through the INT 33h HLE state.
* **Recorded outputs** go in a separate sidecar file (`.hashes`), not in the replay:
  * a frame hash per presented frame: SHA-1 over the 64,000-byte 320×200 index buffer plus the 768-byte DAC
    palette, taken when the game starts waiting for retrace after a change;
  * a rolling OPL register-write hash per tick;
  * later, a game-state digest from the inspector.
* A replay can be played against any target: the original in the harness, a reassembled build (Phase 2), or the
  native port (Phase 4). The same hashes must come out.
* The **recorder** is part of the harness viewer: input comes from the SDL3 window, and the result is written as
  text.

### WP8 — Oracle harness (`tools/oracle/`)

The harness runs the original 16-bit program unmodified. Its HLE layer covers DOS, BIOS and the hardware in a form
the native port can reuse.

**Language and licence plan:**

* **Phase 0 prototype: Python + Unicorn**, licensed GPL-2.0-or-later. Python is fast to write and debug; Unicorn is
  proven, and is already used by `unlzexe_emu.py`.
* **Long term: our own 8086 interpreter in C (GPL-3.0-or-later)**, sharing one HLE with `src/platform/`. The games
  use plain 8086 instructions only (`docs/20` §3), so a complete interpreter is a few thousand lines. It avoids the
  Unicorn/GPLv3 incompatibility and can ship inside the engine as a debug and compare mode. Unicorn stays as a
  differential test for our core: same program, same input, compare registers and memory at every IRQ.
* The HLE is written once in a language-neutral way: a table-driven specification in `docs/93-hle.md` plus the
  Python implementation, then ported to C in Phase 1/2. Don't wait for the C core before getting results.

**Components (prototype):**

| Module | Function |
|---|---|
| `loader` | MZ load at a fixed PSP segment (e.g. 0x0800), relocations, environment and command tail; a memory map with conventional memory only, BDA filled in (equipment word, video mode, tick count) |
| `cpu` | Unicorn in 16-bit mode, instruction counting; hooks for `INT n`, `IN`/`OUT`, and HLT/invalid opcodes |
| `dos` | the INT 21h subset from WP6: files on a read-only VFS over the game directory plus a writable overlay for saves and `LEVELS.TMP`; memory allocation (48h/49h/4Ah) over a real MCB chain; 4Bh EXEC for EOB1's START → INTRO → EOB chain (child loaded in the same address space and the parent resumed at exit); 4Ch exit; date and time from the pinned clock |
| `bios` | INT 10h (mode set 13h and text mode, set DAC), INT 16h (if used), INT 1Ah from virtual time |
| `mouse` | INT 33h functions from WP6, absolute position from the replay |
| `pic`, `pit` | IRQ0 rate from the PIT divisor the game programs; IRQ0/IRQ1 delivered via the vectors the game installs (it hooks INT 8 and INT 9), with EOI handling on port 20h |
| `kbd` | port 60h/61h/64h, a scan-code queue fed by the replay |
| `vga` | the A000 window as plain memory; DAC ports 3C7h–3C9h; the sequencer and CRTC ports the drivers touch, logged; retrace bit from virtual time |
| `opl` | 388h/389h writes logged with their tick; status reads return the expected timer bits (the AdLib detection loop); optionally fed into Nuked-OPL3 for listening |
| `trace` | optional instruction or call trace, written as compressed text; overlay-aware addresses (`segment:offset` plus the overlay id from `bovl_map.py`) |
| `viewer` | an SDL3 window (via the Python ctypes binding), or PNG dumps when headless; the replay recorder |

**Overlays.** No special handling is needed: the program's own VROOMM manager loads overlays through INT 21h
(open, seek, read). Reporting "no EMS/XMS" sends it down its conventional-memory path. The `trace` module needs the
overlay id to name addresses, and it reads it from the manager's data (the format is known from `bovl_map.py`).

**Graphics drivers.** The game loads its `*.OVL` driver through INT 21h and links it by itself (`docs/20` §4). The
harness only provides the file.

**Order of work:**

1. Run `EOB.EXE` to its first INT 21h and print the calls.
2. Reach the first mode set.
3. Reach the first frame, and dump it.
4. Add the timer and keyboard, so the menu responds.
5. EOB1 chain: run `START.EXE`, exec `INTRO.EXE`, then exec `EOB.EXE`.
6. EOB2 `START.EXE`.
7. Make it deterministic: two runs give the same hashes.
8. Add the recorder and replay player.

Expected trouble spots:

* the AdLib detection timing loop;
* PIT read-back used for delays;
* self-modifying INT 3Fh stubs (fine under emulation, but they need the trace to be overlay-aware);
* any busy-wait on the BIOS tick count.

### WP9 — Reference environment (DOSBox-X) and validation

* `tools/dosbox/<variant>.conf`:
  * fixed `cycles` (4000), `machine=vgaonly`, `memsize=4`, EMS/XMS/UMB off (to match the harness);
  * `sbtype=sb1`, `oplmode=opl2` (the AdLib ports at 388h), PC speaker off; the date and time are set in the
    autoexec (`date`/`time`);
  * the game directory mounted from a copy of the user's installation (`build/dosbox/<variant>/game`), never
    `_references/` itself.
* `tools/oracle/dosbox_ref.py` runs DOSBox-X headless (SDL dummy drivers, no window), types keys with `autotype`,
  records an AVI (ZMBV, decoded by `zmbv.py`) and reduces it to a **sequence of distinct frames** (consecutive
  duplicates removed). Real-time timing differs between DOSBox-X and the harness, so only the content and order of
  distinct frames are compared (exit criterion E3).
* The comparison script `tools/oracle/compare_frames.py` compares in RGB (DOSBox-X captures 32-bit video): harness
  frames are converted with the DAC expansion `v << 2 | v >> 4`. Frames shown at least 0.2 s must match both ways and
  in order; frames caught mid-drawing are counted for information only.
* DOSBox-X stays the human reference: for playing, debugging (its debugger with breakpoints at `seg:off`) and
  answering "what does the original do here" when the harness and the port disagree.

### WP10 — Test runner and hygiene

* `tests/run.py`, which:
  * finds the user's installation (from an environment variable or `tests/local.cfg`, which is ignored by git);
  * checks it with `gamedir.py`;
  * runs every replay in `tests/replays/` against the chosen target;
  * compares the results with `tests/golden/*.hashes`.

  Golden hash files are committed: they are hashes, not data.
* `tools/check_tree.py` and a pre-commit hook. The check fails if a staged file:
  * matches a game-data extension;
  * is larger than 1 MB;
  * lies under `_references/` or `_extracted/`;
  * contains more than a few kilobytes of non-text bytes.
* CI comes later, when there is a public remote. Every test needs the user's own game files, so CI can only run the
  tool unit tests and the hygiene check.

## 5. What the owner needs to provide or decide now

1. ~~OK to download the WP3 tools~~ — done 2026-11-03.
2. **Compilers**: ~~obtain Turbo C++ 1.00 and Borland C++ 2.0~~ — both owner-supplied and passing the fingerprint
   test (item 6). **Route M decided 2026-11-03** (`90` §9 item 2).
3. **Contacts**: whether to contact nixheb, Joonas Hirvonen, the Amiga archive owner and VOGONS, and who does it.
4. **A remote repository** (private or public) whenever pushing should start. Not needed for Phase 0.
5. ~~Second machine for E2~~ — done 2026-11-03 in a Debian VM (`tools/vm/e2_vm.py`). Optional extra check on other
   hardware: `python -I tests/run.py --no-unit` with `tests/local.cfg` pointing at the installations.
6. **Compilers, sources** (2026-11-03): no authorised download exists for Turbo C++ 1.00 or Borland C++ 2.0.
   Embarcadero's Antique Software page offers only Turbo C++ 1.01 and Turbo C 2.01 (free account required, no
   redistribution). Copies on abandonware sites are not authorised and are not used. Ways forward: a second-hand
   retail copy of each (disks or images made from them by the owner); Turbo C++ 1.01 from Embarcadero as a test of
   whether 1.01 generates the same code as 1.00 for EOB1 (the fingerprint test in §4.5 decides); or Route T.
   Owner-supplied copies, checked and imported 2026-11-03 (outside git, pinned in `tools/toolchain.lock`):
   * **Borland C++ 2.0** (EOB2): complete 11-disk set; installed without `INSTALL.EXE` into
     `tools/external/bcpp-2.0/BORLANDC/` (BCC 2.0, TLINK 4.0, TASM 2.51, all memory models, `OVERLAY.LIB`); a
     large-model test program builds and runs in headless DOSBox-X. Passes the fingerprint test (below).
   * **Turbo C 1.0** (1987) in `tools/external/tc-1.0/TC/`: works, but it is the C-only predecessor, not EOB1's
     Turbo C++ 1.00 (no C++, no VROOMM overlays).
   * A trimmed IDE-only Turbo C++ 1.00 copy (`TC.EXE` 1.00 with the small-model library; no `TCC`, `TLINK`, other
     models or `OVERLAY.LIB`) was not imported; superseded by the complete set below.
   * **Turbo C++ 1.00** (EOB1): complete 8-disk 5.25" set, installed without `INSTALL.EXE` into
     `tools/external/tcpp-1.00/TC/` (`TCC` reports "Turbo C++ Version 1.00"; all memory models, `OVERLAY.LIB`).
     Passes the fingerprint test (below).
   * **Turbo C++ 1.01** (complete 4-disk set) in `tools/external/tcpp-1.01/TC/` (TCC 1.01, TLINK 3.01, all memory
     models, `OVERLAY.LIB`); a large-model test program builds and runs. Library check (runtime-library modules
     matched in the game binaries with linker fixups masked): where the TC++ 1.01 and BC++ 2.0 large-model
     libraries differ, EOB1 `EOB.EXE`/`INTRO.EXE` contain only the 1.01 versions (7 and 10 modules) and EOB2
     `START.EXE` only the 2.0 versions (20). But where the 1.00 and 1.01 small-model libraries differ, EOB1
     `START.EXE` contains only the **1.00** versions (6 modules, e.g. `WRITE`, `SETUPIO`, `FNSPLIT`). So EOB1 was
     linked with the 1.00 library: 1.01 cannot rebuild it byte for byte as is.
   * **Fingerprint test** (2026-11-03). Game functions were rewritten in C, compiled with `-ml -c` under several
     option sets in headless DOSBox-X, and searched for in the game binary with fixups and same-segment call
     displacements masked. Probes and configurations: `build/fp100/`, `build/fp101/`, `build/fp20/` (not in git).
     * **BC++ 2.0 against EOB2 `START.EXE`: passes.** `C0L.OBJ` matches byte for byte. With **`-O -G`** (`-O -Z
       -G` gives the same code; without `-O` or `-G` fewer match), 8 of 9 functions are byte-identical:
       comparisons, a far-pointer char swap with a stack temporary, calls with far data, `itoa`/`strlen` on a stack
       buffer, `push cs; call` to a local function, a `rand()` range loop (`LXMUL@`, `LDIV@`), and a long
       multiply-add passed to a function. The one miss is a `switch` (jump table, register variable, do-while
       loops): with `-O` the compiler merges two identical `flag = 0; break` tails, which the game keeps
       separate, and without `-O` it loses the register reuse the game has. As BC++ 2.0 is certainly EOB2's
       compiler, the miss comes from the reconstructed C, not the compiler. EOB2 thus has its compiler and
       options for Route M.
     * **TC++ 1.01 against EOB1 `EOB.EXE`: code generation nearly passes; startup and library do not.** With
       **`-O`** (`-O -Z` the same), 8 of 10 functions are byte-identical (the same kinds as above, plus `sprintf`
       with literals). Misses: the same `switch` as in EOB2, which does not count (see above); and a long
       multiply-add whose result is passed on, where the game pushes the high word still in `BX` and 1.01
       reloads it from the stack (one instruction; rephrasing the C did not change it; its EOB2 counterpart was
       rewritten and compiles exactly with BC++ 2.0). That one instruction is the only hint that 1.00 generates
       different code; it is not proof. The C0 startup code differs in every memory model: EOB1's calls `main`
       before patching its exit code and reaches `exit` with a far call; 1.01's does it the other way round
       with `push cs; call` (the IDE-only 1.00 copy's `C0S.OBJ` matches no better). With the 1.00-only library
       modules above, a byte-exact EOB1 rebuild needs genuine **Turbo C++ 1.00**, or 1.01 plus EOB1's own startup
       and library code reassembled, accepting a residual risk of code-generation differences.
     * **TC++ 1.00 against EOB1: passes.** `C0L.OBJ` matches `EOB.EXE` and `INTRO.EXE` byte for byte and
       `C0S.OBJ` matches `START.EXE` (the IDE-only copy's `C0S.OBJ` differs from the complete set's). In `EOB.EXE`,
       87 large-model library modules match against 71 for 1.01, and every 1.01 match is among them. With
       **`-O`** (`-O -Z` the same; `-G` or no `-O` match fewer), the same probes as above are byte-identical except
       the `switch`, which does not count; that includes the long multiply-add, where 1.00 keeps the high word in
       `BX` as the game does. So 1.00 does generate different code from 1.01. EOB1 thus has its compiler and
       options for Route M.

## 6. Order and schedule (one person)

| Week | Work |
|---|---|
| 1 | WP3 installs, WP5 `gamedir.py`, WP6 API survey, WP10 hygiene check; WP7 format draft |
| 2 | WP8 harness up to the EOB1 main menu (steps 1–5) |
| 3 | WP8 EOB2, determinism, recorder and player; WP9 DOSBox-X configs and frame comparison; E1–E3 met |
| 4 (if Route M) | WP4 compiler images, `dosbuild.py`, fingerprint test (E6); buffer for harness issues |

Parallel and independent: the EOB3 track's tool preparation, i.e. the `INTERP.EXE` LE/LX loader notes and the AESOP
resource tools (`docs/data/eob3_res_parse.py`), which are already partly done.

## 7. Phase-specific risks

| Risk | Effect | Mitigation |
|---|---|---|
| A hidden source of non-determinism (an uninitialised memory read, a PIT latch read in a timing loop) | E2 fails | WP6 lists every time source; the harness fills all memory with a fixed pattern; diff traces between two runs to find the first divergence |
| DOSBox-X frame capture can't be lined up with harness frames | E3 hard to check | compare distinct-frame sequences, not timestamps; fall back to checkpoint frames (menu, first dungeon view) |
| Python + Unicorn too slow for long replays | slow tests | hook only INT/IN/OUT, not memory; read VGA memory only at retrace; if still slow, move the C 8086 core earlier |
| Borland tools misbehave in DOSBox-X | WP4 delayed | QEMU + FreeDOS path (the Betrayal at Krondor precedent) |
| Compilers not obtainable | Route M closed | Route T (translation + lifting) as planned in `90` Phase 3; Phase 2 is unaffected |
