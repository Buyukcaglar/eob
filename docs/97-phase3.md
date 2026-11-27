# Phase 3 — Readable C: detailed plan

Phase 3 of [`90-roadmap.md`](90-roadmap.md) in working detail: the matching decompilation (Route M). Budget from
`90`: **EOB1 4–7, EOB2 3–6, CHGEN 0.5–1 person-months**. Input: the byte-identical and shiftable rebuild of
Phase 2 ([`96-phase2.md`](96-phase2.md)), whose exit criteria were met on 2026-11-06, and its work list
(`docs/data/phase3_worklist.tsv`, `96` WP11). Planned 2026-11-07. Route M itself was decided on 2026-11-03 (`90`
§9 item 2); the phase starts when the owner has answered the gate questions G1–G6 (§8).

## 1. Why this phase exists

1. **Readable source with a proof.** C that the original compiler turns into the original bytes is right by
   construction. The program's SHA-1 is the test, and it covers every path, not only the half of each program that
   the replays run (`94` §6).
2. **The input of Phase 4.** The port compiles the same C files natively against the platform layer. Written
   dual-target from the start (`90` Phase 3), they need no second translation.
3. **The knowledge the later phases need.** The automap (Phase 6), the inspector and the unified engine (Phase 7)
   need the game's records, tables and functions by name. Today 56 of 2,875 functions have one.

## 2. Targets

