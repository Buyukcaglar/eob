# Phase 1 — Analysis database: detailed plan

Phase 1 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget: **1–1.5 person-months**. Scope: every
Westwood program that Phase 2 must rebuild byte for byte. Started 2026-11-03.

## 1. Why this phase exists

Phase 2 emits assembler source from a database and must get every byte right. That needs, for each program:

1. **what every byte is**: an instruction, data inside a code segment (jump tables), data, or padding;
2. **where every function starts and ends**, and every control-flow edge, including the indirect ones;
3. **which words are addresses**: segment words are known from the relocations; offsets are not and must be found;
4. **names**: the Borland runtime by signature, the rest propagated across the four related programs and seeded
   from ScummVM and the ASE data locations, so that Phase 3 has something to read.

Phase 3 (matching decompilation, Route M) then works function by function from the same database.

## 2. Targets

| Game | Program | Model | Notes |
|---|---|---|---|
| EOB1 v1.7 | `EOB.EXE` | large, 7 overlays | main target |
| EOB1 v1.7 | `INTRO.EXE` | large, 1 overlay | 40 % shared with `EOB.EXE` |
| EOB1 v1.7 | `START.EXE` | small, no overlays | launcher |
| EOB1 v1.7 | `CGA/EGA/MCGA/TGA.OVL` | relocatable MZ driver | 47-slot table |
| EOB2 v1.1 en | `START.EXE` | large, 13 overlays | main target |
| EOB2 v1.1 en | `SETUP.EXE` | small | configuration |
| EOB2 v1.1 en | `MGA/XGA.OVL` | relocatable MZ driver | 54-slot table |
| EOB3 | `CHARGEN\CHGEN.EXE` | large, 3 overlays | EOB2 lineage |

Variants (EOB1 GOG crack, EOB2 v1.0/de/es) are handled in Phase 2 as differences against these.

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| X1 | **Static coverage**: every byte of every code segment, overlay and driver of every target is classified as instruction, data-in-code or padding; nothing is left unknown. Every instruction is reached by recursive descent from a known entry, not by linear sweep | `tools/re/coverage.py` reports 0 unknown bytes per program |
| X2 | **No unresolved control flow**: every indirect jump and call has its target set recorded (switch table, slot table, function-pointer table, or a manual hint with its evidence) | the analyser lists 0 unresolved sites |
| X3 | **Runtime agreement**: every instruction address executed in the replays (`tests/replays/`) is an instruction start inside a known function of the database, in resident code and overlays | trace from the oracle harness checked against the DB |
| X4 | **Library identified**: the Borland C0 startup, RTL and overlay manager modules are named from the original libraries (TC++ 1.00, BC++ 2.0) with their module boundaries | report of matched modules per program |
| X5 | **Segment words known**: every relocated segment word (MZ relocations, overlay fixups, driver relocations) is attributed to an instruction operand or a data item | coverage report |
| X6 | **Offset candidates classified**: every immediate or data word that could be an offset into a code segment or DGROUP is marked *offset*, *constant* or *unsure*; the *unsure* list is the input to Phase 2's padding tests | count per program |

X1–X5 are hard criteria. X6 is best effort: Phase 2's shiftable build settles what remains.

## 4. Design decisions

* **The database is text in git**, under `derived/re/<game>/<program>/` (`<program>` is the file name in lower case
  without extension: `derived/re/eob1/start/`). It is diffable, reviewable, and Phase 2's
  emitter reads it without Ghidra. Generated facts and hand-made input are kept apart:
  * hand-made (committed): `hints.tsv` (entry points, table bounds, code/data overrides, run-time patches, each with
    its evidence; rows `entry<TAB>addr<TAB>evidence`, `data<TAB>addr<TAB>length<TAB>evidence`,
    `patch<TAB>addr<TAB>hexbytes<TAB>evidence`, `target<TAB>site<TAB>targets<TAB>evidence`, and the names:
    `name<TAB>addr<TAB>name<TAB>evidence`, `functable<TAB>addr<TAB>count<TAB>list<TAB>evidence`);
  * generated (reproducible from the game files, committed as reports only): the function list, the coverage map,
    the xrefs, the library matches; `names.tsv` (every name with its source, `propagate.py`) and `matches.tsv` are
    generated too and committed, since Phase 3 reads them and regenerating them needs the compilers' libraries and
    the ScummVM sources.
* **The analyser is Python + capstone** (`tools/re/`), deterministic and unit-testable, like the Phase 0 tools.
* **Ghidra is a view, not the source of truth**: a PyGhidra script imports a program with the DB's memory layout,
  functions and names for browsing and its decompiler; names edited there can be exported back into `names.tsv`.
  This replaces the planned Java FBOV loader (`90` Phase 1), which would have to duplicate the analyser's layout
  logic.
* **Address notation**: resident code `seg:off` with the link segment (relative to the load image, as in the MZ
  relocations); overlay code `o<stub>:off`, where `<stub>` is the overlay's stub segment and `off` is relative to the
  overlay's code; drivers and small programs `seg:off` in their own image. The same notation is used by the harness
  trace.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Program model**: MZ header, relocations, FBOV segment table, overlay stubs, entries and fixups, DGROUP, driver modules; one API for "bytes at address", "is this word a segment fixup and to what" | `tools/re/image.py` |
