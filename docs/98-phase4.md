# Phase 4 — Portable native build of EOB1 and EOB2: detailed plan

Phase 4 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget from `90`: **2.5–4.5 person-months**. Input: the
matching C of Phase 3 ([`97-phase3.md`](97-phase3.md), exit criteria met 2026-11-09) and its hand-off list
`docs/data/phase4_handoff.tsv`. Planned and started 2026-11-09 on the owner's go-ahead ("start phase 4 and do not
stop until it is fully completed"); the choices of §8 were taken as recommended and can be revised by the owner.

## 1. What this phase delivers

EOB1 (GOG/CD 1.7) and EOB2 (GOG English 1.1) as native programs for Windows and Linux, compiled from the same C
files that Phase 3 proved byte-identical under the original compilers, plus C for everything that is still assembler
there, on an SDL3 platform layer. Two properties make the port trustworthy rather than merely playable:

1. **The game's C is not edited for the port.** The native build compiles `derived/dec/` as it is (the hash gate of
   Phase 3 stays green), through a generated translation that gives every integer expression the result Borland's
   16-bit compiler gives it (§4.2). What the C needs from DOS, the BIOS and the hardware, the platform layer
   provides, modelled on the oracle's HLE machine (`93`).
2. **The port is checked against the original, step by step.** Under a replay, the native program receives the
   oracle's interrupt schedule and must reproduce the original's game-state digests, OPL stream and frames (§4.6).

## 2. Targets

| Program | Native form | C | Assembler to port (Phase 3 residue and asm-origin modules) |
|---|---|---|---|
| EOB1 `START.EXE` | library `eob1_start` | 1 module | `probes` (BIOS/port probes) |
| EOB1 `INTRO.EXE` | library `eob1_intro` | 18 modules (common shared with EOB) | `code` (sound, timer), 15 small library modules, `decodeImage`'s residue |
| EOB1 `EOB.EXE` | library `eob1_eob` | 44 modules | `code`, `seg21` (3D view helpers), `seg22/23` (Tandy), `seg36/40/45–47` (mouse, keyboard), `seg52` (decoders) and 10 small ones; 4 residue functions |
| EOB1 `MCGA.OVL` | C driver `eob1/mcga` | — | the driver's 40 slot functions |
| EOB2 `START.EXE` | library `eob2_start` | 66 modules | as EOB1 (`code`, `seg21`, `seg24`, `seg60–72`), `ovrcode` (dropped: no overlays natively) |
| EOB2 `MGA.OVL` | C driver `eob2/mga` | — | the driver's slot functions |
| EOB2 `SETUP.EXE` | optional | 1 module | `bios` |

Not targets: CGA/EGA/Tandy and EOB2's XGA drivers, the PC speaker and Tandy sound paths (`90` Phase 8 keeps optional
authentic render paths), `CHGEN.EXE` (Phase 5), translations (`96` D2).

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| N1 | **Native build**: each target program builds from `derived/dec/` (unchanged), `derived/port/` and `src/platform/` with clang on Windows and with gcc or clang on Linux; no assembler; Phase 3's hash gate still passes | `tools/port/build.py`; suite `port` in `tests/run.py`; `build.py --dec --check` |
| N2 | **No residue**: every asm-origin module and residue function of the target programs has a C version in `derived/port/` or is replaced by a platform service (C0, the run-time library, the overlay manager), listed with its replacement | `docs/data/phase4_port.tsv`, `tools/port/status.py` |
| N3 | **16-bit semantics**: the game's C reaches the host compiler only through `tools/port/lower16.py`; its unit tests run probe expressions through TC++ 1.00 / BC++ 2.0 in DOSBox-X and natively and require equal results | `tests/unit/test_port.py` |
| N4 | **Replay parity**: for every EOB1/EOB2 replay of the suite, the native program, given the oracle's interrupt schedule (§4.6), produces the oracle's game-state digest at every tick, the same OPL stream, and the same frame at every mark | `tools/port/check.py`; suite `port` |
| N5 | **Intro to ending**: the replay set covers each game from the intro through character generation, play, camp, combat, saving and loading, to the ending sequence (from a prepared save); N4 holds for all of them | `tests/replays/`, suite `port` |
| N6 | **Saves**: a save written by the original loads in the native program and plays on with equal digests; a save written by the native program loads in the original (oracle) and plays on with equal digests | replays `*-saveload`, suite `port` |
| N7 | **Windows and Linux**: N4–N6 hold on Windows (this machine) and on Linux (the pinned Debian VM, `tools/vm/`) | `tools/vm/port_vm.py` |
| N8 | **Playable**: an interactive mode with an SDL3 window (scaled 320×200, aspect-correct), keyboard and mouse, AdLib music and effects through Nuked-OPL3, at the original's speed; a headless mode for tests | manual smoke test recorded in §6; headless runs in the suite |