The game modules of the twelve programs as Phase 2 cut them (`96` §4): 243 in all. C0 and the library modules
already come from the original compilers' objects (`96` Y6) and are not Phase 3 work. Counts from
`docs/data/phase3_worklist.tsv` ("unsure": Y4's residue in the game modules, `96` §6):

| Program | Compiler (flags known so far) | Game modules: code / overlays / data | Functions | Code bytes | Data bytes | Functions shared | Unsure words |
|---|---|---|---|---|---|---|---|
| EOB1 `START.EXE` | TC++ 1.00, small model | 1 / 0 / 1 | 18 | 1,097 | 678 | 6 | 19 |
| EOB1 `INTRO.EXE` | TC++ 1.00, large, `-O` | 30 / 1 / 1 | 228 | 55,489 | 10,757 | 157 | 1,248 |
| EOB1 `EOB.EXE` | TC++ 1.00, large, `-O` | 53 / 7 / 2 | 808 | 164,350 | 70,683 | 206 | 5,809 |
| EOB1 `CGA/EGA/MCGA/TGA.OVL` | driver images | 4 drivers | 270 | 45,105 | — | 89 | 1,385 |
| EOB2 `SETUP.EXE` | BC++ 2.0, small model | 1 / 0 / 1 | 46 | 5,732 | 2,152 | 6 | 26 |
| EOB2 `START.EXE` | BC++ 2.0, large, `-O -G` | 68 / 13 / 5 | 959 | 208,989 | 86,662 | 247 | 7,416 |
| EOB2 `MGA/XGA.OVL` | driver images | 2 drivers | 140 | 23,637 | — | 42 | 890 |
| EOB3 `CHGEN.EXE` | BC++ 3.1, large (flags open) | 46 / 3 / 4 | 406 | 72,637 | 50,242 | 132 | 1,090 |
| **All** | | **243** | **2,875** | | | **885** | **17,883** |

The flags come from the Phase 0 fingerprint test (`91` §5 item 6), which matched functions of `EOB.EXE` and EOB2's
`START.EXE` only. Those of the small-model programs and of `CHGEN.EXE` are open (WP3). EOB2's data modules include
its overlay manager (`ovrcode`, 2,269 bytes, 33 functions), a version the library does not hold (`96` §6).

**Not C by origin** (expected; WP3 decides each module and records the evidence):

* the Westwood assembler region of `_TEXT` (`code` in `INTRO.EXE`, `EOB.EXE` and EOB2's `START.EXE`: 43, 43 and 44
  functions with the timer handlers, the AdLib driver and 10–15 KB of buffers, `94` §6);
* the six graphics drivers: one segment, DS = CS, a slot table at offset 3, data in code (`96` §6) *(inferred to be
  assembler)*;
* EOB2's overlay manager (`ovrcode`), Borland's own assembler;
* code segments that keep their data in the code segment as the drivers do (candidates: EOB1 `seg21`, `seg40`).

That leaves about **2,300 functions for C** before WP3's classification (2,875 less 410 in the drivers, 130 in the
assembler regions and 33 in `ovrcode`). 885 functions occur in more than one program (`derived/re/matches.tsv`).
`INTRO.EXE` and `EOB.EXE`, built by one compiler, probably share whole modules *(inferred from the matches; WP3
checks)*. Variant: EOB1 GOG, the one-byte crack of `96` Y5.

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| Z1 | **Hash gate**: every target program is built from its C modules (compiled by the original compiler with the flags recorded for each module), its remaining assembler modules (UASM, as in Phase 2), C0 and the library from the original objects (Y6), and our linker; the SHA-1 equals the original's. The same holds for the EOB1 GOG variant | `build.py --dec --check`; suite `dec` in `tests/run.py` |
| Z2 | **Every game module accounted for**: each game module (the 243 of the work list, the data modules as WP8 splits them among their owners) is C (code and data), or assembler by origin (WP3's evidence recorded), or C with a listed residue: each residue function with its reason and its last difference | `tools/dec/status.py` → `docs/data/phase3_status.tsv`; residue in `docs/data/phase3_residue.tsv` |
| Z3 | **Data in C**: every byte of the game's DGROUP and far data is defined in the module that owns it, C or assembler. No catch-all module of game data is left (`dgroup`, `dgroup2` …, `fardata`). In C, string literals are literals, and pointer-valued data are initialisers that name their targets. This decides Y4's data residue in the C modules | `status.py`; the emitter's report |
| Z4 | **Readable**: in C modules, no function, global or type keeps an address-generated name (`f_0cf7_0007`, `d_5a4d`). The records the game keeps in arrays (characters, items, monsters, maze blocks, wall sets …; list per game in §6) are struct types the code uses. Fields and locals are best effort (`unk0E`), and counted. G5 sets the bar | `tools/dec/lint.py` |
| Z5 | **Dual-target**: every C file also compiles with clang (C11) in `dt.h`'s host mode without errors. Borland-only constructs (pseudo-registers, `asm`, `__emit__`, port I/O, interrupts, `MK_FP`) occur only through `dt.h`'s macros, in functions marked platform-bound. Warnings are counted per module for Phase 4 | `lint.py --host` |
| Z6 | **Still shiftable**: the four padded builds of Y3, built with the C modules (pad objects instead of the assembler's pad switches), pass the 15 replays as in Phase 2: pad2 and pad16r against the golden sidecars, pad16 and pad16+pad2 against the timing twin | `tests/run.py --rebuilt build/dec-pad16` … |
| Z7 | **One source for shared code** (best effort): a module that two programs share under one compiler (`INTRO.EXE`/`EOB.EXE`) is one C file; across compilers, one C text wherever it matches both | `status.py` counts |

Z1, Z2, Z3, Z5 and Z6 are hard criteria. Z4 is hard for the names of functions, globals and types (G5) and best
effort below that. Z7 is best effort.

## 4. Design decisions

* **The module is the unit of the build; the function is the unit of work.** A module enters the hash build only
  as a whole. Borland compiles a call to a far function of the same module as `push cs; call near` (4 bytes, `91`
  §5) and a call to another module as a far call (5 bytes). TLINK rewrites that far call at most to `nop; push cs;
  call near` (`96` §6). Either way, one module split over several objects gets other bytes. The work inside a module
  goes function by function: the compare loop (WP2) pairs each C function with the original's and reports each
  function's difference within seconds.
* **Where the C lives.** `derived/dec/<game>/<program>/<module>.c`, one file per module, named as in `derived/asm/`
  (8.3 names, as the DOS compilers need). Modules that two programs share are kept once in
  `derived/dec/<game>/common/`. Headers (types, globals, prototypes) go in `derived/dec/<game>/include/`. Each
  program has a `modules.tsv` listing every game module with its state, compiler, flags, owner of its data and
  notes. The states are `asm` (not started), `c-code` (code in C, data still in assembler), `c`,
  `c+residue` and `asm-origin`. Unlike `derived/asm/`, the C is hand-written source and is committed (G3).
  The portability header `dt.h` is the project's own work and goes to `src/dualtarget/` (GPL-3.0-or-later):
  Phase 4 needs it too.
* **Address tags.** Every function and global definition in C carries its original address in a fixed comment
  form, `/*@ 0cf7:0007 */` (`/*@ o2106:0c77 */` in an overlay). The compare loop, the name sync and the status
  read it, and the Ghidra view can go to it.
* **Names stay in the database.** The assembler modules and the Ghidra view need the same names as the C, so the
  database stays their registry (`names.tsv`, and hint rows `name`, `94` §4). `tools/dec/names.py sync` writes the
  names of tagged C definitions as hint rows, `check` fails when C and database disagree, and `rename` changes an
  identifier in C files, headers and hints at once. The emitter writes symbols that C modules define or use with
  Borland's leading underscore. A rename changes no byte, except where the compiler orders variables by their
  names (BSS, below); the hash gate catches that. Style: `lowerCamelCase` functions and variables, `CapitalCase`
  types, `UPPER_CASE` macros and constants, English. This is close to ScummVM's names, which makes the two easy to
  compare.
* **The C build.** `build.py --dec` is Y6's build (`--lib original`), except that every module whose
  `modules.tsv` state is `c-code`, `c` or `c+residue` is compiled from `derived/dec/` instead of assembled. The
  emitter still generates the assembler of every module, and Phase 2's gates (Y1–Y6, `build.py --check`) stay green
  throughout. The generated assembler of a converted module stays as a reference.
* **Compile host: headless DOSBox-X** (`tools/build/dosrun.py`). Measured on 2026-11-07, one compile of a small
  file took 1.1 s with TC++ 1.00, 1.1 s with BC++ 2.0 and 1.6 s with BC++ 3.1, DOSBox-X's start included. WP1
  therefore batches files per run, runs several DOSBox-X processes side by side, and caches each object by the
  hashes of compiler, flags, source and included headers. No DOS host of our own is needed. If the permuter (WP10)
  ever needs thousands of compiles an hour, a resident DOSBox-X loop is the next step.
* **Compiler and flags per module.** The program's compiler and Phase 0's flags are the default. A module of
  Westwood's library may have been compiled once and linked into a later game as an object. WP3 therefore finds
  the compiler of each module (TC 1.0, TC++ 1.00 and 1.01, BC++ 2.0 in two builds, 3.0 and 3.1 are all installed)
  and the flags that change code: `-r`/`-r-`, `-Z`, `-G`, `-O`, `-a`, `-d`, `-K`, `-N`, `-Y`, `-p`. `modules.tsv`
  records the result. C files have the extension `.c`, so the Borland compilers treat them as C and mangle no
  names.
* **Data in two steps.** *Step 1*: a module's code matches while all its data stays in assembler. String literals
  are declared as `extern char` arrays named by the database. In a large-model program, Borland addresses a literal
  and a DGROUP array the same way (`push ds / mov ax, offset X`); only the fixup's target differs, and the compare
  loop compares targets by address. *Step 2*: the module takes over its data. The library's objects declare
  `_DATA` and `_BSS` with word alignment even when they are empty (`96` §6, WP10), and an empty declaration in the
  wrong place moves the next byte. A compiled game module is expected to do the same (the pilot checks), so even
  step 1 needs each module's data in its own file at its link position (WP8). TLINK lays out each segment's
  contributions in module order (`96` §6), so module *k*'s `_DATA` and `_BSS` follow module *k*−1's. Within a
  module, Borland is expected to write the initialised data in definition order, then the literals as one pool
  (`s@`), then the BSS in an order its symbol table sets *(expected; WP7 confirms each)*.
* **BSS order.** TC++ 1.x orders uninitialised variables by a hash of their names, and BC++ 2.0 is reported to do
  the same (`95`, Keen and nixheb). WP7 finds the order function by experiment, and `bssorder.py` checks a
  module's names against the order the original needs and proposes the smallest renames. If no readable set of
  names fits, the module's BSS goes into one-variable objects linked right after it, the technique `95` reports
  from nixheb's EOB2 tree (a method, not their code). These objects carry no code and land in the same place.
* **Residue.** A function that still differs after two documented rewrites (and a permuter run, once WP10 has
  built one) becomes residue. WP10 chooses the mechanism by experiment: inline assembler in the C function,
  `__emit__` bytes, or the whole module staying assembler with its C beside it. Each residue function is listed
  with its reason and its last difference.
  As best effort, it also gets a non-matching C version that a `--dec-nonmatching` build runs through the replays.
  That build is shiftable, so a different size is no problem, and the version is input for Phase 4.
* **Variants are patches, as GOG made them.** The crack turns one `je` into `jmp short` (`96` WP9). No natural C
  gives exactly those bytes with the dead code kept behind them. The C stays the CD's, and the linker applies the
  `variant` hint row to the compiled bytes at its module-relative address. It fails when the bytes there are not
  the CD's.
* **Shiftable C.** C objects carry a fixup for every address, so a C module can move anywhere. The pad points
  become small pad objects: a segment of the module's name and class, linked just before it, and one between C0's
  data and the game's. `--pad16`, `--pad2`, `--pad16r` and `--twin16` do with them what they do now (Z6).
* **Dual-target rules** (Z5, `90` Phase 3). Fixed-width typedefs (`s8 u8 s16 u16 s32 u32`); under Borland, `s16` is
  `int`, so the code is the same. `FAR`, `NEAR` and `HUGE` are macros, empty in host mode. Port I/O, interrupts,
  pseudo-registers and far pointer construction go only through `dt.h`'s macros, in functions marked `DT_PLATFORM`.
  Those functions make up Phase 4's list of things to replace. A construct that is there only to match gets a
  `/* match: … */` comment, so a reader knows not to "fix" it.
* **Drafts and references.** The Ghidra view (`94` WP9) gains `view.py decompile`, whose draft C per function is
  the starting point (kept in `build/dec-draft/`, never committed). ScummVM 2026.4.0 (the pinned sparse checkout,
  GPLv3) is the behavioural reference for names, record layouts and meanings. Each name taken from it is recorded
  with its source. No ScummVM code or comments are copied into `derived/`, which is not under the GPL (`90` §4
  Phase 0). `nixheb/eob2-sources` is not read while it has no licence (G4).
* **Tools** go in `tools/dec/` (GPL-3.0-or-later): `cc.py`, `objdiff.py`, `match.py`, `scaffold.py`, `names.py`,
  `fields.py`, `bssorder.py`, `lint.py`, `status.py`, `permute.py`. Unit tests compile small synthetic C files and
  are skipped when the compilers are not installed. No game data is involved.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Compile host**: batch compiles in headless DOSBox-X through `dosrun.py`, several runs side by side; compiler and flags per module from `modules.tsv`; object cache keyed by the hashes of compiler, flags, source and headers; compiler messages mapped back to file and line. Self-test: Phase 0's fingerprint probes (`build/fp100/`, `build/fp20/`) give the same objects, plus a BC++ 3.1 probe for `CHGEN.EXE` | `tools/dec/cc.py` |
| WP2 | **Compare loop**: read a compiled object (`tools/re/omf.py`: SEGDEF, PUBDEF, EXTDEF, LEDATA, LIDATA, FIXUPP) and the original module (database, or its UASM object); pair functions by address tag; decode both with capstone, align them by instruction, and compare opcodes, operands and each fixup by what it names (database name of the original's target against the object's external or segment and offset), instead of masking. Report per function: identical, or the number of differing instructions and the size difference, with a side-by-side listing. `match.py <program> [module] [function]` runs compile and compare in one step | `tools/dec/objdiff.py`, `tools/dec/match.py` |
| WP3 | **Classification**: for each module and function, compiled C or assembler, from Borland's prologue and epilogue and register discipline, compiler helper calls (`LXMUL@`, `SCOPY@` …), jump encodings, against assembler idioms (`xlat`, `loop`, string instructions, DS = CS, data in code, `ret n`). Also: calling convention (caller cleanup or `pascal`); compiler per module, tried with every installed compiler; the flags, by probe C written for the idioms found; module identity across programs (all functions of a module matching one module of another program, in order); and the module boundaries inside the small-model `_TEXT` of `START.EXE` and `SETUP.EXE` (word-aligned data runs, which functions use which data) | `modules.tsv` per program, columns in the work list |
| WP4 | **Scaffold and names**: `scaffold.py <program> <module>` writes the starting C file: the module's functions in order with address tags; prototypes and `extern` declarations for every symbol it uses, with names and, where known, types from the database; the Ghidra draft and the original listing per function as reference. It never overwrites a file. `names.py sync/check/rename` as in §4. The emitter writes C symbols with the leading underscore | `tools/dec/scaffold.py`, `tools/dec/names.py`, `emit.py` |
| WP5 | **Build integration**: `build.py --dec [--check]`, the Y6 build with C modules compiled from `derived/dec/`; link-map entries for C objects (their segments, the order of publics that sets an overlay's stub entries, the empty `_DATA`/`_BSS` declarations placed as TLINK places them); pad objects for `--pad16`, `--pad2`, `--pad16r` and `--twin16`; `--variant` as a link-time patch; suite `dec` in `tests/run.py`; unit tests | `build.py`, `link.py`, `tests/run.py`, `tests/unit/test_dec.py` |
| WP6 | **Pilot**: EOB1 `START.EXE` (18 functions, TC++ 1.00 small model) and EOB2 `SETUP.EXE` (46 functions, BC++ 2.0 small model) wholly in C, code and data, Z1–Z6 for both. This settles on a small scale the module boundaries inside `_TEXT`, the literal pool, the order of data and BSS, the flags, the residue mechanism (WP10) and the first `dt.h`. Results: a rate (functions per working day), the share of functions that resist, and a re-estimate of §7 | two programs in C; calibration report in §6 |
| WP7 | **Data order model**: probe files for each compiler show where and in which order initialised data, statics, literals and uninitialised data go; duplicate literals (`-d`), alignment (`-a`), `far` globals (class `FAR_DATA`), communal variables against `_BSS`. The BSS order function of TC++ 1.00, BC++ 2.0 and 3.1, found from probe names, implemented and tested against the probes; the one-variable-object fallback | `tools/dec/bssorder.py`; rules in §6 |
| WP8 | **Data partition**: the emitter splits the game's data modules (`dgroup`, `dgroup2`, `fardata` …) into one data file per owning module at its link position, still byte-identical, so Phase 2's gates keep passing. The cut points come from which module uses each run, the word alignment of each module's declarations (a zero byte before an even start), literal pools (strings that one module alone uses) and BSS runs. A new hint row `dataowner<TAB>addr<TAB>module<TAB>evidence` decides what no rule does; a run left over stays in a residue data file with its reason. After this, step 2 of a module touches two files | `emit.py`, `derived/asm/…/<module>_d.asm` |
| WP9 | **Names and types**: map ScummVM's EOB code to the binaries: functions by behaviour, call structure and the tables `propagate.py` already matched; records by field use. `fields.py` collects base-plus-displacement accesses per pointer source into field tables, starting from the record arrays that Phase 2 found (`96` §6). Per-game `types.h` holds the structs, which go into the Ghidra view as well (`view.py import` with types) | `tools/dec/fields.py`, `derived/dec/<game>/include/types.h` |
| WP10 | **Residue and permuter**: try the residue mechanisms on functions that resist: (a) inline assembler (TC++ 1.00 runs modules with `asm` statements through TASM, `-B`: check that the result keeps the compiler's encodings; whether BC++ 3.1 needs TASM for them); (b) `__emit__` where the compiler has it, with symbolic fixups where possible; (c) the module stays assembler with its C beside it. Choose by experiment and record. Optional: `permute.py`, random rewrites that keep the semantics (declaration order, `register` hints, loop forms, inverted conditions, temporaries, expression order), scored by `objdiff.py`, in parallel batches. The `--dec-nonmatching` build for the residue functions' C | `tools/dec/permute.py`, `docs/data/phase3_residue.tsv` |
| WP11 | **EOB1**: `INTRO.EXE` and `EOB.EXE` in the order of §7; shared modules once in `derived/dec/eob1/common/`; the GOG variant | M3: Z1–Z6 for EOB1's programs |
| WP12 | **EOB2 `START.EXE`**: for each function it shares with EOB1, EOB1's C is tried first under BC++ 2.0 (one text where it matches both); `ovrcode` stays assembler | Z1–Z6 for EOB2's programs |
| WP13 | **EOB3 `CHGEN.EXE`**: all 132 of its shared functions are also in EOB2's `START.EXE` (91 in EOB1 as well) and are tried with EOB2's C first; BC++ 3.1's flags from WP3; TLINK 5.1's far-call rewrite stays the linker's (`96` §6), so the C keeps far calls | M4 (with WP12): Z1–Z6 for `CHGEN.EXE` |
| WP14 | **Assembler modules made readable**: names, equates (ports, driver slots), record offsets and comments as database rows (`comment<TAB>addr<TAB>text`, `equ` rows) that the emitter writes; the drivers' slot table and its ABI (`20` §4) documented in their source. The generated assembler is still never edited by hand (`96` D1) | hint rows, `emit.py` |
| WP15 | **Dual-target**: `dt.h` with typedefs, `FAR`/`NEAR`/`HUGE`, port I/O, interrupts, pseudo-registers, far pointers, and a host mode; `lint.py` with Z4's name check, Z5's host compile (clang `-std=c11 -fsyntax-only`), Borland-only constructs outside `dt.h`, and `match:` comments counted; run in suite `dec` from the first C module on | `src/dualtarget/dt.h`, `tools/dec/lint.py` |
| WP16 | **Hand-off and documentation**: per program, the list for Phase 4: platform-bound functions (ports, interrupts, timer and keyboard handlers, overlay manager hooks, the drivers' ABI), 16-bit assumptions (lint warnings), residue; status in this document; `00`, `90`, `derived/README.md`, `tools/README.md` | input to Phase 4 |

## 6. Status

**Started 2026-11-07**: the owner took the recommended answers to G1–G6 (§8) the same day. **Pilot done the same
day** (below): `START.EXE` and `SETUP.EXE` are built from C, identical, and still shiftable; WP4's `scaffold.py`
followed. **WP3 done the same day** (below): every game module classed, the assembler ones recorded in `modules.tsv`.
**WP8 done for EOB1 the same day** (below): `EOB.EXE`'s and `INTRO.EXE`'s data in one data file per owning module,
still byte-identical. **WP9's types for EOB1 the same day** (below): seven records in `types.h`, their tables one
datum each in the assembler, every field access of the code on a field. **WP11 (EOB1) started the same day**
(below): the first shared modules in C in both programs, with the first residue function (WP10). **EOB1's first
100 functions the same day**, G6's second calibration point: 1 % resist, the budget stands (WP11 below).

Baseline: 243 game modules, none in C; 2,875 functions, 56 of them named; 17,883 unsure words in the game modules
(Y4's residue, `96` §6).

Records for Z4 known so far (Phase 2's findings, `96` §6, and WP9's):

* EOB1: WP9's seven records in `derived/dec/eob1/include/types.h` (below): the party, items, item types, monsters,
  monster properties, maze blocks and spells; besides them the monster proximity tables (`329Bh`, `32C3h`);
* EOB2: the party members' records (159h bytes each at `DGROUP:E608h`), the 10-byte records of `ovl01` at
  `DGROUP:A360h`, the monster proximity table (`30E6h`), the wall dimension data (`EoB2DscDimData1` at
  `DGROUP:0092h`);
* both: items, monsters, wall sets and the level script state, by ScummVM's model (`20` §8, WP9).

### Pilot (WP6): calibration report, 2026-11-07

**Result.** EOB1 `START.EXE` and EOB2 `SETUP.EXE` are built from C. WP3 cut each one's `_TEXT` into two game
modules (hint rows `module`). The C module holds the game's menus with all their data: `start` (TC++ 1.00, `-ms`)
and `setup` (BC++ 2.0, `-ms -O -G`). The other module is assembler by origin: `probes` and `bios`, the same video
probes in both games. They have register arguments, carry-flag results, near code pointers in a probe table, and a
frame pushed in one routine and popped in another; `modules.tsv` records the evidence.

| Criterion | Pilot |
|---|---|
| Z1 hash gate | `build.py --dec`: `START.EXE` with 1 of 40 modules in C and 38 library objects, `SETUP.EXE` with 1 of 62 and 60, both identical. The GOG variant builds from C with a link-time patch since `ovl03` (WP11) |
| Z2 accounted for | `status.py`: 4 of 243 game modules (2 `c`, 2 `asm-origin`); 24 functions in C |
| Z3 data in C | both C modules define all their data. `_DATA` and `_BSS` are identical, the literals are literals and the pointer tables name their strings. The C fixes Y4 residue the assembler kept: START's `modeName` holds three pointers that the assembler writes as numbers (unsure words), so its PAD2 build points them at the wrong bytes. The C's PAD2 build differs from it in exactly those three words, and the C's are right |
| Z4 readable | `lint.py`: no address-generated name; every function and global named, one record type (`struct VideoInfo`) |
| Z5 dual-target | `lint.py --host` (clang 23.1.4, C11, `-Wall`, against `src/dualtarget/`): no errors, 1 warning (a `char` subscript in START's `main`); 9 functions `DT_PLATFORM`; 1 `match:` comment |
| Z6 shiftable | pad objects in place of the assembler's pad switches: each C module plus its pad object gives the same bytes as its padded assembler, except the three words of Z3 (PAD2 builds of START). The other ten programs' padded builds are byte-identical to Phase 2's, so their replay results stand. The nine replays that run a pilot program (EOB1's eight, which start at `START.EXE`, and `eob2-setup`) pass with all four: pad2 and pad16r against the golden hashes, pad16 and pad16+pad2 against the timing twin (36 runs, about 12 minutes) |
| Z7 shared code | the shared code is the assembler pair `probes`/`bios`. `struct VideoInfo` is declared in both C files, and a shared header waits for a second user |

**What the pilot settled** (rules now in the tools and tests):

1. **BSS order** (WP7, `bssorder.py`). TC++ 1.00 and BC++ 2.0 walk their identifier hash table, bucket 0 to 1023,
   each bucket in definition order. With n = strlen, the hash is `((k << 6) + word(s[0..1]) + (word(s[n-2..n-1]) << 3))
   & 0x3FF`, the character itself for n = 1. k = n for TC++ 1.00 and n + 1 for BC++ 2.0, which counts the NUL; the
   hash routines are at TCC.EXE file offset 2A5C4h and BCC.EXE 44C49h. BC++ 3.1 lays the BSS out in reverse
   definition order. BC++ 2.0 puts static locals first, in definition order, before the hashed globals. Checked
   against 56 TC++ and 9 BC++ test compiles and both pilot modules; the one-variable-object fallback was not needed.
2. **Data order**: initialised data in definition order, then the module's literal pool in order of first use.
3. **Register allocation** (BC++ 2.0 `-O`): variables declared `register` get SI and DI first, by use count with
   ties in declaration order; automatic ones come after them (`tests/unit/test_dec.py`). `register` parameters
   are loaded at entry.
4. **Expression forms**:
   * `if ((x = f()) == K)` compares AX; an assignment and then a test compares the register variable;
   * `!f()` of a `char` function gives `cbw; or ax, ax`, `f() == 0` gives `or al, al`;
   * `(82 - (int)strlen(s)) / 2` with `<string.h>` gives the same code as the original's call of an undeclared
     strlen.
5. **Jump optimisation**:
   * under BC++ 2.0 `-O`, a jump to the next instruction marks identical tails in both branches of an if/else,
     merged by cross-jumping (`drawBox`, 0000:087A);
   * without `-O` (START), TC++ 1.00 keeps jump chains, and its `continue` in `while (1)` jumps to the loop's end,
     so START's `main` has the original's `goto`.
6. **Emitter, for C modules**:
   * a library object's fixup that names its own segment gets a label in that module (`own_label`). C0's
     `InitStart`, `InitEnd`, `ExitStart` and `bdata@` sit at the first byte of the game's `_BSS`, where only the game
     module had a label, and a C module has none;
   * an operand that is a code address in a DGROUP-looking place takes an `offset` hint row (START's `hookInt2f`
     sets INT 2Fh to DS:`nullHandler`).

   The generated assembler of all twelve programs stays identical.
7. **The work list's function count** includes the dead stack cleanup after each call of `exit` and START's jump
   chain, which `cfg.py` takes as function entries (11 in SETUP's `main`, 2 in START's). Matching counts the C
   functions.

**Residue (WP10)**: not exercised: no function resisted. The mechanism is chosen when the first one does.

**Calibration.** 24 functions in C, 5,830 bytes of code and 2,742 bytes of data; none resisted (0 %). Once
SETUP's flags were known, six of its 22 functions still differed. Each difference was a register choice or an
expression form, and a test compile of the rule fixed it (items 3 to 5). The pilot took under two
hours of wall-clock on 2026-11-07, tools included: `cc.py`, `objdiff.py`, `match.py`, `bssorder.py`, `lint.py`,
`status.py`, `dt.h` and the build integration. The pilot's functions are small-model text UI, of a size like the
large programs' (about 240 bytes on average in SETUP, 200 in `EOB.EXE`) but without records, far data or overlays. Its rate
therefore does not carry over to EOB1, and the plan's budget stays until the second calibration point, EOB1's
first 100 functions (§7, G6). G6's stop rule is not met: 0 % resisted, and no rate projects past the budget.

**Open from the pilot**:
* `scaffold.py` (WP4) followed the pilot, whose names went into `hints.tsv` by hand. It writes a module's
  externs, data and functions with their address tags, the original's instructions and the Ghidra draft. It keeps
  the dead cleanup after a call of `exit` and the labels the code falls into within the function before them: on
  `SETUP.EXE` it finds the 22 C functions of the 33 entries `cfg.py` lists. A scaffold compiles as written.
  `names.py check` passes for both programs;
* clang is used from the LLVM installation: `tools/toolchain.lock` pins archives under `tools/external/`, and a
  system install does not fit it;

### WP3: classification, 2026-11-07

`tools/dec/classify.py` classes each function and game module as compiled C or assembler from the database
(`cfg.py`). It writes each module's evidence, compiler signature and identity in the other programs to
`docs/data/phase3_classes.tsv`. Probe compiles with the three compilers fixed the rules (in the tool's docstring):

* TC++ 1.00 and BC++ 2.0 write `push bp; mov bp, sp` in every function, so in EOB1 and EOB2 a function without
  it is assembler. BC++ 3.1 `-O2` leaves it out.
* Assembler evidence:
  * register arguments;
  * carry-flag results;
  * DS loaded from CS, and CS: data other than Borland's switch tables;
  * `xlat`, `lahf`/`sahf`, `loop` outside the sparse switch's search;
  * a prologue that saves AX, BX, CX or DX;
  * one-pass assembler jumps (a near jmp a short one reaches, `nop`);
  * string instructions under TC++ 1.00 and BC++ 2.0 (they copy structures with `SCOPY@`).
* Not evidence:
  * `81 /r iw` with a small immediate: the compilers write `and`, `or` and `xor` that way;
  * the `nop; push cs; call near` that TLINK writes for a far call into the same segment, in overlays too;
  * capstone's register lists, which miss the ES that `les` writes and show `cwd` as `cdq`.
* Fragments, not functions: the dead rest after a call that does not return, a dead epilogue after an endless
  loop (of an `interrupt` function too), jump stubs, labels the code falls into, and loop tails that jump back
  into the function before them.

| Verdict | Modules | Functions | |
|---|---|---|---|
| C | 157 | 1,847 | the C to write (WP11–WP13), with the pilot's two |
| asm, asm?, asm* | 63 | 1,001 | assembler by origin: `asm-origin` rows, with the evidence (`classify.py --write`) |
| mixed | 8 | 23 | reviewed: two library modules found in all four programs (a far block copy, a VGA status poll), assembler |
| unclear | 4 | 4 | nothing but a fragment: library modules too short for `libmatch.py` (MIN_LEN 6), OVERLAY.LIB's `OVRHP` (one `retf`) in `EOB.EXE`, `INTRO.EXE` and `CHGEN.EXE` and CHGEN's `WRITEU` (`jmp ___write`); its `READU`, the same, is among the asm rows |

With these rows `status.py` counts 77 of 243 modules accounted for, 26.8 % of the bytes. The large programs link
`C0L.OBJ` and `CL.LIB`, so they are large model (`-ml`). The signatures of the C modules (stack cleanup after
calls, jumps to the next instruction):

* **EOB1 `EOB.EXE`**: its own modules pop CX (`-G-`) and have no `return` jumps (`-O`). The library modules it
  shares with the other games (`seg22`–`seg55`) clean up with `inc sp` twice (`-G`).
* **EOB1 `INTRO.EXE`**: `-G` throughout, the overlay included.
* **EOB2 `START.EXE`**: `-O -G` throughout, as in `SETUP.EXE`.
* **CHGEN**: its own modules (`ovl01`–`ovl03`, `seg02`, `seg04`) pop CX and keep jumps to the next instruction
  and jump chains: BC++ 3.1 without `-O`. Its C modules from `seg05` on clean up with `inc sp` twice; 37 of its
  modules share functions with EOB2's `START.EXE`, 18 of them wholly: EOB2's BC++ 2.0 `-G` objects.

TC++ 1.00 `-G` also cleans up with `inc sp` twice, so the signature does not tell which compiler built the shared
library modules: matching decides it (EOB1's first library module). 69 rows of the table name a module of another
program that has all their functions (`matches.tsv`) and as many: §7 step 5(a) writes the C of each such module
once.

Open from WP3:
* `libmatch.py` could place one-instruction library modules (a lone `retf`, a `jmp` to a matched public) by
  their neighbours; the four rows say what they are meanwhile;
* the model's data size per module (near or far pointers as parameters) is left to matching: `les`/`lds` counts
  are in the table.

### WP8: data partition for EOB1, 2026-11-07

`tools/dec/datapart.py` gives each data label of a program an owner. Its rows, `module` rows in `hints.tsv` between
generated markers, cut the data modules (`dgroup`, `fardata`). The emitter writes each owner's data as a data file
`<module>_d.asm`, linked right after the module. Step 1 of a module (code in C, data in assembler) swaps only
`<module>.asm`; `build.py --dec` drops the data file once the module's state is `c`. Both programs stay
byte-identical, the GOG variant too. Their padded builds (`pad16`, `pad2`, `pad16r`, `pad16`+`pad2`, `twin16`)
are byte-identical to Phase 2's, so Y3's replay results stand. The rules, in the tool's docstring:

* The namers of a label are the modules whose code names it. A label that only data names (a string in a table
  of pointers) takes the namers of the labels that name it.
* Owners follow the link order: TLINK lays out each segment's contributions in object order. A dynamic program
  over the labels in address order picks the owners that cost least:
  * an owner that does not name a label costs 1;
  * a module without code (an empty code segment, a C file of tables) costs 0.5;
  * a label nobody names costs nothing and goes to the module after it;
  * a change of owner at an odd address costs 3, as `_DATA` and `_BSS` are word aligned.
* The overlays' code lies apart from the resident code, so only their data says where TLINK had them. Their place
  is the one where the data costs least: first as a block, then each overlay alone.
* A hand-made row `dataowner<TAB>addr<TAB>module<TAB>evidence` overrides the rules.

| | `EOB.EXE` | `INTRO.EXE` |
|---|---|---|
| data labels (DGROUP, far segments one each) | 1,770 | 539 |
| owners, rows | 40, 72 | 17, 22 |
| data-only modules (no code) | `seg02`, `seg19`, `seg39`, `seg41` | `seg02`, `seg18`, `seg20` |
| labels a data-only owner does not name | 824 | 291 |
| labels another owner does not name | 18 | 7 |
| overlays in the link order | `ovl01`–`ovl07` after `seg20`, before `seg21` | `ovl01` after `seg03`–`seg05` (a tie), before `seg06` |
| `dataowner` rows | none | 2 |

Findings:

* **Tables and globals files.** `seg02` is the game's file of tables and globals in both programs. In `EOB.EXE` it
  holds 470 `_DATA` labels (the ScummVM tables `EoB1…`), 283 `_BSS` labels and four far segments. Many modules use
  them, out of link order. `seg39` and `seg41` play the same part for the Westwood library modules.
* **Overlays.** In `EOB.EXE` the overlays' data and BSS lie between `seg20`'s and `seg21`'s. One label decides
  between `seg20` and `seg21`–`seg23` (cost 430 against 431): `seg21`'s only `_DATA` label follows `ovl07`'s data.
  The emitter now orders the objects by their pieces: a module moves before the first module whose piece must follow
  its own. A data file stays glued to its module.
* **INTRO's two rows.** The rules gave INTRO's run of 202 labels at `DGROUP:112Fh` to the library's assembler module
  `seg19`, which names them, and so put the main module `seg03`'s data after it. `EOB.EXE` has the same run in
  `seg02`, far from the same library module (its `seg40`). Two `dataowner` rows put the run back in `seg02`.
* **Alignment gaps.** A one-byte zero gap at an odd address before a module's data is the linker's alignment, not
  data: the emitter leaves it out of the pieces (the byte after C0's `_DATA`).
* **Far pointers into an overlay.** `ovl04`'s table of far pointers to its own functions now lies in its own data
  file. The assembler writes such a pointer against the overlay's segment, not its public name. `link.py` now gives
  such a pointer the stub entry too, as TLINK did.
* **Work list.** `worklist.py` counts a data file with its module, and a module's bytes are now its code and its
  data. The work list loses `EOB.EXE`'s `dgroup` and `fardata` and `INTRO.EXE`'s `dgroup`. It gains the six
  data-only modules that own data, C files to write too: `seg02`, `seg39` and `seg41` in `EOB.EXE`, `seg02`,
  `seg18` and `seg20` in `INTRO.EXE`. `EOB.EXE`'s `seg19` owns nothing and stays out. 246 game modules now;
  `status.py` counts 77 accounted for, 26.9 % of the bytes. `scaffold.py` reads the data file with the module.

Open from WP8:
* EOB2 `START.EXE` done with WP12 (below); CHGEN when WP13 starts;
* `objdiff.py` compares a module's data against `<module>_d.obj` once the first module takes its data over (WP11);
* the trailing byte of a module whose data ends at an odd address stays in its piece. Matching decides whether it
  is data or the linker's gap.

### WP8 for EOB2 `START.EXE` (WP12), 2026-11-08

`datapart.py eob2/start --write`: 1,904 data labels, 54 owners, 236 rows, no `dataowner` rows. No data module is
left: `dgroup`, `dgroup2` and `fardata` are all owned (Z3). The program stays identical, and its five padded builds
are byte-identical to Phase 2's (Y3's replay results stand).

* **Westwood's library is a library.** `_OVRTEXT_` lies between `SEG21_TEXT` and `SEG23_TEXT`, and `START.EXE`'s
  `_DATA` has a second run, `dgroup2` (`DGROUP:61B4h`–`6692h`), after OVERLAY.LIB's `OVRHALT` (its empty `_DATA`
  at `61B4h`) and before the C library's data. It holds the data of `seg23`–`seg72`: the driver's slots
  (`DGROUP:6556h` on), `curDim` (`6298h`, initialised to -1), the memory messages. So `seg23`–`seg72` and the
  assembler of `_TEXT` (`code`) are Westwood's library modules, which TLINK took from a `.LIB` after
  OVERLAY.LIB's; `seg01`–`seg21` and the overlays are the game's objects. The emitter now orders the objects with
  the empty pieces too (`_piece_order`): `OVRHALT`'s empty `_DATA` at the start of `dgroup2` puts the overlay
  manager's modules before `seg23`. A first attempt kept `dgroup2` whole, wrongly.
* **The overlays' data comes first**: `ovl01`–`ovl13` before `seg01` (cost 394 against 397.5 after `seg01`).
  `seg01` is the main module (`__ovrbuffer` is its first datum), and the overlays' labels fill `DGROUP:0091h` to
  `1CC2h` before it.
* Data-only owners: `seg02`, `seg20`, `seg40`, `seg61` (740 labels they do not name); 24 labels go to another owner
  that does not name them.

### WP9: EOB1's record types, 2026-11-07

**Result.** `derived/dec/eob1/include/types.h` holds EOB1's seven game records, the C types for WP11's modules.
`EOB.EXE`'s `hints.tsv` has an `object` row for each table of them. `fields.py --check` holds the header and the
rows to the code: 806 field accesses of the C-origin modules, none off a field.

| Type | Size | Object in `EOB.EXE` | Accesses | Fields seen | Layout from |
|---|---|---|---|---|---|
| `EoBCharacter` | 0F3h | `party[6]`, `DGROUP:F580h` | 485 | 36 of 40 | ScummVM's reader of original saves |
| `EoBItem` | 0Eh | `ase_Items[500]`, `8DD0h` | 144 | 11 of 11 | the same |
| `EoBItemType` | 10h | `ase_ItemTypes[60]`, `A9F0h` | 27 | 10 of 13 | the same; 60 fill the space up to the next datum (the loader reads a count) |
| `EoBMonsterInPlay` | 1Ch | `ase_Monsters[30]`, `8A82h` | 40 | 15 of 22 | the same, EOB1's form |
| `EoBMonsterProperty` | 1Bh | `EoB1MonsterProperties[22]`, `1A3Bh` | 31 | 13 of 15 | ScummVM's conversion of EOB1's table; 22 up to the next table |
| `LevelBlockProperty` | 9 | `ase_LevelMap[1024]`, `B894h` | 55 | 4 of 4 | Phase 2 (`96` §6), ScummVM's names |
| `EoBSpell` | 13h | `EoB1SpellProperties[53]`, `1344h` | 24 | 7 of 7 | ScummVM's count and sound offset, the code for the rest |

Besides these, `EoBDice` (3 bytes, inside the monster properties) and `Item` (a 16-bit item index).

How:

* **Field tables.** `fields.py` (new) walks every function of the game's modules block by block and tracks what
  each register holds: a scaled index, a table address plus such an index, or a pointer loaded from a global, a
  parameter or a local. It collects the base-plus-displacement accesses by source. Strides and table starts gave
  the record sizes. ScummVM's reader of original saves (`readOriginalSaveFile`) and its conversions of EOB1's
  tables gave the fields. The spell record is EOB1's own, of which ScummVM keeps only the sound. It holds three far
  code pointers: one that starts the spell, one for a flying object's end, and one for the end of an effect.
* **Object rows.** A row `object<TAB>addr<TAB>length<TAB>Type[count]<TAB>evidence` makes a table one datum for the
  emitter. No label lies inside it, and a reference into it is the object's label plus the distance:
  `[bx+d_f59b]` became `[bx+party+27]`. So a C module can define the table as one variable while assembler modules
  still refer into it. In `EOB.EXE`'s assembler 19 files changed (1,144 lines out, 658 in). The bytes and WP8's
  partition (all 72 rows) stayed the same. A name inside an object, or an object across two pieces, stops the
  emitter.
* **`DT_SIZE`** (`dt.h`) checks a struct's size at compile time under Borland. Turbo C++ 1.00 accepts an array of
  -1 elements without a word, so the failing length is 0, which it rejects (probed).
* **The check.** `fields.py --check` reads `types.h`: offsets from the fields' sizes, checked against the comments
  and `DT_SIZE`, nested structs and arrays expanded into leaves. It then judges every access of a C-origin module
  into an object. The access must start a field (only the high word of a long or a far pointer may lie inside
  one), be no wider than the field, and use the record's stride or that of an array around the field. Counted
  are DS's (and SS's) accesses through a stride or a table address, the absolute ones, and those through a pointer
  in which the function stored an element's address. The first false mismatch was a switch table in the code
  segment. A wrong layout shows: merging the two hit-point bytes into one word gives three mismatches.
* `scaffold.py` declares an object the module defines or uses with its type, and includes `types.h`.

Open from WP9:

* function names: G5 requires them as each module goes to C. WP11 names them module by module from ScummVM's code
  (`names.py sync`), and lint's Z4 holds them;
* typed pointers beyond those stored in memory (parameters such as `EoBMonsterInPlay FAR *m`) come with the C;
* `INTRO.EXE` uses none of these records and has no object row; EOB2's `types.h` comes at WP12 (its party record is
  159h bytes);
* the Ghidra view does not have the types yet (`view.py import` with types).

### WP11: EOB1 in C, done (2026-11-08, M3)

**So far.** Fifteen modules that `INTRO.EXE` and `EOB.EXE` share byte for byte are in C, once each in
`derived/dec/eob1/common/`, 29 modules of `EOB.EXE` alone, its `main` and `runGame` among them, and three of `INTRO.EXE` alone, `seg02` (its tables), `seg03` (its `main`) and `ovl01` (the introduction). Every module of both programs is now C, residue or assembler by origin (Z2). Both
programs build identical with them (Z1). That is 607 functions of `EOB.EXE` (of 808) and 98 of `INTRO.EXE` (of
228). Three functions are residue (`decodeImage`, in both programs, `processButtonList` and `keyMoveHighlight`), and one
`_BSS` (`seg02`'s).

**M3 met** (2026-11-08): Z1–Z6 for EOB1's three programs. Z6 with the C modules: the four padded `--dec` builds
of `START.EXE`, `INTRO.EXE` and `EOB.EXE` pass EOB1's eight replays, pad2 and pad16r against the golden sidecars,
pad16 and pad16+pad2 against the C's timing twin `build/dec-twin16` (32 runs of 32), and the twin's records equal
Phase 2's assembler twin (`build/asm-twin16`) in all eight. One link fix came first: compiled C (`random.c`) calls
`F_LDIV@`, the second public TC++ 1.00's `H_LDIV` has at `LDIV@`'s address, which the emitted library module did
not export, so the padded builds (which link the emitted library, not the object) left it unresolved. `emit.py`
now writes every public a library object has at the address of another of its labels as an alias label with its
`PUBLIC` (`lib_aliases`: `F_LDIV@`, `F_LXMUL@`, `PADD@`, the heap check entries, `__OVRBACKLINK__` ...); no
byte changes, both programs stay identical.

| File | `EOB.EXE` | `INTRO.EXE` | Functions | State |
|---|---|---|---|---|
| `page.c` | `seg26` | `seg08` | `pageOdd`, `pageEven`, `copyPage` | `c` |
| `block.c` | `seg27` | `seg09` | `copyBlock` | `c` |
| `wait.c` | `seg29` | `seg10` | `waitFrames`, `waitFrame` | `c` |
| `font.c` | `seg33` | `seg13` | `loadFont`, `setFont`, `textWidth`; `curFont` (its BSS) | `c` |
| `crit.c` | `seg34` | `seg14` | `hardHandler`, `installHardHandler` | `c` |
| `retrace.c` | `seg35` | `seg15` | `detectRetrace` | `c` |
| `random.c` | `seg38` | `seg17` | `randRange` | `c` |
| `video.c` | `seg53` | `seg29` | `getVideoMode`, `setVideoMode`; the module's data and BSS | `c` |
| `memory.c` | `seg24` | `seg06` | `memAlloc`, `memFree`, `memRealloc`, `memMaxFree`, `memError`; its data | `c` |
| `image.c` | `seg42` | `seg21` | `readFile`, `loadImage`, `decodeImage`, `setDecodeBuf` | `c+residue` |
| `dim.c` | `seg32` | `seg12` | `drawShape` and five other drawers, `setScreenDim`; the current region (BSS) | `c` |
| `file.c` | `seg49` | `seg25` | `fileOpen`, `fileRead`, `fileWrite`, `fileSeek`, `fileClose`, `fileErrorBox` and 25 others; the module's data and BSS | `c` |
| `text.c` | `seg55` | `seg31` | `printMessage`, `printLine`, `setTextDim`, `clearTextBox`, `drawTextBoxFrame` and 4 others | `c` |
| `gfxslots.c` | `seg39` | `seg18` | data alone: the graphics driver's 47 slots at `DGROUP:802Ah` (the game's font, pages, memory functions and the mouse's state buffer for the driver; the driver's functions, eight slots unused) | `c` |
| `libvars.c` | `seg41` | `seg20` | data alone: the library's globals (the error handlers, the font's size, `gfxMode`, `gfxDriver`, the text box, the decoding buffer, the mouse) | `c` |
| `eob/ovl03.c` | `ovl03` | | the game's start, an overlay: the item definitions, the shapes of items, decorations and portraits, the GUI colours, the title screen, the main menu and the manual's word question (`loadItemsAndDecorationsShapes`, `initGameData`, `checkPassword` and 8 others); its data: four CGA colour maps in far segments of their own (`far068` to `far071`), the shape tables, the menu and the manual's words; GOG's crack is a link-time patch | `c` |
| `eob/ovl04.c` | `ovl04` | | a level's loading and the saved game, an overlay: the decorations, door and monster shapes, the wall tiles, the block properties, `LEVEL<n>.INF` with its monsters and timers, the levels left in `LEVELS.TMP` (LCW-packed) and `EOBDATA.SAV` (`loadLevel`, `assignWallsAndDecorations`, `saveGame`, `loadGameFromMenu` and 19 others); its data: the door and monster shape tables, the save's parts; `seg02_d`'s per-level CGA colour maps (`far058`, `far059`), read from level 1 (`cgaLevelMappingIndex[currentLevel - 1]`: an offset hint for `name-1`) | `c` |
| `eob/ovl05.c` | `ovl05` | | the 3D view, an overlay: the walls of the 18 visible blocks as VMP tiles (`generateBlockDrawingBuffer`), their clipping (`setLevelShapesDim`), then far to near the decorations, items, doors (four kinds by level), monsters, flying objects and teleporters (`drawScene`, `drawSceneShapes` and 16 others); its data: the view's tables (ScummVM's `EoB1Dsc*`), the teleporter's sparkles in a far segment. `ovl06` points into it: `npcPresets[-n - 1].name` reads as `flightObjX + 1`, an offset hint for `d_7298-241` (the emitter takes biases down to -256) | `c` |
| `eob/seg13.c` | `seg13` | | the level's scripts and the clicked walls: `runLevelScript` and the 26 INF opcodes of ScummVM's `EoBInfProcessor` in their EOB1 form (`oeob_eval_v1`, a stack machine over a jump table of 38 cases), `moveParty`, `specialWallAction` with its 7 wall handlers (doors, levers, niches), `openDoor`, `closeDoor`, `processDoorSwitch`; its data: the handlers' and the opcodes' tables (`auto` arrays copied with `SCOPY@`), static copies of two door tables, the messages | `c` |
| `eob/ovl02.c` | `ovl02` | | the camp menu (ScummVM's `runCampMenu`, here the click handler `clickedCamp`) and its dialogues: `runMemorizePrayMenu`, `scribeScrollDialogue`, `selectCharacterDialogue`, `confirmDialogue`, `displayTextBox`, `dropCharacter`, the menus' buttons (`initMenu`, `drawMenuButton`, `releaseButtons`); its data: the menus, the spell tables (ScummVM's `EoB1NumSpells*`, `EoB1SpellLevels*`), 36 button definitions in a far segment, the BSS of the spells' menu. `quitGame` does not return, so the analysis counts 17 functions, the C 16 | `c` |
| `eob/ovl06.c` | `ovl06` | | the NPC encounters (ScummVM's `npcSequence` and `runNpcDialogue`, here one function per encounter) and their dialogues: `runDialogue`, `npcJoinDialogue`, `prepareForNewPartyMember`, `initNpc`, `healParty`, `resurrectionSelectDialogue`, the "MORE" button (`displayWaitButton`); the portal (`seq_portal`, `crossFadeRegion`), Xanathar's death (`seq_xdeath`), `playFinale`, `displayParchment`; its data: the nine NPC presets, the dialogue buttons, the portal sequence, the strings. `seq_xdeath` does not return, so the analysis counts 33 functions, the C 31 | `c` |
| `eob/ovl01.c` | `ovl01` | | the character generator (ScummVM's `CharacterGenerator`): `startCharGen`, `createPartyMember`, the race, class and alignment menus, `faceSelectMenu`, `statsAndFacesMenu`, `viewDeleteCharacter`, `generateStats`, `modifyMenu` and `modifyStat`, the party's first items and spells (`giveDefaultItems`, `initMageSpells`); its data: 41 button definitions, their bodies and labels in three far segments, the stat tables (ScummVM's `EoB1Chargen*`), the menus' masks, the class items. The analysis takes a jump inside `createPartyMember` for a function and counts 36, the C 35 | `c` |
| `eob/ovl07.c` | `ovl07` | | the camp's rest (ScummVM's `GUI_EoB::restParty`): `restParty` (the hours, the spells memorised, the clerics' healing spells cast on the most injured, poison and food), `getCharacterWithLowestHp`, `updateRestTime`, `restCheckMonsters`, `checkSpellsToLearn`, `displayWarning`; its data: the five strings after `restParty`'s initialiser of `crs` | `c` |
| `eob/seg12.c` | `seg12` | | the spells (ScummVM's `magic_eob.cpp` and the spell book of `gui_eob.cpp`): `castSpell`, `startSpell`, the sparks (`sparkEffectDefensive`, `sparkEffectOffensive`), the explosions (`explodeObject`, `drawExplosion`, `drawVortex`), `launchMagicObject`, `magicObjectDamageHit`, the spells' start, hit and end callbacks, `removeCharacterEffect`, the spell book (`useMagicBookOrSymbol`, its tabs, list and scrolls); its data: the spark, explosion, missile and cone of cold tables, the messages | `c` |
| `eob/seg01.c` | `seg01` | | `runGame`, `setHandItem`; its data | `c` |
| `eob/seg02.c` | `seg02` | | the tables (`screenDims`, `fileData`, the character generator's strings, `EoB1SpellProperties`, `monsterProps`, the wall and decoration maps, the shape coordinates), the literal pool, the far data (`cgaLevelMapping`, `itemNames`, `menuStrings`); its `_BSS` stays assembler | `c+residue` |
| `intro/seg02.c` | | `seg02` | data alone: the frame style, the screen regions, the file library's 204 files and their names (the start of `EOB.EXE`'s `seg02`) | `c` |
| `intro/seg03.c` | | `seg03` | `main`, `initSystem`, `quitGame`, `defaultQuitHook`, `allocFailure` (as `EOB.EXE`'s `seg03`, for the introduction: it loads the sound bank and runs `EOB.EXE` with `execl` after `runIntro`); its data and BSS | `c` |
| `intro/ovl01.c` | | `ovl01` | the introduction, an overlay (ScummVM's `EoBIntroPlayer`): `runIntro`, `openingCredits`, `tower`, `orb`, `waterdeepEntry`, `king`, `hands`, `waterdeepExit`, `tunnel`, the transitions (`whirlTransition`, `boxMorphTransition`, `crossFadeRegion`, `copyBlurRegion`, the unused `rowWipeTransition`), `loadBitmap`, `playSound`, the timer's wait; its data: the crowd's and the avalanche's tables, the credits' files | `c` |
| `eob/seg03.c` | `seg03` | | `main`, `initSystem`, `quitGame`, `defaultQuitHook`, `allocFailure`; its data and BSS | `c` |
| `eob/seg04.c` | `seg04` | | `getTextInput`, `rollDice`, `loadEoBBitmap`, `printShadedText` and 24 others; its data and BSS | `c` |
| `eob/seg05.c` | `seg05` | | the monsters: their moves, wandering, flight and turns, their close and distance attacks, the damage they take, their death and placement (`updateMonsters`, `walkMonster`, `monsterCloseAttack`, `inflictMonsterDamage`, `initMonster`, `findBlockMonsters` and 30 others), and `updateScriptTimers`; its data: 17 tables, read at twelve raw offsets (hint rows) | `c` |
| `eob/seg06.c` | `seg06` | | the characters' rules (saving throws, modifiers, hit points, experience, thac0; -O -Z); its tables, which the code reads at nine raw offsets (hint rows) | `c` |
| `eob/seg07.c` | `seg07` | | the click handlers of the play field and the inventory, the keyboard's moves and the main loop (`clickedCharNameLabelRight`, `clickedSceneDropPickupItem`, `keyPickupItem`, `processKeyboardInput`, `startGame` and 30 others); its data: two CGA colour maps in far segments of their own (`far062`, `far063`), tables read at three raw offsets and the far pointers' two zero offsets (hint rows) | `c+residue` |
| `eob/seg08.c` | `seg08` | | the items: their queues (rings through `prev` and `next`), the inventory's drawing and clicks, the item names, the objects in flight, potions and wands (`setItemPosition`, `printFullItemName`, `launchObject`, `usePotion`, `useWand` and 15 others); its data: the suffix and effect strings and the slot tables; the item names are `seg02`'s far segment `far060` (hint rows) | `c` |
| `eob/seg09.c` | `seg09` | | the game's button sets (`gui_setPlayFieldButtons`, `gui_setInventoryButtons` and 4 others); its data: the 94 buttons (`Button[94]`, an object hint) and the eight tables of them | `c` |
| `eob/seg10.c` | `seg10` | | the party's and the monsters' small rules (`testCharacter`, `checkInventoryForItem`, `trySavingThrow`, `turnUndeadAuto` and 22 others); its tables, which the code reads at four raw offsets (hint rows) | `c` |
| `eob/seg11.c` | `seg11` | | the party's fights and gains (`characterAttackHitTest`, `useSlotWeapon`, `inflictCharacterDamage`, `recalcArmorClass` and 16 others); its data, read at two raw offsets (hint rows) | `c` |
| `eob/seg14.c` | `seg14` | | the timers (`updateTimers`, `setCharEventTimer`, `timerSpecialCharacterUpdate` and 16 others, the flying objects' flight among them); its data: the 16 timers (`Timer[16]`, an object hint) | `c` |
| `eob/seg15.c` | `seg15` | | the simple menus (`simpleMenu_setup`, `simpleMenu_process` and 4 others); its data and BSS | `c` |
| `eob/seg16.c` | `seg16` | | the party's portraits: the status frame, the bars of hit points and food, the face, the hands and the inventory and stats page (`gui_drawCharPortraitWithStats`, `gui_drawWeaponSlot`, `gui_drawHitpoints` and 5 others); its data: 17 position and colour tables, two read at raw offsets and a slot number that looked like an offset (hint rows) | `c` |
| `eob/seg17.c` | `seg17` | | Westwood's button list (`Button` in `types.h`): `addButtonToList`, `findButton`, `insertButton` and 9 others | `c` |
| `eob/seg18.c` | `seg18` | | the buttons' processing and drawing (`processButtonList`, `drawButton` and 3 others; -O -Z); its data and BSS | `c+residue` |
| `eob/seg20.c` | `seg20` | | `loadSoundData`, `playSoundEffect`, `queueSoundEffect`, `queueSoundEffectHere`; its data | `c` |
| `eob/seg31.c` | `seg31` | | `drawRect` | `c` |
| `eob/seg37.c` | `seg37` | | `printInt` | `c` |
| `eob/seg43.c` | `seg43` | | `printLong` | `c` |

**Calibration, the second point (§7, G6).** With `text.c`, `EOB.EXE` has 102 functions in C (16,031 bytes of
code): EOB1's first 100. One of them resists (`decodeImage`, residue): 1 %, under G6's 10 %. They took about five
hours of wall-clock on 2026-11-07, WP11's tool changes included: some 3.3 KB of code an hour. EOB1 has 205,162
bytes of code left in modules of state `asm` (560 functions of the work list, 533 of them in `EOB.EXE`), about 62
hours at that rate. These first modules are Westwood's library and small game modules; the game's own code,
with its records, far data and overlays, will go slower. Even ten times slower, the rest is about 620 hours,
some 3.7 PM, inside `90`'s 4–7 PM for EOB1. G6's stop rule is not met, and the budget stands.

Found on the way:

* **Flags.** Westwood's library modules (the modules the two programs share) are compiled with `-ml -O -G`. `-G`
  gives the `inc sp; inc sp` cleanup of a one-word call, and `-O` gives the reuse of AX and the jump
  optimisation. The game's own modules clean up with `pop cx` (no `-G`; WP3's signatures).
* **Segment names.** In the large model Turbo C++ names a module's code segment after its file, in upper case
  (`seg33.c`: `SEG33_TEXT`). The emitter now writes the game's code segments so (`SEG33_TEXT`, `OVL01_TEXT`). The
  four large programs' assembler changed in those names only, and Y1 stays identical.
* **Shared modules.** `common/uses.tsv` lists the program modules each common file is. `build.py --dec` and
  `match.py` compile it under each module's name (`cc.py` jobs take a name, which is part of the cache key). Its
  tags give `EOB.EXE`'s addresses. `names.py` moves them to `INTRO.EXE`'s through the two modules' generated
  assembler, which differs only in the names of the symbols (`twin_map`), and `sync` names both programs. Only
  `INTRO.EXE` and `EOB.EXE` share modules: EOB2's and EOB3's copies of the library were compiled again, and one
  module of 32 lines (`EOB.EXE` `seg37`) is common to all three games.
* **Data files.** `objdiff.py` compares a module's data with its WP8 data file (`seg33_d.obj`). `curFont`, a far
  pointer, is an `object` row of type `u8 FAR *`, so the other modules' references to its segment word read
  `_curFont+2`.
* **Residue (WP10), the first.** `loadFont` has a `jmp short $+2` (1a47:013b) after its last check. Turbo C++
  1.00 `-O` leaves no such jump for any of 19 forms of the C: `goto`, `else`, empty `else`, `||`, `&&`, inverted
  conditions and labels. Two other such jumps in `EOB.EXE` (`seg12`, `seg55`) look like the same thing. Mechanism
  (b) settles it: `DT_JMP_NEXT()` (`dt.h`) is `__emit__(0xEB, 0x00)` under Borland, which needs `<dos.h>`, and
  nothing in host mode. The function is in `docs/data/phase3_residue.tsv`, which `status.py --check` now holds to
  the `c+residue` states. (Undone with `text.c`: the jump comes from cross-jumping, see the text box below;
  `loadFont` is plain C, and `DT_JMP_NEXT()` is gone.)
* **A far function's address.** Taken in its own module, it is `push cs` when the function is defined before the
  use. The original has the segment fixup (`mov ax, seg hardHandler; push ax`) of an external, which Turbo C++
  writes when a prototype comes before the definition (`crit.c`).
* **Helper names.** Turbo C++ 1.00 calls its long helpers `F_LDIV@` and `F_LXMUL@` in the large model, and the
  library objects the program links export the same code as `LDIV@` and `LXMUL@`. `objdiff.py` takes the
  library's publics for such names (`linkmap.json` `libobjects`): one place with two names.
* **Register allocation.** Turbo C++ puts a parameter that is not declared `register` in SI or DI by itself when
  the function uses it in a loop. `randRange` matches only with its retry loop written as
  `while ((r = ...) > hi) ;`, which keeps `hi` on the stack as the original does.
* **BSS order.** Turbo C++ lays out a module's BSS by its symbol hash (`bssorder.py`, WP8), so the names decide
  the order. The names of `video.c`'s BSS (`currentDrive`, `outRegs`, `inRegs`) give the original's order.
* **Twins with an entry more.** One program may have a code label more inside a function (an address its code
  takes). `twin_map` pairs the code labels apart from the instructions and leaves `EXTRN` and `PUBLIC` lines out.
* **Far pointers by parts.** Turbo C++'s `MK_FP` is `_seg` arithmetic, so the segment and the offset are
  separate words: `free(MK_FP(FP_SEG(hdr), 15 - n))` pushes the segment from memory before it computes the
  offset, as the original does. Such functions are `DT_PLATFORM`; host mode declares `MK_FP`, `FP_SEG` and
  `FP_OFF` as functions of the platform layer (`host/dos.h`), and Borland's heap in `host/alloc.h`.
* **Strings of dead code.** `memory.c`'s data has an empty string and a `"\\"` after the error message that no
  code uses. Turbo C++ `-O` drops code after a `return` and keeps its strings, so two unreachable calls after
  `memError`'s `return` give them.
* **Residue, the second.** `decodeImage` sign-extends the compression byte to a long (`cbw; cwd`) and switches on
  AX through a jump table. Turbo C++ 1.00 folds every cast through a long that was tried (12 forms) and compiles
  a switch on a long to a search loop. `DT_SWITCH_CWD(e)` (`dt.h`) loads e into AX, writes the `cwd` with
  `__emit__` and switches on `_AX` (mechanism (b) again).
* **Screen regions.** `dim.c` draws shapes through the graphics driver's slots relative to a `ScreenDim`
  (`types.h`, ScummVM's name): 22 at DGROUP:009Fh in `EOB.EXE`, 4 at DGROUP:01B4h in `INTRO.EXE`. The slots
  (DGROUP:8046h + 4 k) are the plain shape (31), flipped (24), remapped (36, 37; slot 35 sets the table),
  blended to a level (21, 20; not called in EOB1) and the clip rectangle (28). `objdiff.py` took the last
  parameter's name for an external pointer to a function with named parameters, so the calls through it
  differed in their fixups; it now reads `(FAR *name)(...)` first.
* **The game's flags.** `seg04`, the first game module in C, is `-ml -O`: 23 of its 28 functions matched in the
  first form, the rest after two changes to the C. `ScreenDim`'s fields are signed: its drawers subtract them
  as `int` (`sub si, ax`, not a copy through DX). In a function that calls nothing Turbo C++ keeps a third
  parameter in DX by itself (`clampWrap`'s `lo`). `quitGame` does not return, so the analysis takes the
  epilogue after `quit`'s call as a function of its own (082c:0a5b): the module counts 29 functions, the C 28.
* **The gap after an odd module.** Turbo C++ aligns each module's `_DATA` and `_BSS` to a word, so after a
  module of odd length the linker leaves a zero byte. WP8 gave that byte to the module's data file (`seg04`'s
  data is 69 bytes and its file 70); the C has 69, and the next module's data file, declared `BYTE`, would
  move. The emitter now declares a data file's `_DATA` and `_BSS` that start at an even address `WORD`, as the
  compiler's are (75 declarations in `EOB1`'s two programs; both stay identical), and `objdiff.py` takes a
  C segment one byte shorter than the file, word aligned, as equal when that byte is zero.
* **The file library.** `file.c` is Westwood's file library: a table of 204 `FileData` records (`types.h`, 13h
  bytes: name, size, the copy in memory, the disk or the PAK, the read position, flags) at DGROUP:01FFh in
  `EOB.EXE`, the files inside PAK files, the files kept in memory, and the prompts for a disk. Its 31 functions
  matched; `fileRead` and `fileWrite` step a far pointer by its parts and are `DT_PLATFORM`. Its two far pointers
  and four longs are `object` rows, as `curFont` is: `seg03` and five overlays read the segment words of
  `errorFont` and `curPalBuf`, which the C build could not link while they were labels of their own. Its data is
  the first in C with far pointers (`fileErrors`, 20 relocations): the link map lists their relocations under the
  data file (`seg49_d`), and `build.py --dec` now gives a taken data file's relocations to its C module, at the same
  offsets (the C's data is the same bytes). Host mode got
  `<dir.h>` (`getdisk`, `setdisk`), `strupr` in `<string.h>` and `chsize` in `<io.h>`. Turbo C++ 1.00 was
  unpacked without its installer, as BC++ 2.0 was, so `cc.py` gives it the `SYS\` folder for `<sys/stat.h>`.
* **Turbo C++'s registers.** SI and DI go first to the variables declared `register`, by their (loop-weighted)
  use, and to the others after them; a function that calls nothing can keep a third in CX. Within a module a
  call to a function defined earlier is `push cs; call near`, to a later one a far call. `-O` merges equal tails
  of a function (a `jne` to a `jmp short` to a shared `return 0`), and it knows what a register holds: after
  `x = cur` it loads AX alone, so the original wrote `fileData[e].pos = cur; return cur;`. A far pointer stepped
  as `MK_FP(FP_SEG(p), FP_OFF(p) + n)` computes the offset first, `(char FAR *)p + n` the segment first.
  `*(order + j + 1)` folds the 2 into the displacement, `order[j + 1]` increments and scales.
* **BSS names, the constraint.** The hash (`bssorder.py`) reads a name's length, its first two characters and
  the one before its last: `file.c`'s eleven BSS names (`textBoxInit`, `fileStarts`, `handleTable`,
  `returnDisk` and the others) are chosen among the fitting ones so that they ascend from the module before. A
  pointer initialised `= NULL` goes to `_DATA` (`errorBoxSave`).
* **Twins whose data files differ.** Two size words of `EOB.EXE`'s table equal the offsets of labels and are
  emitted as `dw offset`, so the two programs' data files of `file.c` differ in their lines. `names.py`'s
  `twin_map` then pairs the data labels by their offsets in the module's data (`data_by_offset`).
* **A table of an assembler module.** `fields.py --check` counted a `cs:` jump table of `ovl06` and a table of
  the assembler module `code` (whose DS is its CS) as an access to `FileData`. It now takes the segment of each
  module's accesses apart and leaves those of assembler modules out.
* **The text box.** `text.c` is Westwood's text box: a region of `screenDims` made the box (`setTextDim`, which
  keeps the old region's colours and text position in its record), `printMessage`, which breaks a string into
  words and lines that fit, with control codes (0Dh a new line; 02h, 06h the colours, 09h a column, 13h spaces
  up to a column, each with the next byte; bit 7 ends the string), `printLine`, which scrolls a full box by a
  line (after `pageBreakFunc`, while `allowPageBreak`), and the frame of a box in 8 x 8 tiles. All 9 functions
  matched; its globals are the assembler module `seg41`'s. `ScreenDim`'s words at 0Ch and 0Eh are the column and
  the line (`types.h`; ScummVM names them the other way round). `pageBreakFunc` and `boxFrameShapes` (then `frameTileShapes`) are
  `object` rows.
* **Jumps to the next instruction, explained.** `printMessage` has the third `jmp short $+2`, and the C gives it:
  `-O` merges equal tails (cross-jumping), and when a branch ends in the same statements as the branch after
  it, the first copy becomes a jump to the second, which is the next instruction. There, the branch of a full
  word ends in `word[len] = c; len++;` as the plain character after it does. `loadFont`'s jump is the same:
  `memFree(buf); buf = 0;` in the `if` of a short read and again in the `else` after it. Turbo C++ merges a copy
  only when an unconditional jump follows it directly, not a label: the `if` before such a jump needs an empty
  `else` (`printLine` has one as well). A source macro that expands to nothing would leave the same `else`.
  `loadFont` is plain C again (`font.c` is `c`), and the residue table keeps `decodeImage` alone.
* **The buttons' data.** `seg09`'s 94 records are ScummVM's `buttonDefs` (`initButtonData`) in the same order,
  each with its callback: the order names 25 click handlers of other modules (`clickedCharPortraitDefault`,
  `clickedSpellbookList` …), which `seg09.c` tags. A record is 3Ch bytes: ScummVM's `extButtonDef` at 34h and
  `arg` at 38h. Two records have y = 94h, which the emitter took for the offset of `takenString`.
* **Names of 32 characters and more.** Turbo C++ 1.00 keeps the first 32 characters of a symbol, the
  underscore counted, so ScummVM's `calcNewBlockPositionAndTestPassability` and
  `gui_drawAllCharPortraitsWithStats` compiled to a cut name that the assembler modules calling them could not
  link with. `seg10.c` names them `calcNewBlockPosTestPassability` and `gui_drawAllPortraitsWithStats`, and
  `tools/dec/lint.py` now fails an identifier over 31 characters. The same lint run found a field named
  `enable` (Borland's interrupt call, a platform name): the flying object's field is `enabled`.
* **The timers.** `seg14`'s data is Westwood's timer table, 16 records of 10h bytes (`Timer` in `types.h`: a far
  callback, the interval and the next run in the game's ticks, a parameter, a second one and the flag), in
  ScummVM's `setupTimers` order. The door timer reads its step from its own record's second parameter, and
  `seg11` keeps an original slip: `inflictCharacterDamage` tests the address of `effectsRemainder` against 0
  where it means `effectsRemainder[3]`, which the C repeats.
* **Far data.** Turbo C++ 1.00 puts each `far` global of a module in a segment of its own, `<MODULE><n>_FAR` (class
  `FAR_DATA`, the global at offset 0), in the order of definition. `seg07`'s two CGA colour maps are the emitter's
  `far062` and `far063`; `objdiff.py` now pairs the C's far segments with the original's by their order
  (`far_segments`, a count that differs fails), and a hint row with a target (`offset 0acd:0fcd 2069:0000`) makes the
  original's `mov ax, 0` of a far pointer's offset an offset into that segment. The dec build renames the C's
  segments to the original's (`build.py dec_far_renames`, in the same order) before it links, since the link map
  places `far062` and `far063`. Without the renaming the C's `SEG075_FAR` and `SEG076_FAR` went last, 16 bytes
  later. `seg08` reads another module's far data (`itemNames`, `seg02`'s `far060`). The assembler writes the
  segment (`mov word ptr [bp-8], far060`), the C a symbol in it (`seg _itemNames`). `objdiff.py` now compares
  such a fixup by its paragraph, as it does for code segments (`is_far`).
* **The GOG variant in C.** `ovl03`'s `checkPassword` holds the crack's byte (o2106:0c77). `build.py --dec --variant
  eob1-gog` compiles the CD's C and the linker patches the compiled `je` to `jmp short` (`dec_variant_patches`: the
  `variant` row's `(74 -> EB)` at its offset in the module's code segment; `link.py` fails when the bytes there are
  not the CD's). A `--dec` run over all programs builds the variant too. Both releases build identical (Z1).
  An overlay's stub lists its entries by name (`linkmap.json`), so all eleven functions are public, as the
  original's stub has them.
* **Byte tests.** On an `unsigned char`, `!(x & 7)` and `!x` widen the byte to a word
  (`mov al; mov ah, 0; or ax, ax`). `(x & 7) == 0` and `x == 0` keep the original's `test byte` and `cmp byte`.
  On a `char`, `!x` gives `cbw; or ax, ax`. This decided `useWand`, `launchObject` and
  `gui_processWeaponSlotClickRight` (`seg08`). A character's `disabledSlots` is read with `cbw` there and in
  `seg16`, so the C casts it to `s8`.
* **Register variables, the order.** Turbo C++ 1.00 gives SI and DI first to the locals declared `register`, in
  the order of declaration, then to its own choice among the others: of two plain `int`s it took the one declared
  last for SI (`findFreeMonsterPos`, `killMonster` in `seg05`). It also prefers a parameter declared `register`
  to a local and a busy stack variable to a counter, so where the original has a local in SI and a parameter in
  DI the C declares the local `register` and the parameter plain (`updateMonsterTryCloseAttack`,
  `findBlockMonsters`, `updateMonsterTryDistanceAttack`). Between two `register` locals the declaration order is
  not the rule either: `ovl04`'s nested loops took SI for the inner counter in `loadDecorations` and for the outer
  one in `unpackLevelTempData`, each matched by swapping the two declarations. Plain locals take their stack
  slots in declaration order from BP-2 down, arrays below them (`loadLevel`'s 20 `int`s and its table of three
  loaders, which an `auto` initialiser copies with `SCOPY@`). A function that calls nothing gets a third register
  variable in CX (CL for a `char`): a third `register` local in the C (`completeDoorOperations` in `ovl04`,
  `assignVisibleBlocks` and the two `generateVmpTileData` in `ovl05`); `_CX` would fail Z5.
* **Calls forward in an overlay.** TLINK 3.0 writes a far call from an overlay into the same overlay as `nop;
  push cs; call near`, without an entry in the overlay's fixup list (`ovl04`: `loadBlockProperties` calling
  `restoreBlockTempData`, the save and load calling `completeDoorOperations`); the resident segments keep their
  far calls. `tools/build/link.py` does so for every overlay, as it did for TLINK 5.x everywhere.
* **Where the compiler forgets ES:BX.** After an `if` whose body is a block it reloads a far pointer
  (`les bx`) at the join; after `if (...) return;` or `continue;` it does not. `seg05` has both shapes, and the
  reload, or its absence, tells which the original used. An `if`/`else` whose two arms end in the same
  instructions (a call and the store of its result) becomes one copy and a jump into it; a conditional
  expression keeps two calls (`initMonster`'s hit points). For `flashMonsterShape`'s overlay the conditional
  expression pushed DS once before the test, the original pushes it in each arm: an `if`/`else` of two calls.
  `ovl05`'s `drawFlyingObjects` shows the other side: after `if (scale < 0) continue;` the compiler reloaded the
  object's pointer (`les bx`), the original only its offset (`mov bx`); the original nests the rest of the loop
  in `if (scale >= 0) { ... }`.
* **The INF opcodes (`seg13`).** Each opcode keeps its start in a plain local declared last (the lowest slot);
  a `char` declared after it goes below it. `x = *p; p++;` loads before the increment, `(a = *p++) != k` and
  `switch (*p++)` increment first. The compiler writes `x = cond ? -1 : 1;` through AX, an `if`/`else` stores
  the register directly (`processDoorSwitch`). `if (f()) { ...; return 1; } return 0;` puts `return 0` at the end
  where `if (!f()) return 0;` puts it in front. `++c > 5` compares a copy in AX; `c++; if (c > 5)` compares SI.
  In `oeob_eval_v1` the comparisons read `b == a` (`cmp si, di`): the second value popped is the left operand.
  The two flag cases share one `scriptStack[...] = 1` by the compiler's tail merging, as plain `if`/`else`.
* **The camp menu (`ovl02`).** Turbo C++ gives the stack slots in three groups: the function's own locals in
  declaration order, then the switch's temporary (a function with a `switch` of a jump table keeps the value in a
  slot), then the locals of inner blocks, sibling blocks sharing slots. `clickedCamp`'s three block variables
  (a count, a file handle, a direction) share BP-20h below the temporary at BP-1Eh, `selectCharacterDialogue`
  declares `li` twice in blocks, and `runMemorizePrayMenu` keeps its loop's variables in a block. An `auto` array
  with an initialiser counts as a block's (`scribeScrollDialogue`). A `case` that ends in a block followed by
  `break` keeps its `newMenu = 0` apart, where the `break` inside the block let the compiler merge it with an
  earlier case's. `x = x == 0;` writes a `char` through AX (`gameActive`), a conditional expression through AL. A
  hint row names the word's address, not the instruction's (`offsets.py`): the operand of `mov ax, 0` is one byte
  in, a displacement two. smatch's objdiff compares the unlinked object: a call forward in an overlay (`lcall`,
  which TLINK makes `nop; push cs; call`) and a label's negative bias (`d_fde7-1`) show as differences there and
  vanish in the linked build.
* **The NPC encounters (`ovl06`).** `pageBreakFunc = displayWaitButton;` takes the address of a function of the
  overlay itself: the object has an offset fixup against the code segment and a segment fixup against it, and TLINK
  writes both as the function's stub entry (`ovl06_STUB:00ACh`, entry 28 of `linkmap.json`). `link.py` now does so
  for a segment-relative offset whose target, with the addend the object keeps in place, is an entry's address; the
  test has to count the addend, as Turbo C++ writes a switch table's offsets that way and the code segment's start
  is the first entry's address. The encounters are one function each, as the original has them, and a `case 6`
  before `case 5` in `npcSequence` keeps the code's order. Each loop's continue (`if (!itm) continue;`,
  `if ((c->flags & 1) == 0) continue;`) reloads what the test read, where an `if` around the body reused the
  register; `highlight--; if (highlight < 0)` tests the register again where `--highlight < 0` used the flags. A
  pointer assigned in both arms of an `if` computes the target first (`resurrectionSelectDialogue`), a conditional
  expression last. `healParty` keeps its two `i++` apart only as two `else` arms.
* **The character generator (`ovl01`).** Its tables stand in the data in the order of the functions that use
  them, so the C defines each just before its function, and `faceSelectMenu`'s `auto` initialiser (`SCOPY@`'s
  source) comes before the `static` portraits table it declares after it. A `default:` that ends in a nested `if`
  falls through to the end of the switch, and `-O` then merges an earlier case's `done = 1; break;` into its last
  statement; an explicit `break;` after the `default:`'s code keeps the case's own copy (`modifyStat`). The
  original's `cmp si, 2; je; jmp short` before a search loop is an `if (slot != 2) store; else { loop; store; }`
  whose two stores the compiler merged (`giveDefaultItems`). The limits of the hit points are the stat arrays'
  seventh words, which other modules call `dstMonsterIndex` and `monstersHit`: the C writes
  `chargenMaxStats[6]`, the bytes are the same.
* **The rest (`ovl07`).** The overlay's stub has an entry for each of its six functions, so all six are public:
  the C linker refuses a stub entry that names no public, and a `static` helper has none. The strings stand after
  `restParty`'s `auto` initialiser (`crs`, `SCOPY@`'s source), so the C declares them `extern` at the top and
  defines them after the functions that use them first. Each character counts its own turns since its last spell
  (`crs`), where ScummVM keeps one count for the party.
* **The spells (`seg12`).** The module is `-ml -O -Z`, like `seg03` and `seg06`: the stores through 
  `activeSpellChar` keep it in ES:BX (`spellStart_aid`, `spellStart_dispelMagic`). ScummVM's 33-character 
  `spellCallback_start_*` and `spellCallback_end_*` are `spellStart_*` and `spellEnd_*` (Turbo C++ keeps 32 
  characters, so `..._invisibility` and `..._invisibility10` collided). The tables the code indexes with a constant 
  base (`EoB1SparkOfX[i]`, `burningHandsShapeIndex[i]`, `firebeamShapes[n - 1]`) needed `offset` hints, whose address 
  is the operand's (the instruction's plus 2), not the instruction's. Two `if`/`else` stores the compiler merged 
  (`magicObjectDamageHit`'s target) forget AL where a `?:` keeps it; `0 - x` gives `xor dx, dx; sub dx, ax` where 
  `-x` gives `neg`. `lint.py` no longer takes a field named like a platform call (`->sound`) for the call.
* **Data alone (`gfxslots.c`, `libvars.c`).** `EOB.EXE`'s `seg39` and `seg41` (`INTRO.EXE`'s `seg18` and `seg20`)
  hold no code: their C files define globals only, each with an initialiser, so all of them land in `_DATA` in
  definition order (Turbo C++ packs them without gaps: `allowPageBreak`'s byte puts `openErrorFunc` at
  8111h). The three `_BSS` globals were renamed to keep the hash order (`curTextColumn`, `curTextLn`,
  `boxFrameShapes`, after `textColumn`, `textLine`, `frameTileShapes`). The assembler modules that read a far
  pointer's two words by their own labels (`driverData`, `overlayTable`, and in `INTRO.EXE` `quitHook` and
  `gfxDriver`) needed `object` rows. `smatch.py` reports `no tagged function` for such a module; its `_DATA` and
  `_BSS` compare equal, and `build.py --dec` is the check.
* **The tables (`seg02`).** `seg02` holds no code: 3 KB of initialised tables, 371 strings and 4 far segments,
  and 209 `_BSS` labels. The strings are literals, since the pool follows the tables in the order of first reference
  (each referenced once). `fileData`'s `dw offset` words are the files' sizes, numbers the emitter took for offsets.
  Keeping the `_BSS` in Turbo C++'s hash order would take over a hundred renames, so it stays assembler: a residue
  row with function `_BSS` and mechanism `c` makes `build.py --dec` assemble that segment alone from the module's
  asm (`dec_bss_residue`, `bss_only`) beside the C object.
* **`INTRO.EXE`'s `main` (`seg03`).** It is `-ml -O -G -Z`, like the library's modules plus `-Z` (one `les bx` for
  two stores through `curPalBuf`). Six of its eight `_BSS` globals needed names in Turbo C++'s hash order, before
  `pageSegments` (16): `curSoundTable` (3), `textModeParm`, `tandyMemParm`, `tandyTopPara` (4, in definition
  order), `ourSoundDevice` and `oldInt3F` (7). Two equal cases (`setPaletteFunc(egaPalette)` for modes 1 and 2) stay
  two: the compiler shares only their call. `smatch.py` reports one fixup: `close(_OvrDosHandle)` loads the
  variable's segment where the original names its group, `_OVRGROUP_`; the group holds that segment alone, so the
  bytes and `build.py --dec` agree. `seg05` writes `tandyTopPara` with a `cs:` override, so the `DGROUP` copy
  `main` passes to `EOB.EXE` stays 0.
* **The introduction (`ovl01`).** 22 functions, -ml -O -G -Z as `seg03`, matched in two rounds. The analysis had
  taken 23 sound numbers (`playSound(6)`: `mov ax, 6`) for offsets into `DGROUP` (`offset DATASEG@+6`); `const`
  rows in `hints.tsv` fix them. `waterdeepEntry` writes `shp[3]` of a `shp[3]` array, as the original does: the
  pointer lands in two locals the code sets later, so the stack frame comes out the same. `introDelay(unsigned)`:
  the original widens the ticks with a zero high word, where an `int` gives `cwd`. `x - 80` on an `unsigned`
  table gives `sub ax, 50h`, on an `int` `add ax, 0FFB0h`. `if (!flag) { while ... }` gives `jne end; jmp test`
  where `if (flag) return;` inverts it.
* **Comparing a `char` with zero.** `x == 0` compares the byte (`cmp byte ptr [bx], 0`) where `!x` widens it;
  `x & k` as a condition tests the byte, `!(x & k)` widens. `ovl05`'s `setLevelShapesDim` and `generateVmpTileData`
  test `wllVmpMap[d] == 0`; `drawFlyingObjects` returns on `!(wllVmpMap[w] == 0 || (wllWallFlags[w] & 0x80))`.
* **The main loop.** `startGame` (`seg07`) does not return: Turbo C++ writes its epilogue after the `for (;;)`, which
  the analysis takes for a function of its own (0acd:0f70), so the module counts 36 functions and the C 35. Functions
  defined after their first call are called far (`setupGameScreen`, `startupNew`); those defined before are called
  `push cs; call near`.
* **Residue, the third.** `processButtonList` (`seg18`) sets `mouseFlagsLeft = release` in the branch of
  the mouse's release (C6h) and again in that of the press (41h), each copy before a jump to the click's
  code, and keeps both; the C6h branch also ends in two jumps there, one of them unreachable. Turbo C++ 1.00
  turns the second copy into a jump into the first and drops the extra jump for every form tried (if/else,
  conditional expressions, gotos, a block-local `release`, which goes to DX, an `if` without `else`).
  `DT_SET_VIA_AX` (`dt.h`) writes the 41h copy through `_AX`, the same code, which the merging leaves apart;
  `DT_JMP_SHORT` writes the jump (mechanism (b)). Two smaller lessons from the same function: `test ax, di`
  (not `test di, ax`) comes from `mask = e; if (cfg & mask)` as two statements, which `-Z` gives with the
  value still in AX; and its three BSS words take `btn` names, which the identifier hash orders
  (`bssorder.py`).
* **Residue, the fourth.** `keyMoveHighlight` (`seg07`) switches on the control mode with two cases that each call a
  function; the original keeps case 0's `pop cx` before its jump to the end, where Turbo C++ 1.00's tail merging jumps
  to case 1's `pop cx` instead, in every form tried (eleven). `DT_BREAK_SHORT` (`dt.h`) writes case 0's break as the
  short jump, so that the compiler sees the case fall through (mechanism (b)). The same merging decided
  `keyMovePortraitHighlight`, where `if (selectedSlot) selectedSlot = 0; else { ... }` keeps the original's two tails
  apart and an early `break` does not.
* **Registers, ties.** Of two `register` variables of equal use, the first declared gets DI (`drawTextBoxFrame`).
  An assignment inside an argument (`f(x1, y1, x2, y2 = e)`) moves its variable ahead of the other: `clearTextBox`
  matches with the statement `y2 = e;` before the call.
* **The game's start.** `seg03` is `EOB.EXE`'s `main`. It reads `START.EXE`'s choices from the arguments (the
  graphics mode, the sound, the mouse, the word `homie`, the video mode to go back to, a Tandy memory figure),
  hooks the overlay manager's interrupt 3Fh (`ovrInterrupt`, `seg36`, asks for the disk with `EOB.EXE` when it is
  gone) and checks the memory. `initSystem` loads the graphics driver (`gfxDriver`, a `GfxDriver` of `types.h`:
  the overlay file and the driver's slots), sets the eight page segments by mode, loads the two fonts, starts the
  file library and the sound; `quitGame` undoes it all. All 5 functions matched. The module names 32 functions
  and globals of other modules through its externs (G5): the keyboard, the timer, the mouse, the Tandy's memory
  and sound chip, the PC speaker, the driver loader, the button hook, and the driver slots 11 (`clearScreenFunc`)
  and 36 (`setPaletteFunc`), read from the EGA driver's table. `quitHook`, `gfxDriver`, `smallFont`, `oldInt3F`
  and `pageSegments` are `object` rows.
* **`-Z` in one game module.** `seg03` is `-ml -O -Z`: register optimisation, which `seg04` has not. The
  original sets two bytes of `curPalBuf` with one `les bx`, where `-O` alone loads the pointer again; with `-Z`
  every other byte of the module stayed the same. Borland C++ 2.0 is further off.
* **Code before a switch's first case.** `initSystem`'s two failures (the fonts, and graphics mode 6) lie between
  the sound switch's comparisons and its cases. Turbo C++ 1.00 lays out a switch's body in place and moves no
  block: probes of the `if`/`else` forms, early returns, a long jump, `-G` and `-Z` all left the comparisons
  after the failures. The C has the failures as labelled statements in the switch before `case 0`, reached by
  `goto` (a `match:` comment). Its two messages are arrays, not literals: the module's literal pool begins with
  the driver files' names after them.
* **Segment fixups compared by their paragraph.** The assembler names a segment (`mov ax, SEG36_TEXT`), the C a
  symbol in it (`seg _ovrInterrupt`, `seg _tandyMemTop` in `seg23`'s code): the same paragraph. `objdiff.py`
  now compares a segment fixup to a code segment, or to a symbol in one, by that paragraph (`linkmap.json`'s
  segments); every C module before stays identical (32 comparisons in four programs). Its tag reader took the
  parameter of `setButtonHook(int unused, void (FAR *hook)())` for the name; it now takes a pointer
  declarator only at the first parenthesis, as `names.py` does.
* **Host mode.** `DT_INTERRUPT` (`dt.h`) stands for the `interrupt` keyword in an interrupt vector's type
  (`void DT_INTERRUPT (FAR *oldInt3F)()`); `host/dos.h` declares `_argv`, `check/` got `<time.h>`. The BSS names
  `oldInt3F` (hash 7) and `pageSegments` (16) give the original's order; 48 bytes after the eight page segments,
  which no code of the programs reads, are `spareBss`.

### WP12: EOB2 `START.EXE` in C, done (2026-11-09)

**So far.** 34 modules of Westwood's library (`seg23`–`seg72`, WP8 above; with its two modules of data alone, `seg40` and `seg61`), the overlays `ovl01`, `ovl02`, `ovl03`, `ovl04`, `ovl05`, `ovl06`, `ovl07`, `ovl08`, `ovl09`, `ovl10`, `ovl11`, `ovl12` and `ovl13` and the game's `seg01`, `seg02`, `seg03`, `seg04`, `seg05`, `seg06`, `seg07`, `seg08`, `seg09`, `seg10`, `seg11`, `seg12`, `seg13`, `seg14`, `seg15`, `seg16`, `seg17`, `seg19` and `seg20` are in C, 742 functions; the others are assembler by origin (`ovrcode`, `ovrdata` and the library's assembler), so all 87 modules are accounted for (Z2); `START.EXE` builds
identical with them (Z1). Borland C++ 2.0 with `-ml -O -G`, as `SETUP.EXE`'s `-ms -O -G`: `-G` makes the
original's `inc sp` twice after a call with one word of arguments. EOB2 shares little code with EOB1: about 100 of
`START.EXE`'s 959 functions have a twin in `EOB.EXE`, most of them in the library modules. EOB1's C, retagged,
matches where the code is the same (`block.c`, `wait.c`). Z7 (one text for both) is best effort: these files are
EOB2's own for now and say where they are EOB1's text. Types in `derived/dec/eob2/include/types.h`.

**Z1–Z6 for EOB2 `START.EXE`** (2026-11-09). All 87 modules are accounted for (Z2): 66 in C, 742 functions, the
rest assembler by origin. Z6 with the C modules: the five padded `--dec` builds (pad16, pad2, pad16+pad2, pad16r,
twin16) are byte-identical to the padded assembler builds, and pass EOB2's five replays of `START.EXE`
(`eob2-camp`, `eob2-combat`, `eob2-ega`, `eob2-intro-full`, `eob2-newparty`): pad2 and pad16r against the golden
sidecars, pad16 and pad16+pad2 against the C's timing twin `build/dec-twin16` (20 runs of 20), whose records equal
Phase 2's assembler twin in all five. Three fixes came first, none changing the identical build: `build.py` now
takes a C module's pads from its data file too (`<module>_d.asm`: EOB2's PAD2 point is in `ovl01_d.asm`); 28
index displacements in `seg05` and `seg14` that the assembler kept as numbers (`[bx+2268h]`, `wllWallFlags[i]`,
and BSS tables) are `offset` rows of `hints.tsv`, as the C names them, so PAD2 moves them in both; and
`pageBreakFunc := displayWaitButton` in `ovl09` stores 25h, the overlay stub's entry 1, which the assembler wrote
as a code label in the overlay (so PAD16 moved it): a `const` row. The padded assembler builds change by these
fixes; they were latent shift errors that no replay reached.

| File | Functions | State |
|---|---|---|
| `seg01.c` | `main`: the settings SETUP wrote (`EOSPREFS.DAT`), the memory needed, `initSystem`, the pages' sizes, the error handlers (three `offset` rows: their offsets carried no relocation), the graphics, the sound, the palette, the mouse, then `runGame` | `c` |
| `seg02.c` | data alone: the game's tables (the screen regions, the file record `fileData` in a far segment, the character generator's tables, the spell lists, the 3D view's maps, the flash overlays, the item shape maps) and its 217 strings as named arrays (`seg20`'s spells and other modules name them; BC++ pools literals after a module's variables, so only `memoryMsg`'s and `setupMsg`'s two are literals); residue: its `_BSS` (357 globals, 33,186 bytes) stays assembler, as EOB1's `seg02`'s: their names do not follow BC++ 2.0's hash order | `c+residue` |
| `seg03.c` | `runGame` (the buffers carved out of page 7: EOB1 allocated them), `setHandItem` (EOB1's `seg01`; a magical item's icon glows through a copy) | `c` |
| `seg04.c` | the small helpers (EOB1's `seg04`): `getTextInput` (the mouse hidden, the cursor blinks by the line's saved background), `rollDice`, the boxes and frames, `loadEoBBitmap` (.CPS only, through the driver's `copyPageFunc`), the shapes at screen coordinates, shaded text, the memory figures, `exitGame` | `c` |
| `seg05.c` | the monsters (EOB1's `seg05`): `walkMonster`, the free places of a block (`findFreeMonsterPos`, `getNextMonsterPos`, `adjustMonsterPos`), `walkMonsterNextStep` (doors opened or broken), the attack modes, the close attack (`updateMonsterTryCloseAttack` with its flash, `monsterCloseAttack` on the front rank, `monsterAttackHitTest`, `monsterCloseAttackHit` with the status attacks) and the distance attack (weapons thrown, spells cast, the mind blast), `updateMonsters` per unit, `killMonster` with its items and experience, `initMonster`, `replaceMonster`, `damageFrontMonsters`, `findBlockMonsters`; `EoBMonsterProperty` in `types.h` complete (`EoBDice`, the remote weapons, `typeFlags`, `experience`, `decorations`) and `EoBMonsterInPlay`'s bytes 18h-1Dh; five `offset` rows (two far tables at offset 0, two tables read with the index less one); a one-case `switch` compiles as `cmp ax`, where an `if` compares the byte | `c` |
| `seg06.c` | the characters' rules (EOB1's `seg06`): saving throws, the strength and dexterity modifiers, thac0, turning undead; EOB2's hit points by class type (`generateCharacterHitpointsByLevel`, `getModifiedHpLimits`, the limits), 12 `offset` rows for the tables the code reads by a raw offset; `EoBCharacter` (159h bytes) | `c` |
| `seg07.c` | the click handlers and the main loop (EOB1's `seg07`): the next character skips the ones that cannot act (`getNextValidCharIndex`), the swap swaps in place, rotten food is refused, a new game starts in level 4; the BSS name `loopStartBlock` keeps the original's hash order, one `DT_BREAK_SHORT` residue in `keyMoveHighlight`, eight `offset` rows | `c` |
| `seg08.c` | the items (EOB1's `seg08`): the queues, the names (scrolls by `spells`, a far table of `seg20`'s data; the item type names a far segment of this module's, `itemNames`, filled by `ovl06`), the inventory, a cursed weapon that will not leave the hand, potions counted from 0 (speed hastes, invisibility hides), a wand of value 5 casts spell 40h, the horns (`useHorn`, sounds in `seg20`'s far234), item type 20, and the level script's use call after a right click (`lastUsedItem`); six hint rows (two far pointers' zero offsets, two constants, two tables); `EoBSpell` in `types.h` | `c` |
| `seg09.c` | the button sets (EOB1's `seg09`): 96 buttons and 8 tables, the data generated from the assembler, the callbacks named as EOB1's buttons of the same index; `Button` now complete (3Ch bytes) | `c` |
| `seg10.c` | the party's small rules and the text boxes (EOB1's `seg10`): a step into a wall of force destroys it, a hand's item that does not fit the slot falls to the floor, a removed character's inventory is cleared, the general saving throw, `testCharacter`'s flag 40h (not starving), magical icons through a fading table, turning undead stops the monster or destroys it; `drawTextBox`, `restoreTextBox`, `messageDialog` and `confirmDialogue2`, the menus' strings in a far segment of their own (`menuStrings`, 2509 bytes) counted by `skipStrings`; five `offset` rows (one the far pointer's zero offset), and two in `seg11` for its table at `DGROUP:5530`, which ends `seg10`'s data there | `c` |
| `seg11.c` | the party's fight (EOB1's `seg11`): the hit test (some monsters take only weapons of +1 or +2), the damage modifiers, the missiles against the party and the monsters, the blow at close range, thrown and shot weapons (`reloadWeaponSlot` from the quiver or the belt), experience and levels, `recalcArmorClass`, the saving throws (`trySavingThrow`, `constMod`), the damage to monsters (`calcMonsterDamage` with `damageImmunityFlags`, `inflictMonsterDamage`, `explodeMonster`) and to characters (`inflictCharacterDamage`, `killCharacter`, `statusAttack`), `magicObjectStatusHit`; `EoBMonsterProperty` in `types.h` gains `level`, `immunityFlags` and `capsFlags`; BC++ merges the two `s++` of `if (a) s++; else if (b) s++;` (one `je`/`jmp` pair), and the shared `return -1` of `closeDistanceAttack`; six `offset` rows, two `const` rows (`explodeObjectAt`'s item 2, which the emitter took for `DATASEG@+2`) | `c` |
| `seg12.c` | the spells (EOB1's `seg12`): the spell book (`gui_drawSpellbook`, its tabs, list and scroll), `useMagicBookOrSymbol`, casting (`castSpell`, `startSpell`, `setSpellEventTimer`), the magic weapons, `launchMagicObject` and `magicObjectDamageHit`, the spark effects, `causeWounds`, `explodeObject(At)` with `drawExplosion`, `drawVortex`, the character effects; `EoBSpell` in `types.h` complete (callbacks, flags, `timingPara`, effect and damage flags), the timing parameters in far segments of their own; its BSS named in the order of the identifier hash; one `const` row, 21 `offset` rows; two conditional expressions are an `if`/`else` (a shared `inc sp; inc sp` after two calls; a merged store, which leaves `al` unknown) | `c` |
| `seg13.c` | the spells' callbacks (EOB1's `seg12`, its second half): the start and end callbacks of the spell table (`spells`, `seg20`'s far data) from armor to turn undead and the monsters' spells, named by the table; `-Z` (the original keeps `activeSpellChar` in `es:bx` across its stores); the module's data begins at `5890h` (burning hands' tables, ten `offset` rows; the cut moved from `58a6h`); `setmem` added to the host `mem.h` | `c` |
| `seg14.c` | the level scripts (EOB1's `seg14`): doors (`openCloseDoor`, switches, prying), levers, niches and the other wall clicks, `specialWallAction`, the script timers, `moveParty`, the 30 INF opcodes (`oeob_*`, static; `oeob_calcAndInflictCharDamage` within BC's 31 characters), `runLevelScript`; `LevelBlockProperty.scriptOffset` (was `unk08`); one `const` row, eight `offset` rows | `c` |
| `seg15.c` | the timers (EOB1's `seg14`): the flying objects' flight, three moving doors, the teleporters' pulse, the characters' events (11 frees the spell book, 12 ends a haste), food, the monsters' idle animation, the walls of force; 7 `offset` rows; `Timer`, `LevelBlockProperty` (0Ah bytes), `EoBMonsterInPlay` (1Eh), `EoBFlyingObject` | `c` |
| `seg16.c` | the simple menus (EOB1's `seg15`): the menu's dimension is 19 + sd; the BSS names keep the original's order | `c` |
| `seg17.c` | the portraits (EOB1's `seg16`): the face through a fading table (held, poisoned, petrified), item icon 103 in the right hand under script flag 80000000h, BASH and PETRIFIED; two `offset` rows | `c` |
| `seg19.c` | `fileErrorBox`, `ioErrorBox` (EOB1's `file.c` in EOB2's form), `growTextBox`, two handlers that print and exit; the 20 messages | `c` |
| `seg20.c` | data alone, far: the spells (`EoBSpell spells[70]`, its names `seg02`'s, its callbacks `seg13`'s) and the timing parameters `seg12` does not define, the monsters' attack position tables (`frontMonsterPosTable`, `blockAttackPosCheck`), the horn sounds | `c` |
| `seg27.c` | `copyBlock` (EOB1's `block.c`) | `c` |
| `seg28.c` | `waitFrames`, `waitFrame` (EOB1's `wait.c`) | `c` |
| `seg29.c` | `drawRectFrame`: four lines through the driver's `drawLineFunc` | `c` |
| `seg32.c` | `outOfMemory`, `memAllocError`; their messages (a module's literal pool in `dgroup2`) | `c` |
| `seg33.c` | `pageOdd`, `pageEven` (EOB1's, the page modulo 16) | `c` |
| `seg34.c` | `hardHandler`, `installHardHandler` (EOB1's `crit.c`, without the declaration before the handler) | `c` |
| `seg38.c`, `seg44.c` | `printInt`, `printLong` | `c` |
| `seg39.c` | `randRange`, its bounds in either order | `c` |
| `seg45.c` | `setCurPage` | `c` |
| `seg46.c` | `modifyScreenDim` (ScummVM's) | `c` |
| `seg18.c` | `snd_updateEnvironmentalSfx`, `snd_processEnvironmentalSound` (ScummVM's `snd_processEnvironmentalSoundEffect`, the DOS version's volume); their data | `c` |
| `seg36.c` | `detectRetrace` (EOB1's `retrace.c`) | `c` |
| `seg42.c` | `loadDataFile`: a file whose first word is the size of the rest | `c` |
| `seg49.c` | `shutdownSystem`: sound, mouse, drive, timer, keyboard, the quit hook, the video mode, a far heap check, interrupt 3Fh | `c` |
| `seg50.c` | `setFont`, which returns the font before and sizes the text box in characters | `c` |
| `seg52.c` | `setStateBit`, `clearStateBit`: each tests bit n and changes bit n - 1 | `c` |
| `seg54.c` | `getVideoMode`, `setVideoMode`; the game's BIOS modes and DOS's | `c` |
| `seg56.c` | `hideMouseInDim`, `showMouseInDim` | `c` |
| `seg25.c` | `memAlloc`, `memFree`, `memRealloc` (EOB1's `memory.c` in EOB2's form), `memMaxFree` with its far heap check | `c` |
| `seg30.c` | `drawShape` and its eight variants (flipped, remapped, blended), `setScreenDim` (EOB1's `dim.c` in EOB2's form); the current region (BSS) | `c` |
| `seg35.c` | `openIffFile`, `closeIffFile`, `findIffChunk`, `readIffChunk` | `c` |
| `seg40.c` | data alone: the library's globals in their order (the pages' segments and sizes, the fonts, the text box, the mouse's grid and state, `pageBreakFunc`, the overlay slots); `ovl07`'s `copyPageDstSeg` is `pageSegments[6]`; residue: its `_BSS` (15 globals, 278 bytes) stays assembler, its names out of BC++ 2.0's hash order | `c+residue` |
| `seg41.c` | `readFile`, `loadImage`, `decodeImage`, `setDecodeBuf` (EOB1's `image.c` in EOB2's form) | `c` |
| `seg47.c` | `setPalette`, `setPaletteColor`, `fadePalette` (ScummVM's fade) | `c` |
| `seg61.c` | data alone: the graphics driver's slots (the game's font, pages and memory functions for the driver, then the driver's 46 functions, filled in when it loads); residue: its empty code segment stays assembler: the original's is word-aligned, one byte after `seg60`, and BC++ aligns a code segment to a byte whatever its flags (`-a` aligns data only), so `build.py` links `seg61.asm`'s empty segment before the C (`dec_text_residue`, a `_TEXT` row in `phase3_residue.tsv`) | `c+residue` |
| `ovl01.c` | the 3D view (EOB1's `ovl05`, adapted from `eob1/eob/ovl05.c`): the visible blocks, the open columns and the door frames (`setLevelShapesDim`, `setDoorShapeDim`), the VMP tiles plain and mirrored, `generateBlockDrawingBuffer`, the items, `drawMonsters` (palettes, large monsters, three decorations, `drawMonsterShapeFuncs`), `drawDecorations`, `drawDoor`, the flying objects, teleporters, walls of force and lightning columns, `drawSceneShapes`, `gui_drawCompass`, `drawScene`; its data (1696 bytes, `teleporterShapeCoords` in a far segment); `EoBMonsterProperty.decorations` signed; 28 `offset` rows (`monsterShapes` read at `frame + set - 1`, two below the base); `register` on the one variable the original keeps in `si` lets BC put the next local in `di` itself; a one-case `switch` gives `mov ax; or ax,ax`; an `if`/`else` whose two stores BC merges leaves `ax` unknown after it, where a conditional expression lets the next statement reuse it. One `offset` row for `seg62`, assembler by origin: its `repne scasb` scans its own code table at `2295:020d`, which the analysis had taken for `DGROUP:020d`, a label only `ovl01`'s assembler defined | `c` |
| `ovl02.c` | the character generator (EOB1's `ovl01`, adapted from `eob1/eob/ovl01.c`): the party boxes and buttons, the faces, `printStats`, the stats rolled (`rollStat`: `sum += r = rollDice(1, 6, 0);`) and modified, the race, class and alignment menus, `createPartyMember`, `startCharGen`; three far tables; three `offset` rows | `c` |
| `ovl03.c` | the character generator's end (EOB1's `ovl01`): `finishChargen`, the first items by four far tables of choices, the first spells, `createDefaultParty`; two `const` rows for the experience 69000 | `c` |
| `ovl04.c` | the camp menu (EOB1's `ovl02`, adapted from `eob1/eob/ovl02.c`): the menus and their buttons (`initMenu`, `drawMenuButton`, `displayTextBox`), memorizing and praying (`runMemorizePrayMenu`, the spell pages), scribing scrolls, the character selection, the preferences in `clickedCamp`, `confirmDialogue`; the key from `checkInputKeys` is unsigned (`u16`), which the switches' `ja` show: a signed key orders the case tree otherwise; `gameActive = gameActive == 0;` through AX; one `const` row (`hl = 5`, which the analysis read as `DATASEG@+5`), ten `offset` rows, one more for `seg62`'s own code word at `2295:0db9` | `c` |
| `ovl05.c` | the camp's rest (EOB1's `ovl07`): `restParty` hour by hour (spells memorised with a holy symbol or a spell book, the clerics' cures on the most injured, poison, food and create food every eight hours), the monsters' five rounds for each check, `displayWarning`, `textBoxButton`, the NPC who leaves after more than four hours (`restParty_npc`) and Dran's transformation (`dranDragonTransformation`, called by `seg05`); `getCharacterLevelIndex` takes `cClass` as an `int` here (the caller extends it); four `offset` rows for `menuStrings`; `_fmemchr` added to the host `string.h` | `c` |
| `ovl06.c` | the game's start (EOB1's `ovl03`): the item definitions, the shapes of items, decorations and the compass, the GUI colours (VGA only), the title screen, the main menu as a loop over the choices from the introduction on, the manual's word question (two far tables, two `offset` rows for far tables at offset 0); GOG's crack in `START.EXE` (o2add:0ccf) is a `cpatch` row: the dec build patches the compiled `je` as the variants' rows do. `seg03`'s two loaders' names were swapped | `c` |
| `ovl07.c` | a level's loading (EOB1's `ovl04`): the decorations (`assignWallsAndDecorations`), door and monster shapes in the three encodings (`loadMonsterShapesFuncs`, far pointers into the overlay), the monster palettes, the wall tiles (`loadVcnData`, `convertVcnEga`, `generateVcnMask`), the INF's sub-levels, block properties, monster types, monsters and script timers, `loadLevel`, `gui_drawPlayField`; built with `-Z` as well: BC++ then keeps `es` across `mov bx,[ptr]`, as the original does; its BSS in the order of the compiler's identifier hash (`tools/dec/bssorder.py`), which a name decides; two `offset` rows into `levelDecorationProperties` below its base | `c` |
| `ovl08.c` | the saves (EOB1's `ovl04`, its save half): `LEVELS.TMP`'s levels (the walls LCW-packed, the monsters, the walls of force with their times left), the timers made relative, `completeDoorOperations`, the six slots' names, `saveGame`/`loadGame` (`EOBDATA<n>.SAV`, `FINAL.SAV`) and the load and save menus; `saveSizes` are longs; five `offset` rows (`wllWallFlags`, `levelMap[].walls + 2`, `dropItemDirIndex`) | `c` |
| `ovl09.c` | the NPCs (EOB1's `ovl06`): the dialogue texts and buttons (`runDialogue`, `printDialogueText`, `displayWaitButton` through `pageBreakFunc`), the NPC scenes drawn from `npcShapeData`, `initNpc`, `npcJoinDialogue`, `prepareForNewPartyMember`, three encounters, `npcSequence`, `charSelectDialogue`, `drawSequenceBitmap`, `displayParchment`, `resurrectionSelectDialogue`, the portal (`seq_portal`), the nightmare (`seq_nightmare`, `drawDreamFrame`) and Kheldran (`seq_kheldran`); its data: the six NPC presets and the dream's four tables in far segments; 13 `offset` rows (four far tables at offset 0, `npcPresets[v - 1].name` below its table); three `const` rows in `ovl01_d`, whose byte table held `0Eh 16h` and `13h 16h` where the analysis saw the offsets of `talk` and `leave` (the C's literals are not public) | `c` |
| `ovl10.c` | `crossFadeRegion` (ScummVM's), an overlay with the same flags | `c` |
| `ovl11.c` | the transfer of EOB1's party (ScummVM's `TransferPartyWiz`): `EOBDATA.SAV` read into page 5's buffer, the stats, spells and items converted (two far tables), the selection screen; 5 `offset` rows; the levels after the first printed as the second's and Khelben's coin always in slot 2, as the original | `c` |
| `ovl12.c` | the intro (ScummVM's `DarkMoonEngine` intro): `introLoadScene`, `introLoadShapes`, the fading tables (`FADING.DAT`), `introSetPalette`, `introAnimCommand` over 11-byte commands, `introPrintText`, the fades, the street scroll, `runIntro`; its data: 20 strings and 44 animation lists in far segments, the palettes, shapes and CPS names near; `-Z` as `ovl07`; `seq = seq == 0 ? 1 : 0` for the original's toggle (`!seq` and `seq ? 0 : 1` order the branches otherwise) | `c` |
| `ovl13.c` | the finale (ScummVM's `DarkMoonEngine` finale): `FINAL.SAV`, the scenes and the animation commands as `ovl12`'s, the delayed palette fades, the scrolling credits (`finaleScrollCredits`), `playFinaleCredits` with `CREDITS.TXT`; its data: strings, animation lists, the palettes and shapes and the credits' text in far segments; `-Z`; the delay before each step of the credits is `fade(); while (end > timerTicks) fade();`, whose two equal calls BC merges into the original's two jumps; `if (!diff) continue;` where an `if` block lets the next statement reuse AX; two `offset` rows into the far `finaleShapes` | `c` |
| `seg23.c` | `loadSoundData`, `playSoundEffect`, `snd_playSoundEffect` (ScummVM's, with the volume), `initSound`, `shutdownSound` (EOB1's `seg20` in EOB2's form); the track table (BSS) | `c` |
| `seg26.c` | the interface's buttons (`Button` in `types.h`, its fields so far): lists, `findButton`, disabled and enabled, pressed, released, toggled | `c` |
| `seg31.c` | the file library, 29 functions: EOB1's `file.c` in EOB2's form (`FileData` in a far segment of `seg02`, chunks of 7D00h bytes, no error box, `remove`, `exit(5)`); its data and BSS. `fileStartup` and `fileShutdown` are EOB1's names | `c` |
| `seg43.c` | `loadLbm` (Deluxe Paint's ILBM and PBM, ByteRun1) and its three conversions of planes | `c` |
| `seg48.c` | `initGraphics`: the driver overlay, the pages, the font, the palette (`palBuf`, an object row); the overlay names, the messages | `c` |
| `seg37.c` | the buttons: `processButtonList` (EOB1's `seg18` with regions and `lastPressFlags`: a hold or a release counts on the button that took the press), `drawButton`, `checkInput`, `checkInputKeys`; EOB1's residue jump again (`DT_JMP_SHORT`) | `c+residue` |
| `seg51.c` | `initSystem`: interrupt 3Fh to `seg53`'s handler and the overlay manager's entry patched (`ovrPatch`, its `iret` made `retf`), the drives, the program's path (`exePath`), the overlays in extended and EMS memory, the free memory | `c` |
| `seg55.c` | the text box: `printText` (`%d`, `%s`, control codes, words broken at spaces, the page break), `setTextDim`, `flushLine`, `readChar` (two characters in a byte through two tables in `seg02`'s BSS, two `offset` rows); `-d` | `c` |
| `seg53` | the overlay manager's interrupt 3Fh handler: inline assembler in an interrupt function, the old vector called from inside | `asm-origin` |
| `seg69` | two byte swaps with `xchg` | `asm-origin` |
| `seg64` | saves `dx`, `si`, `es` inside its frame, `es` from a parameter | `asm-origin` |

Findings:

* **The comparison after a store.** `do r = e; while (r > hi);` makes Borland C++ 2.0 compare the stored local
  (`cmp [bp-2], di`), `do ; while ((r = e) > hi);` the register it was computed in (`cmp ax, di`), as the
  original's `randRange` does.
* **A function defined before use** takes `push cs` for its address (`installHardHandler`); EOB1's `crit.c`
  declares the handler first for its `mov ax, seg`.
* **BSS by the name hash, as Turbo C++.** Borland C++ 2.0 lays out a module's BSS as Turbo C++ 1.00 does
  (`bssorder.py`): `seg54`'s two `union REGS` are `outRegs` and `inRegs` for the original's order.
* **32 characters.** The compiler cuts a name at 32 characters, the leading underscore counted; the assembler does
  not, so a longer C name leaves the assembler's callers unresolved (`snd_processEnvironmentalSound`).
* **A register temporary is block-local.** A `u8` declared at the function's top takes a stack slot; declared in
  the block that uses it, Borland C++ 2.0 keeps it in `dl` (`memAlloc`'s alignment byte).
* **One return after the loop.** Loops that leave for a shared `return 0` are written with `break` and one
  return after the loop (`findIffChunk`, `readIffChunk`); a `return 0` inside each makes its own epilogue jump.
* **The overlays** compile with the program's flags (`ovl10`).
* **An assignment as the condition.** `if (b->flags2 |= 4)` makes the `or` in memory and then loads the word into
  `ax` for the test (`releaseButton`); a plain `if (b->flags2)` compares memory. Likewise a pointer that is stored
  and tested in one expression is tested in its registers, stored and then tested in memory (`initGraphics`).
* **Cross-jumping.** Borland C++ 2.0's `-O` merges identical tails of `switch` cases: the first case becomes a jump
  into the second's copy (`loadSoundData`, `shutdownSound`, `initGraphics`), so the C repeats the code.
* **A register assigned in the condition.** Turbo C++ 1.00 compares the register of `(fh = open(...)) == -1`,
  Borland C++ 2.0 `ax`: EOB1's text that matched under TC++ needs the store and the test as two statements for
  EOB2 (seven places in `seg31`). Borland C++ 2.0's `-r` also gives an unmarked local a register: EOB1's
  `register int i; int j;` puts `j` in `di` (`fileInit`), while `register` on both swaps them.
* **Far data at offset 0.** The original's `add ax, 0` and `[bx+4]` of the far `FileData` table carry no
  relocation; `offset` rows with the table's address as their target (the word's address, not the
  instruction's) make the assembler name them, so the compare pairs them with the C's fixups.
* **Group frames.** The assembler loads `_OVRGROUP_` for `_OvrDosHandle`, the C `seg __OvrDosHandle`: a public
  of a group's segment takes the group's paragraph. `objdiff.py` now gives a group fixup the paragraph of the
  group's first segment (the link map's segments of the class of the one it names the group on) and a symbol in
  such a segment the same (`initSystem`).
* **Switch holes.** A jump table's holes go to `default`; `seg55`'s go to the loop's top while the codes past
  the table print, so the codes that do nothing are cases of their own (`printText`). `while ((c = f()) != 0)`
  puts the test at the bottom; the original's `for (;;)` with `if (!(c = f())) break;` keeps it on top, and `!c`
  compares the `char` as an `int` (`cbw`) where `c == 0` compares the byte.
* **`-d`.** `seg55` keeps one copy of each string literal (`"<MORE>"` twice, `"%d"` twice): Borland's `-d`. Its
  last literal, `"\\"`, no code uses; `(void)"\\";` puts it in the pool.
* **`bssorder.py --tc bcpp20`.** Without `--tc` the tool models Turbo C++ 1.00, whose hash differs by the length's
  count; BC++ 2.0's modules need the option.
* **`<mem.h>`** has a host-mode stand-in in `src/dualtarget/host/` (the ISO functions of `string.h`).

### WP13: EOB3 `CHGEN.EXE` in C, done (2026-11-09)

**WP8 for `CHGEN.EXE`.** `datapart.py eob3/chgen --write`: 731 data labels, 27 owners, 66 rows; no data module is
left (`dgroup`, `dgroup2`, `dgroup3` and `fardata` are all owned, Z3). The program stays identical and its five
padded builds are byte-identical to Phase 2's. Data-only owners: `seg03`, `seg21` (EOB2's `seg40`, the library's
globals), `seg36` and `seg40`. Two `dataowner` rows, from EOB2's partition: `pageFlags` (`DGROUP:A9BEh`) is `seg21`'s
BSS, which is 278 bytes as EOB2's `seg40`'s, and `palBuf`, `retraceMode` and `messageBuf` (`DGROUP:AAD4h`, 88 bytes)
are `seg26`'s (EOB2's `seg48`), with which it compiles identical. `datapart.py` runs again on a partitioned program
(the emitter places the library's objects among the game's then).

**Westwood's library is EOB2's.** CHGEN's modules from `seg05` on are Westwood's library as `START.EXE` links it, the
same objects (BC++ 2.0 `-ml -O -G`, with EOB2's flags per module), so their C is EOB2's: `tools/dec/retag.py` moves
each address tag of an EOB2 file to CHGEN's address (a function by its name, which `propagate.py` carries across
programs; data by pairing the symbol operands of the two modules' aligned instructions, a numeric displacement as a
DGROUP address; an array named only at an offset by its neighbour), and the file compiles as it is. Where CHGEN
calls within the module far, TLINK 5.1 rewrote the call (`nop; push cs; call`): the C keeps the far call and the
linker rewrites it (`96` §6), so `smatch.py` reports those functions as different and the `--dec` build is
identical. `seg34`'s `readChar` reads two tables through numeric displacements in the assembler: two `offset` rows.

| File | `CHGEN.EXE` | From | State |
|---|---|---|---|
| `seg06.c` | the simple menu | EOB2 `seg16` | `c` |
| `seg08.c` | the memory module | EOB2 `seg25` | `c` |
| `seg10.c`, `seg11.c`, `seg12.c` | `copyBlock`; `waitFrames`, `waitFrame`; `drawRectFrame` | EOB2 `seg27`–`seg29` | `c` |
| `seg13.c` | the screen regions (TLINK rewrites its calls of `setScreenDim`) | EOB2 `seg30` | `c` |
| `seg16.c`, `seg18.c`, `seg20.c` | `pageOdd`, `pageEven`; `detectRetrace`; `printInt` | EOB2 `seg33`, `seg36`, `seg38` | `c` |
| `seg22.c` | the image module | EOB2 `seg41` | `c` |
| `seg24.c`–`seg27.c` | `setCurPage`; the palette; `initGraphics`; `shutdownSystem` | EOB2 `seg45`, `seg47`–`seg49` | `c` |
| `seg33.c`, `seg35.c` | the video mode; the mouse in a region | EOB2 `seg54`, `seg56` | `c` |
| `seg34.c` | the text box | EOB2 `seg55` | `c` |
| `seg43` | the same function as EOB2's `seg64` | EOB2 `seg64` | `asm-origin` |
| `seg05.c` | `main`: EOB2's, `CHGEN.EXE` its name and `ovl03`'s `runChargen` the game | EOB2 `seg01` | `c` |
| `seg09.c`, `seg19.c` | the buttons; their processing and drawing | EOB2 `seg26`, `seg37` | `c` |
| `seg14.c` | the file library (`fileData` is `seg03`'s, a `dataowner` row) | EOB2 `seg31` | `c` |
| `seg15.c`, `seg17.c` | the memory failures; the critical-error handler | EOB2 `seg32`, `seg34` | `c` |
| `seg21.c` | data alone, the library's globals; residue: its `_BSS` (Borland C++ 2.0's hash order) | EOB2 `seg40` | `c+residue` |
| `seg23.c`, `seg28.c` | `loadDataFile`; `setFont` | EOB2 `seg42`, `seg50` | `c` |
| `seg29.c` | the sound module with every function empty: CHGEN plays no sound | EOB2 `seg23` | `c` |
| `seg30.c` | the file errors, with CHGEN's message for the disk and `memFree` for the saved box | EOB2 `seg19` | `c` |
| `seg31.c` | `initSystem`; the release's patch (`stc; jb` past `findDisk`) is a `cpatch` row, which the linker applies | EOB2 `seg51` | `c` |
| `seg32` | the interrupt 3Fh handler, the same 191 instructions but one address | EOB2 `seg53` | `asm-origin` |
| `seg40.c` | data alone, the graphics driver's slots; residue: its empty word-aligned code segment | EOB2 `seg61` | `c+residue` |

**The game's own modules: Borland C++ 3.1, EOB2's C.** CHGEN's overlays are EOB2's character generator
(`START.EXE` `ovl02` and `ovl03`, retagged) built again with Borland C++ 3.1, `-ml` without `-O`: 3.1 keeps the
jumps to the next instruction and the `pop cx` after a call of one word, lays the BSS out last declared first, and
picks register variables its own way. A register parameter takes SI only after the register locals, and a local
not declared `register` may still get DI (an argument of a call keeps it on the stack). An `unsigned` parameter
(`initButton`'s `keyCode`) or a conversion between `s8` and `u8` pointers (`modifyStat`'s) changes which side of a
store 3.1 computes first. CHGEN's changes to the generator are in the C:
* the portraits are `CHARPICS.BMP`'s, read whole and drawn through `seg01`'s assembler (`drawPortrait`, by tables of
  each sex);
* the start levels are 9 to 11, with the experience by `getRequiredExperience`;
* there are no sounds;
* `n` leaves without a party;
* the end saves the party (`CREATE.SAV`) and puts back the BIOS's intra-application word for the game;
* the end fades the screen out (`seg01`'s `fadeWindowToColor`) instead of freeing the generator.

**The `FAR_DATA` residue.** Borland C++ 3.1 puts all of a module's far data in one segment (`<MODULE><n>_DATA`)
whatever its flags (`-zE`, `-Ff`, `huge`, `#pragma option` between the tables were tried). The original's far tables
each have a segment of their own, aligned to a paragraph, as Borland C++ 2.0 makes them, so those modules' far
tables stay assembler: `phase3_residue.tsv` rows whose function is `FAR_DATA` (`build.py dec_far_residue`). The C
names the tables `extern`, and the far pieces of `<module>_d.asm`, with their labels made public, are linked right
after the C object, where they were (`objdiff.py` then compares no far segments).

| File | `CHGEN.EXE` | From | State |
|---|---|---|---|
| `ovl01.c` | the character generator (30 functions, with CHGEN's `drawPortrait`); residue: its 3 far tables | EOB2 `ovl02` | `c+residue` |
| `ovl02.c` | the generator's end (9 functions); residue: its 4 far tables of the first items | EOB2 `ovl03` | `c+residue` |
| `ovl03.c` | CHGEN's start, `runChargen` (EOB2's `runGame` its model: the BIOS's intra-application word, `atexit` of `runGame`, which runs `AESOP.EXE eye start` from the parent directory), `saveParty` (`CREATE.SAV` in the form of EOB2's saves), and 10 functions of EOB2's game the generator needs | EOB2 `seg03`, `seg08`, `seg10`, `seg11`, `ovl06` | `c` |
| `seg02.c` | text input, dice, boxes, shapes at screen coordinates, images, shaded text (26 functions) | EOB2 `seg04` | `c` |
| `seg03.c` | the game's tables, data alone: as EOB2's without the magic missiles' flight table and the spells' names; residue: its 20 far tables (`FAR_DATA`) and its `_BSS` (the game's globals, 33,196 bytes) | EOB2 `seg02` | `c+residue` |
| `seg04.c` | the characters' rules (18 functions): `generateCharHitpointsByLevel` takes the level (CHGEN's characters start at 9 to 11), EOB2's is `generateCharHitpoints` | EOB2 `seg06` | `c` |

**Z2 for CHGEN met 2026-11-09.** All 52 modules are accounted for: 36 in C (215 of 406 functions), 16 assembler
by origin; `seg36` is an empty module that the work list leaves out. More of the partition came from EOB2's:
* `btnShapeFlag` is `seg19`'s BSS, and the far segments of the game's strings are `seg03`'s (`dataowner` rows);
* the analysis's mislabelled operands in the start-up are `offset` and `const` rows (`ioErrorBox`, `fileErrorBox`,
  `outOfMemory`, a size of 20D0h, and `runChargen`'s stub entry 61h);
* `_read` and `_write` are named (CL.LIB's `READU` and `WRITEU`);
* `party`, four of `ovl01`'s arrays and seven of `seg03`'s tables that `seg01` and `seg41` (assembler) read inside
  are `object` rows, so that the references into them are symbol+k;
* `seg04`'s 18 numeric displacements are `offset` rows, as EOB2's `seg06`'s;
* `dataowner` rows place what the cost did not decide. The data module's globals (2644h to A7F0h, the size of
  EOB2's) are `seg03`'s, not `ovl03`'s. `screenDims` (069Ch) is `seg03`'s, and `cursorOn` is `seg02`'s. Five rows
  pin where `ovl03`, `seg02`, `seg21`, `seg40` and `seg41` begin or end: the overlays' place in the link order moves
  with the rows, and a tie of the cost moved the ends of `seg21` and `seg40`.

`build.py`'s data residue declares `EXTRN` the labels its pieces name in the pieces that the C now defines
(`fileData` names `fileDataName`). The BIOS's cursor call is `dt.h`'s `DT_BIOS_SET_CURSOR`, since only `dt.h` may
write Borland's pseudo-registers.

**Z6 for CHGEN, and M4 met** (2026-11-09, after commit 352193c). The five padded `--dec` builds of `CHGEN.EXE`
(pad16, pad2, pad16+pad2, pad16r, twin16; 33 pad objects in pad16) are byte-identical to the padded assembler
builds. The replay `eob3-chgen` passes with pad2 and pad16r against the golden sidecar (740 records), and with
pad16 and pad16+pad2 against the C's timing twin `build/dec-twin16` (732 records). The twin itself differs from the
golden at the first frame after the overlay loads (line 15), exactly as the assembler's twin does. With EOB2's
(above) this is **M4**: Z1–Z6 for EOB2's programs and `CHGEN.EXE`.

### WP14: the assembler made readable (2026-11-09)

The generated assembler stays generated (`96` D1); what makes it readable are rows of the database that the emitter
writes. Two kinds are new (`tools/README.md`, `emit.py`):

* `comment<TAB>addr<TAB>text`: a `;` line before the line of that address;
* `equ<TAB>addr<TAB>NAME<TAB>value<TAB>evidence`: the immediate of the instruction at that address written as `NAME`,
  defined `NAME equ value` at the module's top. The I/O ports are equ rows (the PIT, the PIC, the keyboard, the
  speaker's port 61h, the Tandy chip, the AdLib, the EGA/VGA sequencer, graphics controller and DAC, the input status
  register): 276 sites in the twelve programs, the immediate of each `in`/`out` and of the `mov dx` that feeds one
  in a straight run.

**The drivers.** Each of the six drivers' exported functions has the name of the game's slot it fills (slot k at
cs:0003h + 4k, in the order of EOB1's `common/gfxslots.c` and EOB2's `seg61.c`; EOB2's `initDriverFunc` is
`clearScreenFunc`, the routine fills the screen with 0). Each driver's source opens with its ABI as comment rows
(`20` §4): the entry jump, `driverInit` (BX = the paragraphs to keep, AX = `driverLink`'s offset), `driverLink` (the
game's table: a non-null pointer imported, a null one filled with the driver's routine; CF set when the driver lacks
one), `slotCount`, `driverEnd`, and the imported slots 0–6 (`gameFont`, `gamePageSegments`, `gameCurPage`,
`gameMemAlloc`, `gameMemFree`, `gameGetStateBuf`, `gameSetStateBuf`).

**The game's assembler.** The helpers of the Westwood library's assembler modules that only assembler calls are
named where their code says what they do: the mouse (`mouseEventHandler`, `hideMouseCore`, `clampMousePos` ...),
the keyboard and its input recorder (`keyboardHandler`, `translateKey`, `queueInput`, `recordOrPlayInput` ...), the
timer (`timerHandler`, `getTotalTicks`), the Tandy chip and the speaker (`soundTick`, `soundSetFrequency` ...) and
the AdLib driver's register access (`adlibWrite`, `adlibReset`, `adlibDelayShort` ...). Named once in EOB2's
`START.EXE`, `propagate.py` gives the names to EOB1's and CHGEN's twins. Of the 80 assembler-origin modules' 1,049
entries, 441 keep an address name (543 before WP14), mostly the AdLib driver's program, CHGEN's `seg01` (its own
graphics), the drivers' internal routines and Borland's overlay manager; of their data, 388 `d_` labels. These are
best effort (WP14 is not an exit criterion) and Phase 4's work where it replaces the code.

### WP16: hand-off to Phase 4 (2026-11-09)

`tools/dec/handoff.py` writes `docs/data/phase4_handoff.tsv`: per game module, what binds it to the PC and to 16 bits.
In C, its `DT_PLATFORM` functions (ports, interrupts, BIOS, far pointers built from numbers) and its clang warnings in
`dt.h`'s host mode per kind; in assembler, its interrupt handlers, the software interrupts it calls and its ports by
name; and its residue. Per program:

| Program | Modules (C / assembler) | `DT_PLATFORM` functions | Interrupt handlers (assembler) | Host warnings | Residue |
|---|---|---|---|---|---|
| EOB1 `START.EXE` | 1 / 1 | 1 | 1 | 1 | 0 |
| EOB1 `INTRO.EXE` | 18 / 16 | 16 | 6 | 12 | 1 |
| EOB1 `EOB.EXE` | 44 / 19 | 16 | 6 | 253 | 4 |
| EOB1 drivers (4) | 0 / 4 | — | — | — | 0 |
| EOB2 `SETUP.EXE` | 1 / 1 | 8 | 0 | 0 | 0 |
| EOB2 `START.EXE` | 66 / 21 | 18 | 9 | 207 | 4 |
| EOB2 drivers (2) | 0 / 2 | — | — | — | 0 |
| EOB3 `CHGEN.EXE` | 36 / 16 | 19 | 5 | 88 | 6 |

(EOB1's shared files are counted in both programs.) The host warnings, each C file once: `-Wchar-subscripts` 305
(a `char` index: signed on the host as in Borland, but worth an explicit type), `-Wdeprecated-non-prototype` 83 (functions
declared without a prototype), `-Wpointer-sign` 54, `-Wincompatible-library-redeclaration` 34 (library functions
declared with Borland's signatures), `-Wreturn-type` 26 (a path without a return value),
`-Wsometimes-uninitialized` 17, and 33 others. What Phase 4 replaces, by kind:

* **the drivers' ABI**: the six drivers' slot functions (`20` §4, above) become one platform renderer; the game calls
  them only through its slot table (`gfxslots.c`, `seg61.c`);
* **the timer, keyboard and mouse handlers** (the assembler's interrupt handlers above) and the input recorder;
* **sound**: the AdLib driver (`code`), the Tandy chip and the speaker (`seg22`/`seg24`);
* **the overlay manager** (EOB2's `ovrcode`, EOB1's `ovrInterrupt` and `int3FHandler`) and the drivers' loading;
* **DOS and BIOS calls** in the `DT_PLATFORM` functions and in the assembler (`int 10h`, `16h`, `21h`, `33h`);
* **16-bit assumptions**: `int` of 16 bits, far pointers and their normalisation (`normalizePtr`,
  `normalizeFarPtrRegs`), the records' layouts in saves (`types.h`), the warnings above;
* **the residue** (`docs/data/phase3_residue.tsv`): 4 functions with emitted bytes (`decodeImage`, two
  `processButtonList`, `keyMoveHighlight`) and the data residue (`_BSS`, `_TEXT`, `FAR_DATA` pieces) that the
  assembler keeps beside the C.

### Exit check (2026-11-09)

| # | Criterion | State |
|---|---|---|
| Z1 | Hash gate | **met**: all twelve programs and EOB1's GOG variant build identical from their C modules (the drivers have none), assembler by origin, C0 and the library's objects (`build.py --dec --check`, suite `dec`) |
| Z2 | Every game module accounted for | **met**: 246 of 246 modules (the 243 of the work list as WP8 split the data), 1,688 of 2,875 functions in C; the rest assembler by origin (WP3's evidence in each note) or listed residue |
| Z3 | Data in C | **met**: no catch-all module of game data is left; each byte of DGROUP and far data is its owner's, the residue's pieces listed |
| Z4 | Readable | **met** for functions, globals and types (`lint.py`: 0 address-generated names in 151 C files); records are `types.h` structs; 5 `unk` field names left (best effort) |
| Z5 | Dual-target | **met**: every C file compiles with clang in host mode without errors; 65 functions `DT_PLATFORM`; 552 warnings counted for Phase 4 (above) |
| Z6 | Still shiftable | **met**: M3 (EOB1) and M4 (EOB2, CHGEN): the padded `--dec` builds pass the replays as in Phase 2 |
| Z7 | One source for shared code (best effort) | 15 files in `derived/dec/eob1/common/` serve both `INTRO.EXE` and `EOB.EXE` (30 module rows); across compilers, EOB2's and CHGEN's files say where they are EOB1's or EOB2's text |

**Phase 3's exit criteria are met (2026-11-09).** Phase 4 starts from `docs/data/phase4_handoff.tsv`.

## 7. Order and schedule

1. **The gate**: G1–G6 (§8).
2. **Tools**: WP1, WP2, WP4 and WP5; WP3 for the two pilot programs; `dt.h`'s first version (WP15).
3. **Pilot**: WP6, with WP7's experiments and WP10's first trials. The calibration report goes into §6, and this
   section is re-estimated from it. G6 decides whether work stops here for the owner.
4. **Preparation for the large programs**: WP3 for all programs, WP8's data partition (EOB1 first), WP9's types
   for EOB1.
5. **EOB1** (WP11). Inside a program: (a) modules shared with another program of the same compiler, once;
   (b) leaf modules (they call no other game module) and small modules, which settle the idioms; (c) modules with
   a ScummVM counterpart; (d) the rest by size. Each module goes code first (step 1), then data (step 2). Milestone
   **M3** (`90` §5): Z1–Z6 for EOB1; commit.
6. **EOB2 `START.EXE`** (WP12), then **`CHGEN.EXE`** (WP13). Milestone **M4**: Z1–Z6 for EOB2 and `CHGEN.EXE`;
   commit.
7. Alongside: WP14 for each program's assembler modules; WP15's lint in suite `dec` from the first C module on;
   WP16 at the end.

For calibration: Phase 1 (budget 1–1.5 PM) met its exit criteria two days after it started, and Phase 2 (budget
1.5–3 PM) also in two days, 2026-11-05 to 2026-11-06. Both phases were mostly tool building, where AI assistance
gains the most. Phase 3 is mostly work on single functions, which tools speed up but do not do. So its rate is not
assumed; the pilot measures it: functions matched per working day, and the share that resist. Until then the
budget of `90` stays the plan: EOB1 4–7 PM, EOB2 3–6 PM (1–2 PM if `nixheb/eob2-sources` becomes usable), CHGEN
0.5–1 PM. It is re-estimated after the pilot and again after EOB1's first 100 functions. After the pilot (§6) the
budget stands. The pilot's rate does not carry over to code with records, far data and overlays.

## 8. Owner decisions: the Phase 3 gate

**Decided 2026-11-07:** the owner took every recommended answer: G1 Route M confirmed; G2 order (a); G3 the C is
committed; G4 (a), the owner contacts nixheb, and nobody reads `nixheb/eob2-sources` until a licence exists; G5 (a);
G6 (a), continuous, with the stop rule given there.

1. **G1: Route.** Route M as the main line, as decided on 2026-11-03, now confirmed with Phase 2 done. Route T is
   not used in Phase 3: residue functions get non-matching C checked by the replays (best effort, §4), and Phase 4
   removes the rest of the assembler. *Recommended: confirm.*
2. **G2: Order.** (a) Pilot (EOB1 `START.EXE`, EOB2 `SETUP.EXE`), then EOB1 (`INTRO.EXE` and `EOB.EXE`), then EOB2
   `START.EXE`, then `CHGEN.EXE`, each program's assembler modules alongside. This is `90`'s critical path
   (M3 → M5), and it leaves time for a reply from nixheb before EOB2. (b) EOB2 first. (c) By shared module across
   all programs at once. *Recommended: (a).*
3. **G3: Commit the C** (`derived/dec/`, `modules.tsv`, the status and residue lists) to this private repository,
   as D1 did for the assembler (`96` §8). The public repository later leaves `derived/` out. *Recommended: yes.*
4. **G4: `nixheb/eob2-sources`.** (a) The owner asks nixheb for a licence and the build tools; until a licence
   exists, nobody on the project reads the repository (`95` §4.3: taint). (b) No contact; clean-room for good.
   *Recommended: (a). A usable tree would cut EOB2 from 3–6 PM to 1–2 PM (`90` Phase 3).*
5. **G5: Readability bar (Z4).** (a) Names for every function, global and record type are required; fields and
   locals best effort. (b) Matching first, names best effort, readability in a later pass: faster to M3/M4, but
   Phase 4 and 6 need the names anyway. (c) Everything named, fields and locals too: slower. *Recommended: (a).*
6. **G6: Working mode.** (a) Continuous, as in Phases 1 and 2 (D3): no stops between tasks, a commit at each
   milestone (pilot, M3, M4), the calibration report written without waiting. It stops for the owner only if,
   after the pilot and EOB1's first 100 functions, more than 10 % of the functions resist matching, or the rate
   projects past `90`'s budget. (b) Stop after the pilot for a re-estimate. (c) Stop at each milestone.
   *Recommended: (a).*

Nothing new has to be obtained. TC 1.0, TC++ 1.00 and 1.01, BC++ 2.0 (both builds), 3.0 and 3.1 with their
TLINKs, TASM 2.51 and 3.1, UASM, DOSBox-X, Ghidra with PyGhidra, and ScummVM's sources are installed and pinned
(`tools/toolchain.lock`). clang 23.1.4 is installed with LLVM (`90` Phase 0) but not pinned yet; WP15 adds it to
the lock file.

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| A function resists matching: register allocation, tail merging (the Phase 0 `switch` probe, `91` §5), loop shapes | residue grows | flags per module (WP3); rewrites guided by the compare loop; the permuter; residue with non-matching C checked by the replays |
| A module was compiled by another compiler or with other flags than its program (an older Westwood library object) | no C matches, whatever is written | WP3 tries every installed compiler per module and records the one that fits |
| BSS order by name hash | odd names, or no match | WP7's model and rename suggestions; one-variable objects as fallback |
| Data ownership ambiguous: a run several modules use, a merged literal pool | step 2 blocked for a module | alignment and use evidence (WP8); `dataowner` hint rows; a residue data file with the reason |
| Garbage bytes between string literals, or data the compiler wrote from its own state (`95`, gamesrc-ver-recreation) | a data step cannot match | such bytes as residue data, listed |
| EOB1's DGROUP has 16 bytes of headroom (`96` §4) | non-matching C that grows data cannot link | matching builds keep sizes by definition; non-matching versions keep data sizes; Phase 4's native build has no 64 KB group |
| Throughput: about 2,300 functions | the phase overruns its budget | measured in the pilot; Ghidra drafts; shared modules done once; EOB1's C reused for EOB2 and `CHGEN.EXE`; re-estimates at fixed points (§7) |
| Taint and licences: nixheb's tree has no licence; ScummVM is GPL, `derived/` is not | publication blocked or challenged | nixheb not read until licensed (G4); ScummVM for names and meanings only, each name with its source; no code or comments copied |
| Constructs written only to match make the C hard to read | Phase 4 ports odd code | `match:` comments, counted by the lint; flags and the permuter before contortions |
| The replays run about half of each program (`94` §6) | Z6 and the non-matching C are checked on the executed paths only | Z1 checks every byte of the matching C; new autoplay scenarios where a residue function's paths need them |
| DOSBox-X throughput limits the permuter | slow permuter runs | batches and parallel runs; a resident DOSBox-X loop if needed |