| WP2 | **Recursive-descent disassembler**: entries (program entry, overlay stub entries, far call targets through relocations, driver slot tables, far pointers in data), function bodies, blocks and edges; far calls through overlay stubs resolved to the overlay code | `tools/re/cfg.py` |
| WP3 | **Indirect control flow**: Borland switch tables (indexed and value-search forms), driver/callback slot tables (`20` §4), far function-pointer tables in DGROUP, the overlay manager and RTL leftovers (`longjmp`, exec); manual hints for the rest | `cfg.py`, `hints.tsv` |
| WP4 | **Library recognition**: parse the OMF libraries of TC++ 1.00 and BC++ 2.0 (`CL.LIB`, `CS.LIB`, `OVERLAY.LIB`, `C0*.OBJ`), match modules with fixup bytes masked, name public symbols and fix module boundaries | `tools/re/omf.py`, `tools/re/libmatch.py` |
| WP5 | **Coverage map and report**: per byte class; gaps listed with their first bytes so they can be resolved; runs in `tests/run.py` as a regression check | `tools/re/coverage.py` |
| WP6 | **Runtime coverage**: a block trace in the oracle harness (overlay-aware: the overlay manager's state says which overlay is loaded where), mapped to DB addresses and checked (X3); unknown executed addresses become entries | `tools/oracle/` trace option, `tools/re/runcov.py` |
| WP7 | **Offsets**: data-flow classification of immediates and data words (X6): DS-relative operands, `mov reg,imm` feeding memory accesses, far pointer pairs next to segment fixups, DGROUP string starts | `tools/re/offsets.py` |
| WP8 | **Symbol propagation**: library names, then `funcmatch.py`-style matching EOB1 ↔ INTRO ↔ EOB2 ↔ CHGEN; seed names from ScummVM (functions, structures, INF opcodes, `kyra.dat` tables located in DGROUP) and the ASE data locations (`40`) | `tools/re/propagate.py`, `names.tsv` |
| WP9 | **Ghidra view**: PyGhidra import of a program with its DB; export of edited names | `tools/re/ghidra/` |

Order: WP1 → WP2 → WP5 (baseline numbers) → WP4 and WP3 (they shrink the unknown bytes fastest) → WP6 → WP7 →
WP8 → WP9. WP8 and WP9 do not gate the exit criteria but are what Phase 3 needs first.

## 6. Status

| WP | State |
|---|---|
| WP1 Program model | **done**: `tools/re/image.py` (MZ, FBOV, overlays, fixups, DGROUP, drivers, small model) |
| WP2 Disassembler | **done**: `tools/re/cfg.py`. Entries: roots (program entry, overlay stubs, the C0 `_INIT_`/`_EXIT_` tables, hints), far calls through stubs, and trial-decoded candidates (far pointers in data, far pointers built in code, `push cs / mov ax,offset / push ax` far pointers, library publics, interrupt handlers installed with INT 21h/25h, mouse handlers installed with INT 33h, near pointers stored where an indirect call or jump reads them, `push bp; mov bp,sp` prologues, compiler code after calls that never return, code fragments in gaps). Candidates must decode plausibly (no `00 00`, no far call without a fixup, no segment word outside an immediate, no I/O to ports a PC does not have there) and are evicted when trusted code needs their bytes, or when they start inside an instruction of a prologue just before them. Non-returning functions are found by fixpoint. Hand-made hints in `derived/re/<game>/<program>/hints.tsv`, bound to the program by SHA-1. Regression test `tests/unit/test_re.py` |
| WP3 Indirect control flow | **done**: both Borland switch forms and the Westwood `jmp bx` form (table read through DS = CS); unbounded near tables `jmp/call cs:[si+table]` (graphics drivers) and key searches `repne scasb` + `call [di+table]`; driver slot tables (`tools/re/drivers.py`); every other call or jump through a code pointer in memory by value flow (`tools/re/flow.py`, rules below); hints for the rest. 0 unresolved sites in all 12 programs (X2) |
| WP4 Library recognition | **first version**: `tools/re/omf.py` (OMF objects and libraries) and `tools/re/libmatch.py` (module search with fixup bytes masked and relocations cross-checked; public names become named entries) |
| WP5 Coverage map | **done**: `tools/re/coverage.py` reports per program the byte classes, data by evidence, provisional data runs (flagged when they look like code), unresolved indirect sites (X2) and segment words in code outside operands and data (X5); `--gaps`, `--data`, `--unresolved`, `--tsv`. `cfg.py` resolves the gaps by the rules below. `test_re.py` requires 0 unknown bytes and 0 unattributed segment words in all 12 programs |
| WP6 Runtime coverage | **done**: `oracle.py run --trace-blocks` (`tools/oracle/blocktrace.py`) writes every distinct block executed, with its bytes, and every image loaded (EXEC and INT 21h 4B03h); `tools/re/runcov.py` maps the blocks to program, overlay and driver addresses and checks them against the database, for one trace or the union of several. The new-party replays and the generated replays (`tools/oracle/autoplay.py`, below) pass |
| WP7 Offsets | **done** (best effort, as X6 is): `tools/re/offsets.py` classifies every immediate, absolute displacement and data word that could be an offset; rules and counts below |
| WP8 Symbol propagation | **done (first version)**: `tools/re/propagate.py` names functions and data from the library, hand-made `name` rows, ScummVM (`tools/re/scummvm.py`: INF opcode handlers, kyra.dat tables and string lists), ASE's memory map, and functions matched across the programs; writes `derived/re/<game>/<program>/names.tsv` and `derived/re/matches.tsv`. Results below |
| WP9 Ghidra view | **done**: `tools/re/ghidra/view.py import` builds all 12 programs in a Ghidra 12.2 project (`build/ghidra/eob/`) from the database through PyGhidra; `view.py export` writes names given in Ghidra back into `hints.tsv` |

Coverage (2026-11-04, after WP3 and WP7, `tools/re/coverage.py`): every code byte of the 12 programs is classified, with 0
conflicts in trusted code; every relocated segment word in code lies in an instruction operand, a table or data (X5).
*Provisional* data is data whose evidence is weaker than an exact operand: an indexed `cs:[bx+disp]` operand or a
loaded offset marks from its start to the next classified byte ('extent', 'offset'), and gaps that do not decode as
code are data when they lie between data ('between') or when no flow enters them ('unreached'). No provisional run
decodes as code (none flagged by `coverage.py --data`), and none of the executed blocks of the replays lies in data.
The large runs are buffers in Westwood's assembler modules (zero-filled, 10–15 KB in `EOB.EXE`, `INTRO.EXE` and
EOB2 `START.EXE`) and the graphics drivers' tables.