macOS is optional (`90`); the code keeps to C11 and SDL3 so that it can follow.

## 4. Design decisions

### 4.1 Memory: native pointers over a real-mode arena

The game's C uses host pointers for everything it names (globals, literals, functions). But it also keeps memory as
16-bit **segment numbers** (`pageSegments[]`, `FP_SEG(memAlloc(...))`), normalises far pointers (`memory.c`), and
addresses video memory and the BIOS data area by number (`DT_FP`). The platform therefore keeps a **real-mode arena**,
one contiguous block of 1 MB + 64 KB that stands for the PC's address space: the far heap (Borland's `farmalloc`,
`malloc` in the large model), video memory at A000:0000, the BIOS data area at 0040:0000. In host mode `MK_FP`,
`FP_SEG`, `FP_OFF` and `DT_FP` work on arena addresses (`dt_mk_fp`, `dt_fp_seg`, `dt_fp_off`), so segment arithmetic
behaves as on the PC. The heap is a first-fit allocator with Borland's paragraph rounding; it allocates like the
original's far heap so that a block's segment can be compared with the oracle's while debugging, but nothing depends
on equal addresses. Globals stay native C objects; `FP_SEG` of a pointer outside the arena is a fatal error with the
call site, and each such use is fixed by a `dt.h` macro (expected to be rare).

### 4.2 16-bit integers: the lowering pass

In host mode the C would see 32-bit `int`. A generated copy of each C file (never committed, `build/port/src/`)
fixes this in two passes, `tools/port/lower16.py`:

1. **Types** (tokens): `int` → `short`, `unsigned`/`unsigned int` → `unsigned short`, `long` → `int`, `unsigned long`
   → `unsigned int`. Storage then has the original's sizes (`sizeof(int)` is 2, arrays of `int` overlay file data as
   before) on every host (LP64 Linux included).
