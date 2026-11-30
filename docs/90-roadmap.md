# 90 — Implementation and development roadmap

Basis: `01` (sources/versions), `10` (AESOP), `11` (VOGONS AESOP thread), `20` (EOB1/EOB2 binaries), `40` (ASE),
`50` (EOB3), `60` (ASE3), `70` (Amiga), `80` (unified engine), `95` (prior art). Effort figures are judgement-based
ranges for one experienced reverse engineer working with AI assistance (PM = person-month). They are planning aids,
not commitments.

## 0. Goals and ground rules

Deliverables, in order of dependency:

1. **Recompilable sources** of the original programs — first rebuilt **byte-identical** from reassembled source
   (proof of a complete analysis), then as **human-readable C** that still rebuilds the original bytes where the
   original compilers are available (matching decompilation).
2. **Portable C** (C11 + SDL3) for all three engines, running natively on modern systems with replay parity.
3. **Native automap** (ASE / ASE3 functionality) inside the games, without DOSBox or process-memory reading.
4. **Unified engine**: one launcher/runtime for EOB1, EOB2 and EOB3, with shared platform, audio, video and automap.
5. Optional enhancements (switches). (The Amiga assets/versions were dropped by the owner, 2026-11-19.)

Rules: the original binaries are the oracle for every step. Nothing copyrighted enters version control (only hashes,
scripts and derived notes). Every milestone has a machine-checkable exit criterion. Every supported version is
identified by file hashes (`docs/data/file_hashes.tsv`).

**Licence: GPLv3, open source** (owner decision, 2026-11-03). The project's own files are `GPL-3.0-or-later`, the
same as ScummVM. Consequences are in §4 Phase 0 and §8.

## 1. Targets

| Game | Primary target (hash-identified) | Secondary targets | Approach |
|---|---|---|---|
| EOB1 | `EOB.EXE` v1.7 pristine (from `EYE.PAK`), `INTRO.EXE`, `START.EXE`, `CGA/EGA/MCGA/TGA.OVL` | GOG `EOB.EXE` (1-byte crack) | reassembly → matching decompilation → portable C |
| EOB2 | `START.EXE` v1.1 en-US (GOG), `SETUP.EXE`, `MGA.OVL`, `XGA.OVL` | — (no translations, no v1.0: owner decision 2026-11-05, §9 item 3) | same |
| EOB3 engine | `INTERP.EXE` + `AESOP.EXE` (AESOP/32, **source available**); `EYE.RES` (retail data converted by DAESOP 0.85) | reconstructed retail AESOP/16 `EYE.RES` (optional) | port the runtime; keep the bytecode as data |
| EOB3 helpers | `CHARGEN\CHGEN.EXE` | — | Westwood pipeline (EOB2 lineage) |
| EOB3 helpers | `CINE.EXE` (+ `XVA.DRV`, GFF), `CHARCOPY.EXE`, `SOUND.EXE`; `XFER.OBJ` inside `INTERP.EXE` | — | disassemble; CINE/CHARCOPY/XFER re-implemented natively; SOUND dropped |
| Automaps | ASE 1.10 (EOB1/EOB2), ASE3 0.12 (EOB3) | — | specification source (data locations, map rules, features) → native re-implementation; their code is neither needed nor licensed |

## 2. Starting position

Available (details and licences in `95`):

* This survey: extraction tools, version identification, structure maps, function-similarity data, AESOP analysis,
  automap analysis, Amiga material.
* **ScummVM** (GPLv3+) plays all major EOB1/EOB2 builds, imports original saves, has the INF interpreter and about 160
  per-variant game tables in `kyra.dat`, and has had an EOB automap since 2026.4.0. It is the best behavioural
  oracle, but it is a reimplementation, not a decompilation.
* **`nixheb/eob2-sources`** (created 2026-10-11, **no licence**, 99 C/H/ASM files, its build scripts not published)
  claims a byte-exact reconstruction of EOB2 `START.EXE` with Borland C++ 2.0. It is unverified, and the targeted
  version is unknown.
* **Thirdeye** (GPLv3, C++20/SDL3) reimplements AESOP; by its own account EOB3 is playable, while chargen and
  cut-scenes are incomplete.
* The AESOP compiler + manual (public domain by John Miles' statement), the AESOP/32 runtime source (SSI-specific
  parts not covered), DAESOP (public domain), and the IDA SDK DOS/overlay loader source (MIT).