| Program | Functions | Code bytes | Data in code | of it provisional | Pad | Lib | Switch / jump tables | Unresolved indirect (X2) | Library code segments |
|---|---|---|---|---|---|---|---|---|---|
| EOB1 `EOB.EXE` | 1,001 | 178,068 | 18,428 | 17,917 | 17 | 2 | 38 | 0 (278 resolved) | 78 (13.7 KB) |
| EOB1 `INTRO.EXE` | 415 | 70,794 | 17,596 | 17,045 | 17 | 2 | 7 | 0 (141) | 78 (15.3 KB) |
| EOB1 `START.EXE` | 88 | 6,816 | 290 | 143 | 0 | 2 | 2 | 0 (11) | 34 (5.7 KB) |
| EOB1 `CGA/EGA/MCGA/TGA.OVL` | 74/61/64/71 | 12,759/10,082/11,320/10,928 | 3,226/2,182/2,098/2,456 | 3,042/1,722/1,942/2,024 | 0 | 0 | 4/3/3/4 | 0 (1/2/2/1) | — |
| EOB2 `START.EXE` | 1,143 | 226,138 | 19,810 | 19,345 | 13 | 2 | 35 | 0 (372) | 83 (14.9 KB) |
| EOB2 `SETUP.EXE` | 168 | 13,312 | 4 | 0 | 0 | 2 | 3 | 0 (11) | 52 (7.6 KB) |
| EOB2 `MGA/XGA.OVL` | 70/70 | 9,482/12,075 | 1,798/3,347 | 1,654/3,204 | 0 | 0 | 2/3 | 0 (4/3) | — |
| EOB3 `CHGEN.EXE` | 658 | 94,062 | 11,590 | 6,606 | 13 | 5 | 18 | 0 (164) | 87 (21.0 KB), BC++ 3.1, see below |

"Lib" counts unreached bytes of a matched library module: byte-identical with the original object, so Route M
links them from the library and does not need them decoded (two public variables of `OVRMAN`, part of `EXEC` in
`START.EXE`, `INTRO.EXE` and `SETUP.EXE`).

Two deviations from X1 as written (§3): "lib" is a fourth class besides instruction, data and padding; and code
fragments in gaps (below) get their entry from a linear decode of the gap, not from a reference. Their code is then
followed by recursive descent like every other entry, and the fragment must stay inside its gap. Both are
listed per program (`coverage.py`; the functions with source `gap` in `cfg.py --functions`).