2. **Expressions** (clang's JSON AST of the type-rewritten file): each expression gets its *Borland type* by C's
   rules with 16-bit `int` (literals typed by value and radix: `0xFFFF` is `unsigned`, `40000` is `long`; `unsigned
   short` operands make the operation `unsigned`). Every operator whose Borland type is 16-bit is narrowed to it
   (`(int16_t)(...)`, `(uint16_t)(...)`); comparisons, `/`, `%` and `>>` get both operands converted to the Borland
   common type first. Host arithmetic is two's complement (`-fwrapv`), and 32-bit Borland types are the host's
   `int`/`unsigned int` with identical rules. The result is the original's value for every expression, not only for
   the paths the replays run.

`char` is signed (`-fsigned-char`), structs are byte-packed (`#pragma pack(1)` in host mode, Borland's `-a-`).
Records with pointer fields are larger natively; saves serialise them explicitly (§4.7).

The Borland run-time library's names (`open`, `read`, `memset`, `sprintf` ...) are renamed `bc_*` by `dt.h` in host
mode, so the game's own declarations bind to the platform's Borland-compatible versions (with 16-bit sizes and
Borland's `printf` conventions), never to the host C library.

### 4.3 The platform layer (`src/platform/`, GPL-3.0-or-later)

A small PC modelled on the oracle's HLE machine (`93`), in C:

* **ports**: PIC, PIT (divisor sets the tick rate), keyboard controller, VGA DAC and status (3DAh), OPL2 (to
  Nuked-OPL3 and to the OPL hash of `92` §5);
* **interrupts**: `getvect`/`setvect` keep the game's handlers (C functions), `int86`/`geninterrupt` reach HLE BIOS
  (10h, 11h, 12h, 16h, 1Ah, 33h) and DOS (21h) services; `disable`/`enable` keep IF;
* **the scheduler** (§4.6): virtual ticks and their IRQs, keyboard IRQ1, the mouse driver's user callback;
* **DOS files** through a case-insensitive VFS over the game directory with a writable overlay (as the oracle);
* **the run-time library**: the Borland functions of `src/dualtarget/host/` (files, heap, strings, `printf` family,
  `exit`/`atexit`, `exec`), in `src/platform/rtl/`;
* **front ends**: SDL3 (window, palette conversion, scaling, events to scan codes and mouse, audio), and headless.

### 4.4 Assembler to C: `derived/port/`

Each asm-origin module and residue function of the target programs gets a C version, derived from the binary like
`derived/dec/` (outside the GPL, `90` §8), in `derived/port/<game>/<program or common>/<module>.c`. The C follows the
assembler instruction by instruction in meaning (port I/O through `dt.h`, register arguments as parameters), so that
the sync events (§4.6) and every byte written are the original's. Not ported, replaced: C0 and the library's objects
(the platform's run-time library), the overlay managers (no overlays natively), the drivers' loading (`loadDriver`
binds the C driver's slots). Table: `docs/data/phase4_port.tsv`.

### 4.5 Programs, EXEC and the process

Each DOS program becomes a shared library (`.dll`, `.so`) with one entry, built from its own C with its own globals;
the host executable (`eob1`, `eob2`) loads the first program and calls it. When a program EXECs the next (EOB1's
START → INTRO → EOB through DOS 4B03h, or `execl`), the run-time library unwinds to the host, which unloads it and
loads the next: the next program starts with fresh globals as on DOS, while the "hardware" (video memory, DAC, OPL,
PIT, vectors, the scheduler's time and the replay) lives on in the host.

### 4.6 Time, interrupts and the check against the oracle

The native code runs far faster than the original, so time cannot be counted in instructions. The platform runs the
game's interrupt handlers **only at sync events**: the points where the main program can observe them. A sync event
is a main-program access to memory that an interrupt handler also uses (the set S, found statically from the
handlers' code and dynamically by the oracle), a port access, `cli`/`sti`, or a software interrupt. The lowering
pass instruments every access to S in the C; the platform counts the rest.

* **Interactive**: at each sync event, IRQs that are due by the wall clock are delivered (at the PIT's rate), with
  SDL's input; waits on the retrace or the timer sleep, so the game runs at its original speed.
* **Check** (N4): the oracle runs a replay against the original program and records its **schedule** (`EOBSCHED 1`):
  for each interrupt and input event, the index of the main program's sync event that follows it; the results of
  observations that depend on time (3DAh, PIT counters, INT 1Ah, DOS time); and at the first sync event after each
  tick, the game-state digest, plus the frame hash at each mark and the OPL stream. The native program reads the
  schedule, delivers the same interrupts at the same sync events, and writes its own digests; `tools/port/check.py`
  compares the two streams and names the first difference (tick, sync index, the record that differs).
* **The game-state digest** is SHA-1 over the game's state records, read from the oracle's memory by the link map's
  addresses and from the native program by symbol: party, items, monsters, the level's maze and wall states, timers,
  flying objects, the script state, the position and the random generator; pointer fields are compared as "null or
  not". The list is `tools/port/state_<game>.tsv`.

Consecutive accesses of the original to one variable (both halves of a `long`, a read-modify-write) count as one
sync event, as the C's single access does. An interrupt the oracle delivers inside such a group counts after it,
unless the group has only read and reads on after the delivery: then it counts before the group, as the C's single
read comes after it (EOB2's intro reads `timerTicks`' high word, the tick arrives, then it reads the low word).
That holds only while the bytes read before the delivery are unchanged by it: then the original read the new
value. If the handler changed them, the original read the old part first (EOB2's scene loop reads
`flashShapeTimer`'s low word, 1, the tick takes it to 0, then reads the high word: 1, one more round), and the
delivery stays after the group.
A group holds only accesses to the same or adjacent bytes: an access elsewhere in the variable starts an event, so
a variable that is really many (EOB1's `kbdCs`, the keyboard code's data) does not join accesses of different
functions into one event, and an interrupt delivered between them falls between them in the C too (the mouse click
`keysPending` must see before `processButtonList` polls the buttons again). An access also does not join a group when
the code from the group's last access on to it (the same segment, at most 100h bytes on) holds a call: two
statements on one variable with a call between are two accesses in the C (updateScriptTimers compares
`gameTicks`' high word, runs the level's script, then reads the low word for the next statement), and a tick
during the call belongs between them. Distance alone does not tell them apart: `fetchQueuedInput`'s two adjacent
queue words, one access in the C, lie 22h bytes apart, the script call's two 28h.

S holds every variable a handler writes and the main program reads, the mouse handler's too (the buttons, the
position the menus read: without them a callback could land after the read in the C and before it in the
original, and the camp's prayer menu took the row the cursor had left). Where the original keeps a value in S
that the C keeps elsewhere (the old INT 9 and 23h vectors in `kbdCs`, host pointers in the C), the C still
touches those bytes in the same order. Program exit: after the atexit functions the platform counts what Borland's
`exit` does that the oracle counts, the overlay manager's INT 3Fh (programs with overlays) and C0's
`_restorezero` (INT 0, 4, 5, 6). The program's start needs nothing: its first input loop absorbs the difference.
A write through a null pointer reaches the interrupt vector table, which the oracle counts: EOB2's loadVcnData
reads and writes back `*cgaMapping` with a null `cgaMapping`, a statement the native compiler drops, so it is
`DT_TOUCH` (dt.h), the same statement under Borland and the event in the port. Missing, it put every later
event one behind, and the combat replay's click landed after the poll that should have seen it. A read through a null
pointer whose value the original never uses is `DT_READ0` (the same read under Borland, 0 in the port instead of a
fault): `modifyStat` (EOB1 ovl01, EOB2 ovl02) reads the strength percent through a null `s2` for every other stat.
Found in play on 2026-11-14 (the port crashed going from strength to the next stat in MODIFY); the replays
`eob1-modify` and `eob2-modify` cover it. EOB3's CHGEN has the same function (ovl01) and had the same fault, found
in play on 2026-11-27 (Q9 step 3) and fixed the same way; replay `eob3-modify`.

### 4.7 Saves

The save routines write records with `fileWrite`. In host mode the records that hold pointers (`EoBCharacter`'s
`faceShape`, ...) are serialised field by field into the original's layout by a codec generated from `types.h`
(`record_types` in `tools/port/build.py` writes the table, `src/platform/rtl/records.c` applies it), applied where the save routines read and write those records; pointer fields are written
as the original's values would be (null or the original's constant) and restored as the load code rebuilds them.
N6 checks both directions.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Build**: clang + the MSVC libraries and Windows SDK on Windows, gcc/clang on Linux; per program a shared library, per game a host executable; object cache; SDL3 and Nuked-OPL3 from `tools/external/` | `tools/port/build.py` |
| WP2 | **Lowering pass** (§4.2) with unit tests against the original compilers | `tools/port/lower16.py`, `tests/unit/test_port.py` |
| WP3 | **Run-time library** (§4.3): arena and far heap, files, strings, Borland `printf`, `exit`/`atexit`/`exec`, `dt.h` host macros | `src/platform/rtl/`, `src/dualtarget/` |
| WP4 | **HLE PC** (§4.3): ports, BIOS and DOS services, vectors, scheduler, mouse callback, OPL | `src/platform/pc/` |
| WP5 | **Front ends**: SDL3 window, input, audio (Nuked-OPL3); headless | `src/platform/sdl/`, `src/platform/main.c` |
| WP6 | **EOB1's assembler in C** (§4.4): `code`, `seg21`, the input and mouse modules, the decoders, the small modules, the residue functions, the MCGA driver | `derived/port/eob1/` |
| WP7 | **EOB1 native**: START → INTRO → EOB; runs the replays headless; interactive smoke test | milestone **M5a** |
| WP8 | **The check** (§4.6): the oracle's schedule recorder, the state lists, the native schedule player, `check.py`, suite `port` | `tools/oracle/`, `tools/port/` |
| WP9 | **EOB2**: its assembler in C (most shared with EOB1's), the MGA driver, `START.EXE` native, the check | milestone **M5b** |
| WP10 | **Saves** (§4.7) and N6's replays | `tools/port/build.py` (`record_types`), `src/platform/rtl/records.c`, replays |
| WP11 | **Intro to ending** (N5): autoplay scenarios from prepared saves to both endings | `tools/oracle/scenarios/` |
| WP12 | **Linux** (N7): build and suite in the Debian VM | `tools/vm/port_vm.py` |
| WP13 | **Documentation**: this file's §6, `00`, `90`, `src/README.md`, `derived/README.md`, `tools/README.md` | |

## 6. Status

Started 2026-11-09. Commits on `main`: d7d042b (platform layer, toolchain, first ports), 0002089 (EOB1 and EOB2 run
natively under every VGA replay), f6fb129 (schedule check, residue table, suite `port`), 08c44e2 and 4c822ab (the
sync-event model of §4.6: 13 of 13 replays equal), e024ee7 (golden hashes of the new replays), add8432, d092ad4 and 16f1a34 (Linux). **Exit criteria N1–N7 met
2026-11-12; N8 met 2026-11-13 with the owner's manual test: Phase 4 complete.**

| # | State (2026-11-12) |
|---|---|
| N1 | Met on Windows: `tools/port/build.py` builds the four programs and both hosts with clang; `tests/run.py --dec` (Phase 3's hash gate) still passes, every program identical |
| N2 | Met: `tools/port/status.py --check`, 370 rows (3 driver, 298 library, 54 module, 6 replaced, 9 residue), none open |
| N3 | Met: `tests/unit/test_port.py` passes |
| N4 | Met on Windows: `tools/port/check.py --suite`, 13 replays, every state digest, the OPL stream and the frame at every mark equal (eob2-intro-full: 179 675 digests) |
| N5 | Met: EOB1 `intro`, `intro-full`, `newparty`, `camp`, `combat`, `saveload`, `ending`; EOB2 `intro-full`, `newparty`, `camp`, `combat`, `saveload`, `ending` (the endings from prepared saves) |
| N6 | Met: the replays start from saves the original wrote (the seeds) and load them natively with equal digests; every save the native program writes is byte-identical to the original's (`check.py`: files equal, EOB2's pointer fields masked as null-or-not), so the original loads it as its own; `eob1-saveload` and `eob2-saveload` save and load within one run |
| N7 | Met: `tools/vm/port_vm.py` in the pinned Debian 13 VM (Linux 6.12, Debian clang 19.1.7, SDL3 from `libsdl3-dev`): build, `status.py --check`, the unit tests and all 13 replays of suite `port` equal, against the oracle's records of this machine |
| N8 | Met. Interactive SDL3 mode built (`src/platform/host/main.c`: window scaled with letterboxing, set-1 scan codes, mouse, Nuked-OPL3, the wall clock driving the PIT). Automated smoke test 2026-11-12 with SDL's dummy video and audio drivers: `tools/port/run.py tests/replays/eob1-intro.txt --window` plays the intro's 40 000 ticks in 56 s of wall time, as the original, and shows no frame the oracle never showed. Owner's manual test 2026-11-12/13: both games play in the window ("Yes they are working"); the owner's directions then: the games start without START's questions in VGA, AdLib and mouse (EOB1: INTRO.EXE with START's answers; EOB2: SETUP's EOSPREFS.DAT), find the game without `--game` (`<game>.ini` beside the executable), have the owner's icons, the Civ64 port's About box and the OS theme (Windows: `src/platform/host/win_chrome.c`); the live VGA/EGA/CGA switch is Phase 8 (`90`) |

Free mode (`run.py`, the replay's input at its ticks without the schedule) only holds for replays without timed
input (the intros): CPU-bound loops take no time natively, so a click lands on another screen; the strict check is
the schedule's.

## 7. Order

WP1–WP5 first (the lowering pass and the platform settle the conventions), then WP6 with WP7 (EOB1 running, then
checked: WP8), then EOB2 (WP9), then WP10–WP12, WP13 alongside. Milestones are committed on `main` (not pushed):
M5a (EOB1 native and checked), M5b (EOB2), the exit.

## 8. Owner decisions (taken as recommended on 2026-11-09)

1. **P1 Where the port's game code lives**: `derived/port/` beside `derived/dec/`, outside the GPL like all
   binary-derived code; the platform layer and tools are GPL-3.0-or-later in `src/` and `tools/`.
2. **P2 Graphics and sound**: natively the VGA path only (EOB1 MCGA, EOB2 MGA, the GOG defaults) and AdLib or none;
   the other drivers become optional render paths in Phase 8.
3. **P3 Process model**: one host executable per game, each DOS program a shared library (§4.5).
4. **P4 Working mode**: continuous, as in Phases 1–3; commits at milestones on `main`, never pushed.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Sync-event counts differ between the original and the C (the compiler kept a value in a register, or read a variable twice) | the check loses step | grouping of consecutive accesses (§4.6); the checker names the first event that differs; the variable's accesses are then marked in a list for both sides |
| An interrupt handler and the main program interleave in a way the sync events do not capture (the mouse cursor drawn while the program draws) | frame differences, not state | frames are compared at marks only; the cursor's drawing is guarded by the game's own hide counter, which is in S |
| Expression semantics the lowering pass does not cover (pointer arithmetic past 64 KB, shifts of 16 or more, division overflow) | silent difference | the pass flags them; the replays and the check catch the rest |
| Records read or written whole whose host layout differs (pointer fields) | broken files | §4.7; a host-mode `DT_SIZE` check lists every record with pointers |
| The full games are long | N5's replays take hours in the oracle | prepared saves near each ending |