* Matching-decompilation precedents with original Borland tools: Keen 1–3 (Turbo C++ **1.00**), Betrayal at Krondor
  (BC++ under QEMU), ReC98.

Gaps: no EOB1 decompilation exists; Ghidra cannot load FBOV overlays (issue #5543); there is no 16-bit Hex-Rays
decompiler; Spice86-style tools cannot run the 32-bit `INTERP.EXE`, and their address-keyed overrides clash with
moving overlays.

## 3. Repository layout (created in Phase 0)

```
eob/
  _references/  _extracted/        user-supplied originals and extraction output   (never committed)
  docs/                            this survey and later design notes
  tools/survey/                    survey scripts (exist)
  tools/re/                        Ghidra loaders/scripts, symbol import/export, function matcher
  tools/build/                     asm emitter, MZ/FBOV linker, DOSBox-X/QEMU build drivers for the original compilers
  src/platform/                    SDL3 platform layer, OPL, mixer, VFS, tick scheduler, HLE (DOS/BIOS/ports)
  src/aesop/                       AESOP VM (written from the public-domain manual)
  src/inspector/  src/automap/  src/frontend/
  tests/                           replay scripts, golden hashes, unit tests (no game data)
  derived/                         code derived from the game binaries; NOT under the project licence
    re/<program>/                  exported analysis DB: symbols.csv, types.h, comments, coverage maps
    asm/<program>/                 generated reassembly sources (byte-identical build)
    dec/<game>/<program>/          matching-decompilation C (dual-target: original compiler + modern compilers)
    cores/                         Westwood core (shared + EOB1/EOB2/chargen modules), CINE player, XFER
```

Licences: own files carry `SPDX-License-Identifier: GPL-3.0-or-later`; tools that import Unicorn use
`GPL-2.0-or-later` so they stay compatible with Unicorn's GPL-2.0. `derived/` can move to its own repository later.

## 4. Phases

### Phase 0 — Foundation (0.5–1 PM)

Working detail (work packages, exit criteria, harness design, replay format v1): [`91-phase0.md`](91-phase0.md).

* **Licence: GPLv3 (decided).** Add the GPLv3 `LICENSE` and SPDX headers (`GPL-3.0-or-later`) when the repository is
  created. Consequences:
  * **ScummVM** (GPLv3+) and **Thirdeye** (GPL-3.0) code may be reused, with their notices kept. Use them for
    non-core parts: audio drivers, format decoders, the GFF reader, automap ideas. Thirdeye parts derived from the
    SSI-specific AESOP runtime code (`EYE.C`, `XFER`) inherit its unclear provenance.
  * Dependencies must be GPLv3-compatible. SDL3 (zlib), Nuked-OPL3 (LGPL-2.1), Munt and WildMIDI (LGPL), ymfm
    (BSD-3), Opal (public domain), capstone (BSD) and the MIT IDA SDK loader code are fine. **Unicorn is GPL-2.0**, so
    it may only be used in standalone test tools, never linked into the engine. If the oracle should ship inside the
    engine as a debug mode, write our own 8086 core instead.
  * **GPLv3 covers only the project's own work.** Reassembled and decompiled game code (`derived/`: asm, dec, the Westwood
    cores, CINE/CHGEN) is derived from the rights holders' binaries, and the project cannot license it. Keep it in a
    separate repository or folder tree from the clearly original parts (platform layer, tools, inspector, automap,
    front-end, the AESOP VM written from the public-domain manual). That way the original parts stay publishable
    whatever is decided about the derived code. Publishing the derived code is a separate, later decision.
  * Unlicensed (`nixheb/eob2-sources`) and closed material (ASE/ASE3, CFou!'s AGA builds) stay unusable until their
    authors grant permission. Game data, SSI clue-book texts and extracted game tables are never committed.
* **Contacts**: nixheb (licence + build scripts for `eob2-sources`); Joonas Hirvonen (ASE/ASE3 tables, permission for
  UX reuse); VOGONS / mirekluza (MHT archive of the deleted original AESOP thread, `11`); the owner of the encrypted
  Amiga source archives (password, `70`).
* **Toolchain.** Already installed: Ghidra 12.2 + JDK 25, Visual Studio 2026 Professional (MSVC, CMake, Ninja), LLVM
  clang, Python 3.14 with capstone 5.0.7 and unicorn 2.1.4, 7-Zip, DOSBox Pure. To add: DOSBox-X (debugger,
  logging), QEMU + FreeDOS (Borland's protected-mode tools fail in DOSBox), JWasm or UASM (MASM syntax, OMF), Open
  Watcom 2, SDL3, an OPL emulator (Nuked-OPL3 LGPL, or ymfm BSD-3 / Opal public domain for a permissive licence),
  optionally Munt (MT-32).
* **Original compilers** (proprietary, abandonware only; to be obtained legally by the project owner): Turbo C++
  **1.00** for EOB1 (1.01 generates different code), Borland C++ 2.0 for EOB2, Borland C++ 3.1 for CHGEN (`94` §6), and optionally Watcom C/386 9.x
  for the `INTERP.EXE` oracle relink. Builds run scripted in DOSBox-X/QEMU with a pinned DOS date (TLINK writes it
  into overlay data).
* **Reference environment**: DOSBox-X configurations per game/version; a **replay format** (tick-stamped key/mouse
  events + initial RNG/tick state) with a recorder.
* **Oracle harness**: run the original 16-bit programs in our own emulator (Unicorn core + the same HLE layer the
  native build will use: INT 21h subset, INT 33h, INT 10h, VGA DAC/sequencer, PIT/PIC, keyboard port 60h, OPL 388h).
  Validate it once against DOSBox-X (frame hashes). Afterwards original and port share one HLE and can run in
  lockstep. The harness is also an early in-process host for automap prototypes.

Exit: EOB1 and EOB2 boot to the main menu inside the oracle harness, and a recorded replay reproduces identical frame
hashes twice in a row.

### Phase 1 — Analysis database (1–1.5 PM, Westwood programs)

Working detail (exit criteria, work packages, design decisions, status): [`94-phase1.md`](94-phase1.md). Started
2026-11-03. The database is text under `derived/re/`, built by Python tools; Ghidra is a view on it rather than
the source of truth (`94` §4).

* **FBOV-aware loader for Ghidra**, modelled on the MIT-licensed IDA SDK overlay loader (`dos_ovr.cpp`) and our
  `bovl_map.py`: resident segments at their link segments, each overlay mapped at its stub segment, `INT 3Fh` stub
  entries resolved, MZ and overlay fixups applied, DGROUP marked.
* Library recognition: Borland C0/RTL for TC++ 1.00 and BC++ 2.0 large model (signatures from the original libraries
  once obtained, otherwise by cross-matching the four Borland programs).
* Symbol propagation EOB1 ↔ EOB2 ↔ CHGEN ↔ INTRO (`funcmatch.py`-style, `20` §7).
* Seed knowledge: the ASE data locations, mapped from "offset from party names" to DGROUP variables (`40`); ScummVM
  names, structures, INF opcode semantics and `kyra.dat` tables (to locate the corresponding DGROUP tables).
* Recover all indirect control flow: driver/callback slot tables (`20` §4), switch tables, function-pointer tables;
  resolve leftovers by tracing in the oracle harness.
* Coverage map: every byte classified as code, data or padding; runtime coverage from replays.

Exit: the static CFG reaches 100 % of code bytes for `EOB.EXE`, `START.EXE` (EOB2), `INTRO.EXE`, `CHGEN.EXE` and the
drivers, and every address executed in the replays lies inside a known function.

### Phase 2 — Byte-identical rebuild: the "recompile" milestone (1.5–3 PM)

Working detail (exit criteria Y1–Y6, design, work packages, owner decisions): [`96-phase2.md`](96-phase2.md).
Planned 2026-11-05; started the same day. **Exit criteria met 2026-11-06**: all twelve programs byte-identical from
generated source (Y1, Y2), shiftable (Y3: padded builds pass the 15 replays), the GOG variant (Y5) and the library
modules from the original objects (Y6); Y4 as best effort, its residue in the Phase 3 work list.

* Emit per-segment assembler sources from the database (labels for every relocated segment word and every proven
  offset; remaining immediates kept literal and flagged).
* Assemble with JWasm/UASM to OMF and link with a **custom MZ/FBOV linker** (Python) that recreates the header,
  relocation-table order, segment order, overlay stubs, the FBOV table and the overlay fixup lists.
* Variants by switch: EOB1 pristine vs GOG crack (EOB2's GOG release is the base target).
* Then make it **shiftable**: classify the remaining literals (offset vs constant), insert padding into every
  segment, and replay. State must stay identical.

Exit: the SHA-1 of every rebuilt file equals the original (EOB1 `EOB/INTRO/START.EXE` + 4 drivers; EOB2
`START/SETUP.EXE` + 2 drivers; EOB3 `CHGEN.EXE`), and padded builds pass the replays.

### Phase 3 — Readable C (decision gate after Phase 2)

Working detail (exit criteria Z1–Z7, design, work packages, the gate's owner decisions G1–G6):
[`97-phase3.md`](97-phase3.md). Planned 2026-11-07; the owner took the recommended answers to G1–G6 and started
the phase the same day. Pilot done the same day: EOB1 `START.EXE` and EOB2 `SETUP.EXE` are built from C, identical
(`97` §6). **Exit criteria met 2026-11-09** (`97` §6, exit check): all 246 game modules accounted for, 1,688 of
2,875 functions in C (the rest assembler by origin, chiefly the drivers and Westwood's assembler, or listed residue);
every program identical from its C and still shiftable; Phase 4's input per module in `data/phase4_handoff.tsv`.

**Route M — matching decompilation (recommended main line).** Replace assembly module by module with C that the
original compiler (TC++ 1.00 for EOB1, BC++ 2.0 for EOB2, BC++ 3.1 for CHGEN) turns into the identical bytes; functions that resist
matching stay in assembly for now. The hash proves correctness, which is the strongest form of "decompiled".
Known traps (`95`): the exact compiler point release, BSS order set by a symbol-name hash (handled with probe
variables), register-variable and loop-shape quirks, the TLINK overlay timestamp, and the FBOV layout.
Write the C **dual-target** from the start: fixed-width typedefs, macros for `far`/`near`/`huge`, port I/O and
interrupts. The same file then compiles with the original compiler (matching build) and with modern compilers
against the platform layer (Phase 4).
Effort: EOB1 4–7 PM, EOB2 3–6 PM (1–2 PM if `nixheb/eob2-sources` becomes usable), CHGEN 0.5–1 PM.

**Route T — translation and lifting (fallback).** Translate the proven CFG mechanically into C over an explicit
CPU/flags state and a 1 MB memory image with HLE calls, then lift function by function into typed C, checked by the
oracle. This gives a native build sooner (2.5–4 PM), but readable C needs another 6–9 PM and carries no byte-level
proof. Use it if the original compilers cannot be obtained, or for code that resists matching.

Exit (Route M): every module is C, or has a documented asm residue, and the full build still hashes to the original.

### Phase 4 — Portable native build of EOB1/EOB2 (2.5–4.5 PM)

Working detail: [`98-phase4.md`](98-phase4.md). Started 2026-11-09. **Exit criteria met 2026-11-13** (`98`
§6): EOB1 and EOB2 build natively on Windows and Linux from the unchanged Phase 3 C, and 13 replays from the intros
to the endings reproduce the oracle's game-state digest at every sync event, its OPL stream and frames on both;
saves are byte-identical to the original's; the owner played both games in the SDL3 window (N8).

* SDL3 platform layer (shared with EOB3): 320×200 indexed framebuffer + palette, events → scan codes/mouse,
  deterministic tick scheduler, OPL audio, case-insensitive VFS.
* Compile the dual-target C natively. Replace the overlay manager, DOS/BIOS/port access and driver `.OVL` blitters
  with platform calls. Fix 16-bit `int`/promotion assumptions, and serialise saves explicitly (byte-compatible).
* Remove the remaining asm residue (translate it, Route T-style, or rewrite it).

Exit: EOB1 and EOB2 run natively on Windows and Linux (macOS optional) from intro to ending under replay, with
game-state digests equal to the oracle at every tick; original saves load, and port saves load in DOS.

### Phase 5 — EOB3 / AESOP track (parallel from Phase 0; 4.5–7.5 PM)

Working detail: [`99-phase5.md`](99-phase5.md). Planned and started 2026-11-13 on the owner's go-ahead.
Done in Phase 5 (`99` §6): a 32-bit oracle for GOG's `INTERP.EXE` instead of DOSBox-X traces (step 1); the VM, the
natives and the SDL3 back ends (steps 3 and 4: the native VM checked against the oracle's on every replay); the native
cut-scene player, checked frame by frame against `CINE.EXE` in the 16-bit oracle (step 5); CHGEN and the EOB2 import in
the one process (step 6). Its exit is on Windows; Linux and macOS are Phase 10 (owner, 2026-11-13).

1. **Reference traces**: run GOG EOB3 in DOSBox-X (DOSBox 0.73-style audio behaviour avoids the known popping) and
   record VM-level traces (message dispatch, variable writes, resource loads) for the replays.
2. **Optional oracle relink** of `INTERP.EXE` (Watcom 9.x + the 1993 VFX/AIL code carved from `INTERP.EXE`; `10`). The
   2007 `ARUN.EXE` is not a valid oracle (`11`).
3. **Port the runtime to portable C**, per `10`: a VM with a 32-bit virtual address arena and handle tables (the
   bytecode carries raw 32-bit pointers), a moving resource cache, an event system, and SDL3 back ends replacing VFX
   (graphics, windows, fonts, shapes), AIL (XMIDI via OPL emulation; MT-32/GM optional; digital SFX) and the MOD32
   mixer. Re-implement the SSI-specific natives (`EYE.C`, the 5 `XFER` functions) rather than copying them.
4. **Validation**: VM trace equality against the reference; saves interchangeable with the DOS version.
5. **CINE**: disassemble `CINE.EXE`/`XVA.DRV`, document GFF (Thirdeye's reader is a format reference) and write a
   native player, validated frame by frame against DOSBox captures.
6. **CHGEN** from the Westwood core with the EOB3 rules and the `CREATE.SAV` writer (EOB2 save layout); **CHARCOPY**
   becomes "import EOB2 party" (the transfer file is an EOB2 save). `launch()` becomes an in-process call.
7. Decompile `EYE.RES` with DAESOP for documentation (launch points, level objects for the inspector). The
   copy-protection check and GOG's one-byte crack are already located (`10` §4.3). The retail AESOP/16 `EYE.RES`
   can already be rebuilt from the embedded originals (`eob3_res_parse.py --reconstruct`); verifying it against a
   real retail install remains open: the project has no retail EOB3 copy (the images once labelled "EOB3" in
   `_extracted/eob3/floppy_d1`-`d3` are EOB2 1.0, `01`), so it waits for one (looked at again 2026-11-28).

Exit: EOB3 playable natively from start to finish; saves interchangeable with the DOS version; cut-scenes and
character creation run inside the same process.

### Phase 6 — Inspector and native automap (1.5–2.5 PM)

Working detail: [`9a-phase6.md`](9a-phase6.md). Planned and started 2026-11-13 on the owner's go-ahead.

* Implement the inspector interface (`80` §3): for EOB1/EOB2 over the recovered DGROUP variables (first on the oracle
  harness memory, later on the native cores); for EOB3 over the named AESOP variables (`dungeon.lvlmap`,
  `kernel.party_*`, `dungeon.lvlobj`, `entities`; `60`).
* Re-implement the ASE/ASE3 feature set: live map with exact per-face symbols (doors, buttons, illusionary walls)
  from the engine's own wall tables instead of ASE's hand-made `Blocks.dat`; exploration tracking (party cell +
  neighbours) stored next to the save; notes; peek; layers (monsters, items, notes); level selection; export. Cheats
  (teleport, identify, editors) are optional and go through game logic rather than raw writes.
* Do not ship SSI clue-book texts or ASE's curated data; use our own tables.
* **Textured automap** (owner, 2026-11-13; withdrawn by the owner on 2026-11-14): an optional map style drawn with
  the game's own textures. Built in M8c, then removed: the plain symbol map is the only style.

Exit: automap feature parity with ASE/ASE3 for all three games, with no external process access.

Done in Phase 6 (`9a` §6, 2026-11-14): the inspector `src/inspect/` over the program libraries' state table (EOB1,
EOB2) and the VM's export names (EOB3), checked against the oracle's views on every replay (M8a); exact level models
from the game's own tables for every level of the three games (M8b); the automap `src/automap/` in all three hosts
(Tab), with exploration kept in sidecars per save slot, layers, notes, peek, zoom, the level browser, PNG export, the
side panel, and debug tools behind `automap_debug=1` that mark the saves made after
them (M8c). The suites run unchanged with the automap in use (`tests/run.py --port --automap`). The owner's manual test A8 (`9a` §6.1) was closed by the
owner on 2026-11-28. Not done: the optional ASE/ASE3 progress import, inventory editing, a teleport across
levels.

### Phase 7 — Unified engine and front-end (2–4 PM)

* One executable/launcher: game and version detection by hashes (English only: no translations), settings
  (replacing `START`, `SETUP`, `SOUND`), save manager, party-transfer wizard EOB1 → EOB2 → EOB3.
* Converge EOB1/EOB2 into the shared Westwood core where replays prove equivalence (`80` §4).

Exit: one binary runs all supported versions, and all replays of all games pass.

Done in Phase 7 (`9b` §6, 2026-11-19): `eob` (`eob.exe`) runs EOB1, EOB2 and EOB3, started alone it opens the
launcher (the games found and identified by their files' hashes, settings in `eob.ini`, saves, the party transfer);
the modules EOB1 and EOB2 share are kept once in `derived/dec/ww/` and `derived/port/ww/`; all programs identical,
all replays pass with the one binary. The owner's manual test (U8) was closed by the owner on 2026-11-28.

### Phase 8 — Enhancements (1–3 PM, open-ended)

Bug-fix switches: the EOB1 Unofficial Patch's fixes as optional game rules and features chosen at the start of a
game (owner decision 2026-11-05; the patched binary itself is not a target), AESOP source bugs such as the `launch()` argument check, the AESOP
audio/mouse defects reported on VOGONS), scaling/filters, key remapping, quick-save, optional authentic
CGA/EGA/Tandy render paths, MT-32/GM music, accessibility options. Owner requirement (2026-11-12): the game starts
in VGA with AdLib and the mouse, without START's questions (done in Phase 4: `src/platform/host/main.c`). The
graphics mode (VGA, EGA or CGA, the original's own render paths) is a game option: the player picks any of them, and
a change takes effect when the game is restarted. There is no live switch while the game runs (owner, 2026-11-19;
this replaces the 2026-11-12 keyboard shortcut).

Done in Phase 8 (`9c` §6, 2026-11-19): the EOB1 Unofficial Patch's parts as game rules (`levels`, `items`, `npcs`,
`spellnames`); the original EGA, CGA and Tandy drivers (EOB1) and EGA (EOB2) in C, chosen in the launcher and
applied at the next start, their replays equal in the port suite; scale modes and filters; key remapping; quick-save
(F12); MIDI music for EOB3 (MT-32 and General MIDI); speed, no flash, high contrast. All suites pass. The owner's test
(E9) was closed by the owner on 2026-11-28 (as Q9, A8 and U8: problems met in play are reported as they come).

### Phase 9 — Amiga (dropped 2026-11-19)

Dropped by the owner on 2026-11-19: no Amiga asset packs or versions. The Amiga material (`70`) stays as research
only. The number is kept so that Phase 10 keeps its name.

### Phase 10 — Linux and macOS ports (owner decision 2026-11-13)

The ports to Linux and macOS are a phase of their own, after the others: macOS first, Linux last. Phase 4 already
checked EOB1 and EOB2 on Linux in the pinned Debian VM (`98` N7); Phase 10 brings every game, the inspector and the
automap, and the unified front end to macOS (the SDL3 platform layer, a clang build, the replay checks against the
oracle's records, packaging), then to Linux (`tools/vm/port_vm.py` with EOB3's checks, prepared in Phase 5).

Exit: on macOS and on Linux, every game builds, all replays pass the checks that hold on Windows, and the owner plays
each.

Plan and status: [`9d-phase10.md`](9d-phase10.md). Status 2026-11-28: Linux x86-64 and ARM64 met (X1–X4, X6–X8
for Linux, packages built); macOS code written but not yet built or run, waiting for a Mac (X5).

## 5. Milestones and critical path

| # | Milestone | Depends on | Effort (one person) |
|---|---|---|---|
| M0 | Toolchain, compilers, oracle harness, replay format | — | 0.5–1 PM |
| M1 | Complete analysis DB (Westwood programs) | M0 | 1–1.5 PM |
| M2 | **Byte-identical + shiftable rebuild** of all Westwood programs | M1 | 1.5–3 PM |
| M3 | EOB1 matching decompilation (hash-identical) | M2 | 4–7 PM |
| M4 | EOB2 + CHGEN matching decompilation | M2 (parallel to M3, or after it) | 3.5–7 PM |
| M5 | Portable native EOB1 + EOB2 (SDL3), replay parity | M3, M4 | 2.5–4.5 PM |
| M6 | Native AESOP core runs EOB3 (VM trace parity, compatible saves) | M0 | 3–5 PM (parallel track) |
| M7 | Native CINE + CHGEN + XFER: EOB3 complete natively | M6, M4 | 1.5–2.5 PM |
| M8 | Automap in all three games | M5, M6 (prototype on the oracle harness earlier) | 1.5–2.5 PM |
| M9 | Unified engine + front-end | M5, M7, M8 | 2–4 PM |
| M10 | Enhancements (Amiga dropped 2026-11-19) | M9 | open |

Critical path: M0 → M1 → M2 → M3/M4 → M5 → M9. The EOB3 track (M6–M7) and the automap prototype run in parallel.
Rough total to M9 for one person: **≈ 21–38 person-months**. With two people (Westwood track / AESOP + automap track)
the calendar time is roughly 12–20 months. A usable `nixheb/eob2-sources` would save 2–4 PM. With GPLv3 decided,
reusing ScummVM/Thirdeye parts (AdLib/XMIDI playback, decoders, GFF reader) should save roughly another 2–4 PM, mostly
in Phases 4–6.

## 6. Testing and verification strategy

* **Hash gates**: the byte-identical rebuilds (M2) and the matching decompilations (M3/M4) are checked by SHA-1 in CI.
* **Replays**: tick-stamped input recordings covering the intro, character creation, each level's key events,
  combat, spells, resting, save/load, party import and the ending. Compared per tick: game-state digest, frame hash,
  OPL register log; for EOB3, VM traces.
* **Function oracle**: run original functions in the Unicorn harness with recorded and fuzzed inputs, and compare
  outputs and memory side effects with the C version (essential for Route T and for the Phase 4 port).
* **Save compatibility**: original saves load in the port and vice versa, including the transfer chain
  EOB1 → EOB2 → EOB3 (save sizes EOB1 33,101 B, EOB2 46,891 B; the EOB3 import reads an EOB2 save).
* **Cross-checks**: ScummVM behaviour for EOB1/EOB2 where our oracle is ambiguous; Thirdeye for EOB3 formats.

## 7. Key technical decisions (recommendations)

| Decision | Recommendation | Why |
|---|---|---|
| Disassembler/DB | Ghidra 12.2 (installed) + own FBOV loader modelled on the MIT IDA SDK loader | scriptable, free; Ghidra lacks FBOV support |
| Reassembler | JWasm/UASM (MASM syntax, OMF) + custom MZ/FBOV linker | Borland-compatible syntax; the linker must reproduce FBOV anyway |
| Readable C route | Route M (matching decompilation, dual-target C); Route T as fallback | hash-proven equivalence; proven on comparable Borland games |
| Original compilers | TC++ 1.00, BC++ 2.0 (and Watcom 9.x for the EOB3 oracle) in scripted DOSBox-X/QEMU | exact code generation is version-specific |
| EOB3 | port the AESOP/32 runtime source; run the unmodified GOG `EYE.RES`; re-implement SSI-specific natives | source exists; scripts stay data; avoids SSI-owned code |
| Platform | C11 + SDL3, CMake | portable; VS/clang/gcc |
| Audio | Nuked-OPL3 (LGPL-2.1) for OPL2; XMIDI playback reused from ScummVM's Miles driver or WildMIDI, with AIL2 source as reference; Munt optional | GPLv3-compatible; reuse is allowed |
| Oracle CPU core | Unicorn in standalone test tools only, or an own 8086 core | Unicorn is GPL-2.0, which cannot be combined with GPLv3 code in one binary |
| Automap | in-engine inspector + overlay; exploration kept in a side file | engines keep no visited flags *(inferred)* |
| ScummVM / Thirdeye | reuse allowed (GPLv3) for non-core parts; keep the decompiled cores faithful to the originals | licence decided; the decompilation stays the oracle-checked source of truth |

## 8. Risks and mitigations

| Risk | Impact | Mitigation |
|---|---|---|
| Original compilers unobtainable (TC++ 1.00, BC++ 2.0) | Route M blocked | Route T; the reassembly (M2) does not depend on them |
| Offset-vs-constant ambiguity blocks the shiftable build | delays M2 | byte-identical first; padding tests per segment; data-flow + runtime traces |
| Hidden code paths (copy protection, rare events) not covered by replays | latent bugs | 100 % static coverage requirement in M1; targeted replays from saves |
| Timing-dependent behaviour (PIT, retrace waits) | replay divergence | deterministic tick scheduler; HLE models retrace as tick phases |
| 16-bit integer semantics lost in the port | subtle gameplay differences | fixed-width types; function oracle; replays |
| AESOP binary-only libraries (VFX/AIL) and raw 32-bit pointers in bytecode | EOB3 port gaps/crashes | re-implement from observed behaviour; 32-bit address arena |
| GFF/XVA formats undocumented | CINE delay | disassembly of CINE + Thirdeye's reader as reference + frame captures |
| Licensing: decompiled/reassembled game code is derived from copyrighted binaries (GPLv3 cannot cover it); SSI-owned AESOP runtime parts; unlicensed nixheb code | public release challenged or blocked | GPLv3 for original work only; keep derived code in a separate tree/repository and decide its publication separately; re-implement SSI-specific natives; never ship game data or ASE/SSI hint texts |
| Scope creep (enhancements) | delays the core | enhancements only after M9, all behind switches |

## 9. Decisions needed from the project owner

1. ~~Licence and distribution model~~ — **decided 2026-11-03: GPLv3 open source.** The decompilation-derived code
   (Phase 0, §8): **decided 2026-11-28: not published.** The public repository holds everything but `derived/`
   (written by `tools/public_tree.py`); `derived/` and the games' files stay in the private development
   repository; the binaries are published as release packages.
2. ~~Whether to obtain the original compilers (TC++ 1.00, BC++ 2.0, optionally Watcom 9.x), i.e. Route M or
   Route T~~ — **decided 2026-11-03: Route M.** Both compilers are owner-supplied, pinned in `tools/toolchain.lock`
   and pass the fingerprint test (`91` §5 item 6): Turbo C++ 1.00 with `-O` for EOB1, Borland C++ 2.0 with
   `-O -G` for EOB2. Route T stays the fallback for code that cannot be matched. This meets Phase 0 exit
   criterion E6 (`91` §2).
3. Supported versions beyond the primary targets (retail AESOP/16 data; the retail 1.0 floppies, analysed 2026-11-28, confirm the
   reconstructed 1.1 `EYE.RES` except for 12 resources changed in 1.1, `10` §4.3; the owner's 1995 compilation CD's
   retail 1.1 `EYE.RES` equals it byte for byte, `01` §7. The port plays the CD's EOB2 1.1 and its retail AESOP/16
   EOB3 1.1 since 2026-11-28, `10` §4.3a; the 1.0 floppies are not supported). **Dungeon Hack: decided 2026-11-28, out of scope** for this
   project (owner). **Decided
   2026-11-05 for EOB1/EOB2:** EOB1 GOG (crack as a switch) and EOB2 GOG English 1.1; no translations (EOB2 de/es
   are out) and no EOB2 v1.0; the EOB1 Unofficial Patch becomes optional game rules (Phase 8) (`96` §8).
4. ~~Target platforms~~ — **decided 2026-11-13: Windows, macOS and Linux** (Phase 10, `9d`). No others are planned.
5. Contact authors: nixheb (EOB2 sources), Joonas Hirvonen (ASE/ASE3), VOGONS staff (MHT archive of the original thread).
6. ~~The password for the two encrypted Amiga source archives (`70`)~~ — **moot 2026-11-19: Phase 9 (Amiga) dropped.**
7. **New (2026-11-03, `94` §6):** EOB3 `CHGEN.EXE` was not built with Borland C++ 2.0. **Identified 2026-11-04:
   Borland C++ 3.1** (C0 and 87 library modules match; the owner supplied the 3.0 and 3.1 sets). Installed the
   same day with the set's own `INSTALL.EXE` in headless DOSBox-X (owner's decision); BCC 3.1 and TLINK 5.1 build
   there, and TLINK 5.1 reproduces CHGEN's far-to-near call rewrite. **Resolved.** CHGEN's decompilation still
   comes after EOB1/EOB2.