Rules that resolved the gaps (WP5; before it 0.5–26 % of each program's code bytes were unknown):

* **Code fragments in gaps**: a gap that no instruction falls into (a jump, return or non-returning call, or data
  before it) and that decodes linearly into plausible code ending in a jump or return (or running into the next
  instruction) is code: dead compiler code (`break` after `return`, a `jmp` after a `jmp`) and functions nothing
  calls (assembler modules link whole). Pieces after zero runs inside a gap are tried the same way.
* **DS = CS**: Westwood's assembler modules load DS from CS (`push cs / pop ds`, `mov ax,cs / mov ds,ax`) and
  address their data without a `cs:` prefix; a function called only from such places inherits DS = CS (the sound
  driver's command routines). Their operands mark data like `cs:` ones.
* **Offsets used through CS**: `mov bx/si/di/dx, offset` followed by `cs:[bx]`, `xlat cs:` or a DS = CS access is
  data; `push cs / mov ax, offset / push ax` passes a far pointer (code when it decodes plausibly: the INT 24h
  handler of `harderr()`; else a buffer).
* **A segment prefix jumped over** (EOB1 `1d8c:000f`: code enters at `0010` and falls into `26 8a 04` from `000f`)
  is a one-byte pseudo-instruction.
* **Fillers**: `90h` runs are padding, zero runs (not relocated words) and terminated strings are data; the C0
  startup and exit tables are tables.
* **Far pointers that are not entries**: a `dataptr` or `codeptr` candidate that starts inside an instruction of a
  `push bp; mov bp,sp` function just before it is evicted (EOB2 `1dce:0007`, `1f39:0005`, `23dc:000a`; CHGEN
  `0f33:0058`, which pointed into a far call's segment word). Library publics that decode as `00 00` or across a
  segment word are data (`OVRMAN`'s variables).

Findings so far:

* **Overlay fixups hold segment-table offsets.** A segment word in overlay code contains the byte offset of an FBOV
  segment-table entry (index × 8), not a segment; the overlay manager substitutes the segment at load time. The
  emitter (Phase 2) must write these words back the same way.
* **Code segments are packed byte by byte.** Each FBOV entry's code runs from `seg:minoff` to `seg:maxoff`; the
  segment value is the paragraph at or below the module's first byte. Single filler bytes (`90`) between modules
  are padding.
* **Segment `0000` is the combined `_TEXT`**: the C0 startup, then the game's assembler modules that use `_TEXT`
  (EOB1 `0000:020c`–`5028`: among them the timer interrupt handlers and the AdLib driver (port 388h, e.g. at
  `0000:4221`; command dispatcher `0000:424a`), with their data inside the code segment), then every runtime library module in link order (EOB1 `5028`–`7a9a`). The overlay manager (`OVRMAN`,
  `OVRUSER`, and in EOB2 `OVRSWAP`, `OVRDETEC`) has its own segment (`_OVRTEXT_`: EOB1 `1e8b`, EOB2 `1b7a`).
* **Library matches confirm the compilers** (`91` §5): EOB1's three programs match Turbo C++ 1.00's C0 and
  library, EOB2's `START.EXE` and `SETUP.EXE` match Borland C++ 2.0's.
* **EOB3 `CHGEN.EXE` was built with Borland C++ 3.1** (found 2026-11-04 with the owner-supplied 3.0 and 3.1
  sets). Its RTL banner reads "Borland C++ - Copyright 1991" like EOB2's, but so do the C0 objects of 2.0, 3.0 and
  3.1, so `libmatch.py` now picks the compiler whose large-model C0 matches at `0000:0000`. BC++ 3.1's `C0L.OBJ`
  matches all 661 bytes, 2.0's and 3.0's differ from byte `0026` on. Library matches: 87 code segments (21.0 KB)
  with 3.1, 69 with 3.0, 46 with 2.0. This changes the Route M plan for CHGEN (`90` Phase 3 assumed BC++ 2.0).
* **CHGEN's linker turned far calls into near ones**: a far call into the same segment, `9a <ptr16:16>` in the
  object, is `90 0e e8 <rel16>` (`nop; push cs; call near`) in the program, without a segment relocation. Both such
  calls in C0 and many in the library have it (EOB1 and EOB2 have none). `libmatch.py` accepts the rewrite; without
  it only 51 modules match and C0 does not. TLINK 5.1 does it by default: a test program linked with BC++ 3.1
  (`BCC -ml`, installed with its own `INSTALL.EXE` in headless DOSBox-X) has the same `90 0e e8` at the same two C0
  sites. Phase 2 links CHGEN with TLINK 5.1, or our own linker must do the same.
* **Not quite 8086 everywhere, but the exceptions are Borland's.** EOB2 `START.EXE` and `CHGEN.EXE` contain three
  186 shift/rotate-by-immediate instructions (`shr ax,4`, `ror cx,4`, `ror dx,4`). They lie in the BC++ overlay
  manager modules `OVRSWAP` and `OVRDETEC` (EOB2 `1b7a:0b62`, `11e8`, `1210`), not in game code. The harness CPU (Unicorn) runs them; an own
  8086 core (`91` WP8) must support them if that path runs.
* **Interrupt handlers have no relocation.** The timer, keyboard, Ctrl-Break and INT 1Ch handlers are installed
  with `INT 21h AH=25h`, `DS = CS` and `mov dx, offset handler`; without that pattern 3–4 KB of code per program
  stayed unreached.
* **Dead code after non-returning calls.** The compilers emit the stack cleanup after a call to a function that
  never returns (a fatal-error routine ending in `exit`); 25 such fragments in EOB1, 37 in EOB2.
* **Driver slots export data as well as code**: some exported far pointers in the `*.OVL` slot table point at data,
  so slot targets are candidates, not trusted entries.
* **Most indirect calls go to the graphics driver** (confirmed by the harness edges, below): in `EOB.EXE` 227 of
  the 278 are `call far [80xxh]`/`[81xxh]`, the game's link table, which the driver's link routine fills (`20` §4).
  They resolve to the driver modules through a cross-program edge kind (program → driver export,
  `tools/re/drivers.py`), and the drivers' `call far cs:[3 + 4k]` to the game's callbacks.

Runtime coverage (WP6, X3), new-party replays of EOB1 1.7 CD and EOB2 1.1 GOG, checked with `runcov.py`:

| Replay | Blocks | ok | moved | patched | stub / thunk / harness | Failures | Database instructions executed |
|---|---|---|---|---|---|---|---|
| `eob1-newparty` | 8,082 | 8,005 | 22 | 0 | 15 / 6 / 34 | 0 | `EOB.EXE` 30.4 %, `INTRO.EXE` 30.3 %, `START.EXE` 54.9 %, `MCGA.OVL` 42.2 % |
| `eob2-newparty` | 6,911 | 6,868 | 0 | 2 | 23 / 4 / 14 | 0 | `START.EXE` 28.2 %, `MGA.OVL` 60.4 % |

The first runs had 245 (EOB1) and 41 (EOB2) failing blocks, all in bytes the database had left unknown. What the
static analysis was missing:

* **C0's startup and exit tables.** `#pragma startup` style records walked by C0 before `main` and after `exit`:
  RTL initialisation (`__setenvp` and others) and the overlay manager's initialisation. They are framed by IGROUP and
  EGROUP in TC++ 1.00 and by DGROUP in BC++ 2.0; now read from C0's fixups.
* **The AdLib driver's command dispatcher** (EOB1 `0000:424a`, also in `INTRO.EXE`) jumps through a near table read
  with DS = CS (`mov bx,[bx+4F94h] / jmp bx`). Its bound check admits commands 00h–70h, but the table has 75 entries
  (00h–4Ah) followed by other bytes, so commands 4Bh–70h would jump into data *(inferred: none of the replays sends
  them)*. The per-channel effect routines are stored in the channel structure (`mov [di+29h], offset`) and called
  through it.
* **The mouse event handler** (EOB1 `1a72:017a`) is installed with INT 33h AX=000Ch, ES:DX = CS:offset.
* **EOB1 `START.EXE` moves its loader**: a position-independent block (`0000:143d`, entered at `153c`) is copied to
  the top of memory, so that it can load `INTRO.EXE` and `EOB.EXE` over `START.EXE` at its own load segment with
  INT 21h 4B03h. The block is Turbo C++'s library module `EXEC` (`libmatch.py` places it at `0000:143d`): `START`
  runs the game with `exec*()`, which replaces the running program. `INTRO.EXE` links the same module; `CHGEN.EXE`
  holds the same 355 bytes at `0000:1504`, inside BC++ 3.1's `EXEC` (`0000:1504`, 918 bytes; its entry is a hint). Its video adapter
  probes are called through a table of near pointers in DGROUP. Both are hints.
* **The overlay manager's hook defaults** (a `ret` and a `retf` stub whose offsets sit in its data segment) are
  hints.
* **EOB2 `START.EXE` patches the overlay manager at run time**: Westwood's code at `216d:0002` takes over INT 3Fh
  (the overlay manager's entry `1b7a:04f5`), copies 9 bytes from DGROUP over the old entry and turns its `iret` into
  `retf`, so its own handler (`218e:0003`) can far-call the old one. The database records this as `patch` hints;
  Phase 2 must emit the original bytes and the template in DGROUP unchanged. EOB1 changes no code at run time in
  this replay.

Exit criteria after WP5: X1 and X5 met for the 12 programs (0 unknown bytes, 0 unattributed segment words; the
provisional data stays listed for review). X4 met for all 12 (CHGEN with BC++ 3.1's library). X2 open: 278 + 140 + 11
unresolved indirect sites in EOB1, 372 + 11 in EOB2, 165 in CHGEN, 1–4 per driver. X3 holds for the two new-party
replays. X6 is WP7.

Indirect control flow (WP3, X2, 2026-11-04). Every call or jump through a code pointer in memory gets a target set
from `tools/re/flow.py`, a value-flow pass over the database: a site `call/jmp [m]` reads a location (a fixed address
in DGROUP or a code segment, a parameter or local, an indexed table, or a structure field), and the location holds
its initial value in the image plus every value the program stores to it (immediate far or near pointers, copies of
other locations, arguments from the callers, the vector INT 21h/35h or `getvect` returned). The site is resolved when
every value reaching it is known. Rules that were needed besides that:

* **Interrupt chaining**: a saved vector is "outside" (the previous handler) or one of the program's own handlers
  (functions ending in `iret` or `ljmp [mem]`), since a handler installed earlier is chained the same way.
* **DS at function entry**: a function only ever near-called takes the DS its callers agree on, by fixpoint over
  direct calls and resolved near pointer calls; without it the overlay manager's data (its own segment, loaded from
  `cs:[0Fh]`) was read as DGROUP and gave wrong empty sets.
* **Empty sets need evidence**: a location with no values is accepted only when stores to it exist, when it is a
  parameter whose callers are all known, or when it is null in the image and never written (only for `cs:` operands
  and DGROUP operands in C code, with every structure field that could alias it checked).
* **Far structure fields** (`call far [bx+d]`) are over-approximated by every function whose address is taken
  (far pointers in data or built in code), and labelled "(address-taken)" in `cfg.py --indirect`; near fields are
  hints.
* **Borland RTL**: `exit`/`_exit` never return (`__exit(code, dontexit, quick)` returns only when asked, so the fixpoint
  cannot prove it; seeded); `DGROUP@` and `__MMODEL` are data publics, not functions. The overlay manager's read
  routine is the stub header word 18h (`__ReadOvrDisk`, or the EMS/XMS readers `__OvrInitEms`/`__OvrInitExt`
  install), its hook slots `[80h]` and `[86h]` hold `__SwapOverlay` or a `ret` stub and an RTL routine.
* **Hints** (`derived/re/*/*/hints.tsv`, `target` rows with their evidence): the graphics driver loader (a far call
  to the driver's offset 0, which returns the link routine in AX: CGA `110f`, EGA `0eeb`, MCGA `0be6`, TGA `0f03`,
  MGA `10ee`, XGA `13c9`), the `EXEC` loader blob (entered at blob + `ff`, enters the child with
  `ljmp cs:[0f7h]`; byte-identical in EOB1 `START.EXE`, `INTRO.EXE` and `CHGEN.EXE`), the AdLib channel effect
  routines stored in BSS structures, START's video probes, SETUP's menu table: 5 / 7 / 3 hints in EOB1
  `EOB`/`INTRO`/`START`, 5 / 1 in EOB2 `START`/`SETUP`, 9 in `CHGEN`.

| Program | Indirect sites resolved | Unresolved |
|---|---|---|
| EOB1 `EOB.EXE` / `INTRO.EXE` / `START.EXE` | 278 / 141 / 11 | 0 |
| EOB2 `START.EXE` / `SETUP.EXE` | 372 / 11 | 0 |
| EOB3 `CHGEN.EXE` | 164 | 0 |
| the six graphics drivers | 1–4 each | 0 |

X3 now checks edges as well as blocks: `runcov.py` takes every indirect call and jump the block trace executed and
requires its target in the site's set (a stub address is normalised to the overlay function, and a target in the
moved `EXEC` blob is matched by its bytes). `eob1-newparty`: 160 sites executed, 211 edges, all listed;
`eob2-newparty`: 141 sites, 180 edges, all listed; 0 block failures in both.

Offsets (WP7, X6). `tools/re/offsets.py` takes every 16-bit immediate, absolute displacement and data word (in DGROUP
and in data inside code) that could be an offset into DGROUP or a code segment, and classifies it by how it is used:
*offset* (an absolute memory operand, a register loaded with it and then used as an address or as a DOS DS:DX
buffer, an argument the callee uses as an address, a far pointer pair next to a segment fixup, a jump table entry, a
code pointer stored, a DGROUP string start), *constant* (zero, text, a count, port, interrupt function, compare or
arithmetic operand, a stack frame or field displacement, a value past both DGROUP's extent and the code segment, a
value below the end of C0's own `_DATA`, which cannot move with the game's data), or *unsure*. DGROUP's extent runs
to the stack segment. The rules and their order are in the module docstring; `--list unsure` gives the input to
Phase 2's padding tests. Counts (imm / displacement / data words, `offsets.py --tsv`, 2026-11-04):

| Program | Offset | Constant | Unsure | Unsure share |
|---|---|---|---|---|
| EOB1 `EOB.EXE` | 758 / 5,953 / 1,410 | 5,372 / 234 / 34,855 | 366 / 667 / 5,351 | 11.6 % |
| EOB1 `INTRO.EXE` | 293 / 2,291 / 283 | 1,876 / 87 / 13,150 | 145 / 106 / 1,367 | 8.3 % |
| EOB1 `START.EXE` | 39 / 200 / 34 | 195 / 22 / 713 | 25 / 14 / 84 | 9.3 % |
| EOB1 `CGA/EGA/MCGA/TGA.OVL` | 662 / 618 / 651 / 633 | 1,170 / 983 / 845 / 1,117 | 713 / 292 / 434 / 349 | 15–28 % |
| EOB2 `START.EXE` | 810 / 7,508 / 1,106 | 7,022 / 135 / 35,850 | 463 / 803 / 3,743 | 8.7 % |
| EOB2 `SETUP.EXE` | 75 / 294 / 41 | 526 / 11 / 1,335 | 35 / 11 / 187 | 9.3 % |
| EOB2 `MGA/XGA.OVL` | 526 / 527 | 816 / 945 | 260 / 936 | 16 / 39 % |
| EOB3 `CHGEN.EXE` | 285 / 4,234 / 361 | 2,201 / 116 / 26,463 | 181 / 356 / 1,042 | 4.5 % |

(Driver rows give totals per driver.) Most unsure words are data: tables of small numbers in DGROUP and the drivers'
data in code, which a shiftable build has to settle. The drivers have no DGROUP, so every word below their segment
size is a candidate.

Exit criteria (2026-11-04): **X1–X5 met** for all 12 programs (0 unknown bytes, 0 unresolved indirect sites, 0
failing blocks and 0 missing edges in both replays, library identified, 0 unattributed segment words); **X6 done** as
best effort, with the counts above. `tests/unit/test_re.py` enforces X1, X2 and X5 and runs the X6 classifier on all
12 programs. **Phase 1's exit criteria are met**, so Phase 2 can start. The replays for X3 beyond the new party
(intro, camp, combat, save/load, the other graphics drivers, EOB3 chargen) were generated afterwards, below.

Generated replays (X3, 2026-11-05). The replays beyond the new party are not recorded by hand:
`tools/oracle/autoplay.py <scenario> --verify` plays a scenario (`tools/oracle/scenarios/*.py`, shared steps in
`eoblib.py`) inside the oracle harness and writes the replay it played. It then runs the replay from power-on and
requires the same hash stream. Scenarios click and press keys like a player, and wait on the screen: a region
changed, then stayed still (with the mouse pointer left out). They read the game's state from memory where the
screen would be hard to read: the party records, the position, the level map and the monsters, used to walk to a
lever or the nearest monster by the map. Virtual time is the instruction count, so a replay generated once plays
the same way every time. Files the game needs beside its installation (EOB2 GOG's `LEVELS.TMP` and its
quick-start save) are named by SHA-1 (`seed <file> sha1=`, `92`), so no game data enters a replay. Golden hashes are
in `tests/golden/`; every trace was checked with `runcov.py`:

| Replay | Virtual s | What it plays | Database instructions executed | Edges (sites / listed) |
|---|---|---|---|---|
| `eob1-intro-full` | 158 | the whole intro unattended, LOAD GAME (the shipped save), a look around, Quit Game to DOS | `EOB` 26.1 %, `INTRO` 53.1 %, `START` 54.8 %, `MCGA` 41.8 % | 208 / 260 |
| `eob1-camp` | 63 | a mixed party (reroll, faces, modify); memorize, pray, rest, scribe, preferences, save, load | `EOB` 38.9 %, `MCGA` 36.6 % | 173 / 248 |
| `eob1-combat` | 45 | spells, rest, the lever and portcullis, kobolds with melee and Magic Missile, Cure Light Wounds, an item, the inventory | `EOB` 44.3 %, `MCGA` 47.0 % | 195 / 279 |
| `eob1-cga` | 140 | the combat tour with the CGA driver and PC speaker, then save and load | `EOB` 48.6 %, `CGA` 51.7 % | 190 / 253 |
| `eob1-tga` | 140 | the same with the Tandy driver and Tandy sound | `EOB` 49.0 %, `TGA` 49.6 % | 200 / 262 |
| `eob1-ega` | 142 | the combat tour with the EGA driver and the PC speaker, then save and load | `EOB` 47.6 %, `EGA` 69.3 % | 201 / 259 |
| `eob2-setup` | 19 | `SETUP.EXE` in text mode: one set of answers refused at the summary, then MCGA, AdLib, mouse | `SETUP` 49.1 % | 6 / 7 |
| `eob2-intro-full` | 206 | the whole intro, TRANSFER EOB 1 PARTY (none: No), LOAD GAME (GOG's quick-start party), Quit Game to DOS | `START` 27.0 %, `MGA` 61.6 % | 147 / 193 |
| `eob2-camp` | 72 | a mixed party; memorize and clear, pray, scribe, preferences, a refused rest, save under a typed name, load, load slot 0 | `START` 36.4 %, `MGA` 57.1 % | 155 / 210 |
| `eob2-combat` | 124 | an item into the off hand, scribe, spells, a refused rest, the forest wolves (leaving the old woman's encounter), rest, Cure Light Wounds, the inventory | `START` 41.8 %, `MGA` 74.1 % | 184 / 270 |
| `eob2-ega` | 161 | SETUP's "256K EGA" driver and the PC speaker: a wolf, camp, save, load | `START` 34.7 %, `XGA` 77.8 % | 158 / 190 |
| `eob3-chgen` | 61 | `CHGEN.EXE`: four characters (reroll, other faces, modify, names), PLAY | `CHGEN` 44.3 %, `MGA` 40.9 % | 83 / 97 |

All of them have 0 failing blocks and 0 missing edges. The union of all traces of a game (`runcov.py` with several
block files), new-party replays included:

| Game | Blocks | Database instructions executed | Edges (sites / listed) |
|---|---|---|---|
| EOB1 1.7 CD | 73,501 | `EOB` 54.2 %, `INTRO` 57.9 %, `START` 55.8 %, `CGA` 51.7 %, `EGA` 69.3 %, `MCGA` 51.2 %, `TGA` 49.6 % | 288 / 785 |
| EOB2 1.1 GOG | 46,013 | `START` 49.1 %, `SETUP` 49.1 %, `MGA` 79.3 %, `XGA` 77.8 % | 228 / 454 |
| EOB3 GOG (chargen) | 4,959 | `CHGEN` 44.3 %, `MGA` 40.9 % | 83 / 97 |

What the new runs found:

* **EOB2 `START.EXE` patches its exit code** like `SETUP.EXE` (BC++ 2.0's C0, as Turbo C's): `0000:00dc` and
  `00e2` turn the startup/exit table walker at `0000:01b2` into its exit form. It shows only in a replay that quits
  to DOS (`eob2-intro-full`); `patch` hints.
* **CHGEN patches its overlay manager** as EOB2 `START.EXE` does: `10e4:0009` takes over INT 3Fh and copies 9 bytes
  from DGROUP:23c2 over the old entry `0be3:04fd` and a `retf` over its `iret`; `patch` hints. One executed block
  starts inside the patched bytes on an instruction of the new code that the original code does not have, so
  `runcov.py` accepts a block start inside a patch as well as on a decoded instruction.
* **The EXEC loader copy is attributed to the program that made it.** `START.EXE` and `INTRO.EXE` carry the same
  blob and each moves its own copy to the top of memory. With MCGA both copies land at the same segment; with the
  Tandy driver INTRO's lands elsewhere, and its blocks matched two images. `runcov.py` now keeps a copy's attribution
  for later blocks at the same segment and otherwise credits the image loaded last.
* **The tick rate follows the sound driver.** The games set PIT divisor 1365 (about 874 Hz) with AdLib and 4096
  (about 291 Hz) with the PC speaker (measured in the logs as instructions per tick); EOB1 without sound keeps 18.2
  Hz. A scenario's waits are counted in ticks, so they last 3 times longer in virtual time with the speaker and 48
  times longer without sound. An EGA tour without sound took 3,095 virtual seconds (12.4 billion instructions, 15
  times the largest replay). Meanwhile the kobolds walked, and one stepped through the portcullis as it opened and
  killed the party. EOB1's party check (`EOB.EXE 0de8:093b`, ScummVM's `testCharacter(i, 13)` over the six slots) then clears
  the lower screen, prints the defeat message, waits for a click and calls `07c8:058a`, which restores the video
  mode and calls `exit(0)`. The scenarios now stop attacking when nobody is left (`eoblib.living()`) and follow
  that path to DOS (`perished()`). `eob1-ega` uses the PC speaker instead, which keeps it short.
* **A program back in DOS stops virtual time.** `autoplay.py`'s waits used to return at once after that, so a
  waiting loop never reached its tick limit: the first no-sound EGA attempt went on clicking for 14 hours. A wait
  now fails when the program ended first, and an input that may end it says so (`click(..., ends=True)`).
* **An overlay swapped into a segment can begin with a short block.** The overlay manager loads another overlay
  at the segment of the one running; that overlay's entry was traced at an earlier load (a block is listed
  once), so the first new block was a two-byte `jl` whose bytes fit three overlays. `runcov.py` now settles
  such a block by the next block at that segment that fits one overlay only (once, in `eob1-ega`).

Limits: EGA planes and latches and the Tandy and EGA palettes are not emulated (`93` §4.1), so the CGA, Tandy and
EGA replays check the code paths and the bytes the CPU wrote, not the pictures; the EOB1 EGA party skips MODIFY
because its redraw goes through the latches. In `eob2-combat` the mage's spellbook stays greyed after the rest and
its menu does not open, although the rest memorized his Magic Missiles (seen in the party record); the cause is not
known, and the replay records it as it happens. EOB3's game itself is not among the 12 programs.

Names (WP8, 2026-11-04, `propagate.py`; rules in its docstring). Sources, strongest first: hand-made `name` rows in
`hints.tsv`; library publics; ScummVM v2026.4.0's kyra engine (pinned in `tools/toolchain.lock`, sources read as
data); ASE's memory map; the same function in another program.

* **INF script opcodes**: the interpreter copies a table of far pointers to a local array and calls entry
  −(op + 1), the order of ScummVM's `EoBInfProcessor` list. Its address is a hand-made `functable` row (EOB1
  `DGROUP:5a4d`, 26 entries, interpreter `122e:1da8`; EOB2 `DGROUP:5ab1`, 30 entries, `14ec:2ca1`), so EOB1's 26
  and EOB2's 30 handlers are named (`oeob_setWallType` …; `_v1`/`_v2` where ScummVM has variants).
* **kyra.dat tables** (create_kyradat's resources for DOS and DOS English) are found byte for byte in DGROUP's
  initialised data: EOB1 79 of 109 byte/word tables (6 ambiguous), EOB2 74 of 90 (3 ambiguous), CHGEN 24. String
  lists are found by their pointer table (Westwood's DGROUP is not word-aligned: the EOB1 chargen stat names'
  table is at `DGROUP:117d`): EOB1 20 lists with their table and 63 by their strings alone, EOB2 16 + 57, CHGEN 7 +
  4. Tables not found are mostly ones ScummVM builds itself or that live in files.
* **ASE**: the party array is where the code indexes records of the party record size (243 / 345 bytes) with a
  DS-relative `[reg+disp]` (stack operands excluded), scored by ASE's field offsets (HP, class, level, inventory):
  EOB1 `DGROUP:f580`, EOB2 `DGROUP:e608`. ASE's other areas follow at their distances from character 1's name
  (`ase_LevelMap`, `ase_Monsters`, `ase_Items`, `ase_ItemTypes`, `ase_PartyPosition`) *(inferred: ASE reads them
  from DOSBox's memory, so they hold if they lie in DGROUP as the party does)*.
* **Matching** (bytes with every address masked; unique in both programs, then callees in call order; then a
  second tier on the mnemonic sequence with small immediates): 406 groups with 1,072 functions. Pairs: `EOB.EXE`–
  `INTRO.EXE` 202 functions, EOB1 `EOB.EXE`–EOB2 `START.EXE` 183, EOB2 `START.EXE`–`CHGEN.EXE` 171, `INTRO.EXE`–
  EOB2 `START.EXE` 130, `MCGA.OVL`–`MGA.OVL` 24. Checked on library functions, whose names are known: every pair
  the first tier makes is the same code (different names only for aliases such as `_strcpy`/`__fstrcpy`,
  `_unlink`/`_remove`); the mnemonic-only tier paired `_toupper` with `__ftolower`, so it now includes the small
  immediates, and makes no wrong library pair since. 0 name conflicts across groups. Only `oeob_jump` of the INF
  handlers matches between EOB1 and EOB2: the others changed.

| Program | Functions | Named | lib | ScummVM | ASE |
|---|---|---|---|---|---|
| EOB1 `EOB.EXE` | 1,001 | 154 | 135 | 475 | 6 |
| EOB1 `INTRO.EXE` | 415 | 125 | 132 | 12 | — |
| EOB1 `START.EXE` | 88 | 46 | 48 | — | — |
| EOB2 `START.EXE` | 1,143 | 168 | 143 | 464 | 6 |
| EOB2 `SETUP.EXE` | 168 | 85 | 87 | — | — |
| EOB3 `CHGEN.EXE` | 658 | 160 | 166 | 162 | — |

("Named" counts functions; the source columns count all names, data included.) The game's own functions are
mostly unnamed so far: ScummVM's names reach the binary only through tables (the INF opcodes); matching the
remaining ScummVM functions to the game code is Phase 3 work, where the Ghidra view helps.

Ghidra view (WP9, Ghidra 12.2 with PyGhidra 3.2.0 and JPype 1.7.1, pinned in `tools/toolchain.lock`): the database
stays the source of truth (§4); `layout.py` places a program in one real-mode address space (load image at 1000h
with its segment words relocated, BSS and stack up to SS:SP, each overlay in a segment of its own with its fixups
applied, drivers as one image), and `pyg.py` disassembles exactly the database's instructions, creates its
functions with their bodies, the stub entries as thunks of the overlay functions, the data labels and DS = DGROUP.
All 12 programs import (2026-11-04, about 8 minutes): 3,882 functions, all created (69 with the body Ghidra computes,
where the database's body was refused), 386 stub thunks, 1,081 data labels. Ghidra's decompiler works on them (EOB1
`oeob_setWallType` decompiles). Disassembly starts at each function entry on its own, then at every database
instruction flow does not reach: an address set of starts merges adjacent ones, and a function right after a 1-byte
`ret` was not disassembled. Round trip checked: a name given in Ghidra at `1000:0851` came back as `name
0000:0851` in EOB1 `START.EXE`'s `hints.tsv`. The project is a build output (`build/`, not in git): import again
after the database changes.

## 7. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| Data in code segments that no code path reaches (dead tables, unused functions) | X1 cannot reach 0 unknown bytes by descent alone | linker order and library modules give boundaries; unreferenced functions found by prologue scan are accepted as entries only when they decode cleanly to a return and are listed as *unreferenced* |
| Overlay manager trickery (return-address trapping, patched stubs; EOB2 patches its entry, §6) | odd edges in the CFG | it is a library module (WP4): name it, describe it once, treat its edges and patches by hint |
| The replays cover little of the game | X3 is weak evidence | X1/X2 are the hard gate; the generated replays (§6) cover intro, chargen, camp, combat, save/load and every graphics driver, and a new scenario is cheap to add. Still about half of each game's instructions never run (later levels, most spells and monsters) |
| Offset vs constant stays ambiguous | Phase 2's shiftable build is delayed | X6 is best effort by design; Phase 2's padding tests decide the rest |
