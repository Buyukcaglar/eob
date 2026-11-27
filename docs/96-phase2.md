# Phase 2 — Byte-identical rebuild: detailed plan

Phase 2 of [`90-roadmap.md`](90-roadmap.md) in working detail. Budget: **1.5–3 person-months**. Input: the analysis
database of Phase 1 ([`94-phase1.md`](94-phase1.md)), whose exit criteria were met on 2026-11-04. Planned
2026-11-05; the owner decided D1–D3 (§8) and started the phase the same day.

## 1. Why this phase exists

1. **Proof of a complete analysis.** A program rebuilt from generated source with the same SHA-1 as the original
   shows that every byte, every segment word and every table is accounted for.
2. **Phase 3's unit of work.** Route M replaces one module at a time with C that the original compiler turns into the
   same bytes. That needs a build in which each original module is its own source file, built and hash-checked in
   seconds, so that swapping one file for C is a local change.
3. **Code that can move.** Only segment words are relocated; offsets are plain numbers. Until every offset is a
   symbol, no function may change size. The *shiftable* build (padding in every segment, replays still pass) proves
   that it may. Phase 3 needs this for C that does not match yet, and Phase 4 for the port.

## 2. Targets

The 12 programs of Phase 1 (`94` §2). EOB3's `MGA.OVL` and `XGA.OVL` are EOB2's files (same SHA-1) and are built
once. Measured 2026-11-05 on the pristine files (`tools/re/image.py`):

| Program | Size | MZ relocations | Code: resident segments / overlays | DGROUP to SS (64 KB limit) | Header bytes `1C`–`21` |
|---|---|---|---|---|---|
| EOB1 `EOB.EXE` | 264,480 | 2,504 | 53 / 7 | **65,520** | `01 00 FB 30 6A 72` |
| EOB1 `INTRO.EXE` | 88,032 | 806 | 30 / 1 | 12,144 | same |
| EOB1 `START.EXE` | 8,652 | 3 | small model | 1,584 | same |
| EOB1 `CGA/EGA/MCGA/TGA.OVL` | 13,271 / 10,594 / 11,832 / 11,440 | 40 (CGA, MCGA) | driver image | — | same |
| EOB2 `START.EXE` 1.1 | 333,328 | 3,102 | 69 / 13 | 62,192 | same |
| EOB2 `SETUP.EXE` | 16,866 | 4 | small model | 3,280 | same |
| EOB2 `MGA/XGA.OVL` | 9,994 / 12,587 | 48 (MGA) | driver image | — | same |
| EOB3 `CHGEN.EXE` | 152,512 | 805 | 45 / 3 | 43,984 | `01 00 FB 50 6A 72` |

Variants (exit criterion Y5; scope decided by the owner, D2): **EOB1 1.7 GOG**, whose `EOB.EXE` differs from the
pristine CD file in one byte, GOG's copy-protection crack (overlay `2106`, `20` §2); it is built from the same source
with a switch. EOB2's GOG release (English 1.1) is the base target itself.

Not targets (D2, 2026-11-05): the translations (EOB2 GOG 1.6 de, 1.0 es; the project includes no translations) and
EOB2 1.0 en from the floppies. The EOB1 Unofficial Patch 1.9.2 is not rebuilt as a binary either: its fixes become
optional game rules that can be switched on at the start of a game (`90` Phase 8).

## 3. Exit criteria

| # | Criterion | How it is checked |
|---|---|---|
| Y1 | **Byte-identical**: every target program is rebuilt from generated assembler source by UASM and our linker, and its SHA-1 equals the original. No byte of the output is copied from the original file except through the source | `tools/build/build.py --check`; suite `rebuild` in `tests/run.py` |
| Y2 | **Symbolic source**: every relocated segment word, every branch and call target, every switch and jump table entry, every code pointer and every X6 *offset* is a symbol in the source, never a number | emitter lint: 0 per program |
| Y3 | **Shiftable**: at least two padded builds per program pass all replays (`tests/replays/`, 15 today): padding before every code module and overlay, in DGROUP between the game's data and C0's, and in each driver after its slot table. Frame, OPL and mark records equal the golden sidecars; the instruction count too, unless the difference is traced to a loop over a size the padding changed. Checked so (§6, WP7): `pad2` and `pad16r` (no overlay or driver padded) against the golden sidecars; `pad16` and `pad16`+`pad2` against the records of the timing twin `twin16`, whose overlays and drivers are as long as theirs while nothing moves | `tests/run.py --rebuilt <build> [--expect build/asm-twin16]` |
| Y4 | **Offsets settled** (best effort, like X6): every X6 *unsure* item is decided as offset or constant by run-time evidence, a padding test or review, or listed with the reason it stays open | counts per program before and after; the residue goes to Phase 3 |
| Y5 | **Variant**: EOB1 1.7 GOG `EOB.EXE` builds from the same source with a switch, SHA-1 equal | `build.py --variant <id> --check` |
| Y6 | **Route M ready**: each program also builds with its matched library modules and C0 taken from the original compiler's `.LIB`/`.OBJ` instead of generated source, SHA-1 equal. This proves the linker places Borland objects as TLINK did, which every C module of Phase 3 needs | `build.py --lib original --check` |

Y1, Y2, Y3, Y5 and Y6 are hard criteria; Y4 is best effort.

## 4. Design decisions

* **The generated source is committed** to `derived/asm/<game>/<program>/` (owner decision D1, 2026-11-05: this
  repository stays private; a separate public repository follows later without the derived tree). The emitter
  writes it from the user's installation and the database, and it is never edited by hand: the database
  (`hints.tsv`, `names.tsv`) stays the source of truth (`94` §4), so a better name, a code/data fix or an offset
  decision is a hint row, and regenerating shows its effect as a diff of the source. `build.py --check` regenerates
  the source and fails when the committed files differ. One file per module keeps every file within the hygiene
  check's limits (`tools/check_tree.py`: text only, 1 MB per file).
* **Assembler: UASM 2.57r** (pinned), MASM syntax, OMF output, `.8086` (`.186` only for the three shift/rotate
  instructions in BC++'s overlay manager, `94` §6). Native, fast and already pinned. The source keeps to the subset
  TASM also accepts, so TASM 2.51 (BC++ 2.0) or 3.1 (BC++ 3.1) can assemble it as a fallback or a cross-check.
  Where the assembler would pick another encoding than the original (`mov` direction bit, `83` vs `81` forms, the
  accumulator short forms, short vs near jumps, `xchg`, redundant prefixes), the emitter writes the original
  encoding through macros in an include file, with the operand still symbolic.
* **Linker: our own** (`tools/build/link.py`, Python), reading OMF from UASM and from Borland's compilers and
  libraries, laying out segments by TLINK's rules (classes in first-seen order, alignment, combine, groups) and
  writing MZ and FBOV: header, relocation table, overlay stubs and entries, overlay code with its fixup lists (which
  hold segment-table offsets, `94` §6), the segment table and the `FBOV` trailer; for `CHGEN.EXE`, TLINK 5.1's
  far-to-near call rewrite (`94` §6), so its source keeps the far calls the object had. Facts no rule explains yet are
  recorded per program in a **link map** the emitter generates from the database, keyed by module and module-relative
  offset so that they survive padding and module swaps. TLINK itself is not the build linker (a DOSBox-X run per
  build, three versions, and the padding work needs hundreds of builds), but it is the reference in experiments.
  Found on 2026-11-05:
  * **The relocation tables are in TLINK's own order**, neither sorted nor reversed: `EOB.EXE` has 2,504 entries
    with 2,149 descents; within a module they mostly descend (`07a9:01e9`, `01b4`, `0134`), modules follow link
    order, and C0's come first. The link map records the order per module.
  * **Header bytes `1C`–`21` are TLINK's signature**: `FB 30` in every EOB1 and EOB2 program, `FB 50` in `CHGEN.EXE`
    (TLINK 5.1). That EOB2 carries the same `30h` as EOB1 although BC++ 2.0 ships TLINK 4.0 is checked by linking a
    test program with each TLINK (WP3).
  * **EOB1's DGROUP is full**: 65,520 bytes up to the stack segment, so 16 bytes of headroom (EOB2 3,344, `CHGEN.EXE`
    21,552). In the four FBOV programs `MINALLOC` is 0: their BSS lies in the file as zeros.
* **One source file per original module.** Each FBOV code segment is one C module of the large model and becomes one
  file, each overlay too; each library module matched by `libmatch.py` is one file named after it; C0 is one file.
  The combined `_TEXT` (segment `0000`) is split into C0, the Westwood assembler region (the timer handlers and the
  AdLib driver, `94` §6; split further only where fillers or alignment show a module end) and the library modules.
  DGROUP is one data file per program at first; the library modules' parts are split out for Y6 (WP10), and the
  game modules' parts in Phase 3, when the C shows which module defines what.
* **Names**: from `names.tsv`, otherwise generated from the address (`f_0de8_093b`, `l_…`, `d_5a4d`); every
  function and table keeps its `seg:off` in a comment for cross-reference with the database and the Ghidra view.
* **Unsure literals** are written as numbers with a marker comment by default; `--unsure offset` writes them as
  symbols. A byte-identical build is the same either way; the padded builds differ, which WP6 and WP8 use.
* **Padding** is assembly-time switches at fixed points: before each code module and overlay, in DGROUP after C0's
  data and before the BSS, and in drivers after the slot table (the driver ABI fixes the table at offset 3). Two
  sizes: 16 bytes (moves every later segment by a paragraph and every offset in the module) and 2 bytes (DGROUP;
  EOB1 has room for 16 at most in total). Padding is never executed.
* **New hint rows** (`hints.tsv`, as in `94` §4): `offset<TAB>addr<TAB>evidence` and `const<TAB>addr<TAB>evidence`
  override the X6 class of a literal; `module<TAB>addr<TAB>name<TAB>evidence` sets a module boundary inside `_TEXT`
  or DGROUP.

## 5. Work packages

| WP | Content | Output |
|---|---|---|
| WP1 | **Emitter**: reads the database (cached in `build/re/` so a build does not repeat the analysis, which takes minutes), writes one `.asm` per module with segment and group directives as Borland's (`<MOD>_TEXT` class `CODE`, `_DATA`/`_BSS` in DGROUP, the stack), instructions in MASM syntax from the decoded instructions, labels for every target, data typed by its evidence (strings, near and far pointers, switch tables, buffers), comments with addresses and name sources; and the program's link map | `tools/build/emit.py` |
| WP2 | **Encoding fidelity**: assemble every module and compare its bytes with the original module (fixups masked); collect the instruction forms that differ; the emitter writes those through macros. Target: 0 differing instructions | `tools/build/roundtrip.py`, `tools/build/eob86.inc` |
| WP3 | **Linker**: OMF reader (extends `tools/re/omf.py`: SEGDEF, GRPDEF, PUBDEF, EXTDEF, COMDEF, LEDATA, LIDATA, FIXUPP with threads, MODEND); layout; MZ header (allocation, SS:SP, CS:IP, signature); relocation order from the link map; FBOV stubs, entries, overlay code and fixups, segment table, trailer; drivers as MZ images; the TLINK 5.1 rewrite. Experiments with the three original TLINKs in headless DOSBox-X on small test programs for the open facts: EOB2's `FB 30`, the stub fields (`memswap`, `prev`, work area), the overlay area's trailer and the date TLINK writes into it, and a rule for the relocation order | `tools/build/link.py`, experiment notes in §6 |
| WP4 | **Build and hash gate**: generate, assemble (modules in parallel), link, SHA-1; on a mismatch a report in `seg:off` with names (`tools/survey/bindiff16.py`); suite `rebuild` in `tests/run.py`; unit tests of emitter and linker on small synthetic programs, without game data | `tools/build/build.py`, `tests/unit/test_build.py` |
| WP5 | **Rebuilt programs in the harness**: `oracle.py run --use <file>=<path>` writes a rebuilt program into the writable overlay of the materialised game and allows its SHA-1 (`exe` lines, `92` §2); `tests/run.py --rebuilt <build>` runs every replay against a build; `runcov.py` maps traces of padded builds through the link map | `tools/oracle/`, `tests/run.py` |
| WP6 | **Lockstep divergence finder**: two harness machines play the same replay against two builds; each block address is mapped through its build's link map to module and offset; the first block where the two sequences differ is reported with both disassemblies and the call chain. `--access` (from a chosen tick, as it is slower) also compares the mapped location of every memory access, which catches a wrong literal at its first use even when nothing visible changes. Reused in Phase 3 for modules that do not match yet | `tools/oracle/lockstep.py` |
| WP7 | **Shiftable build**: the padding switches and the pad sets (`pad16` for code, `pad2` for DGROUP, both together); replays and lockstep against the byte-identical build; every misclassified literal fixed by a hint row or a new X6 rule, never in the generated source | Y3 |
| WP8 | **Settle the unsure literals**: lockstep `--access` over all replays with `--unsure const` and `--unsure offset` builds; new X6 rules from what that finds; review of the rest in the Ghidra view; counts before and after | Y4; residue report per program |
| WP9 | **Variant**: the GOG crack as a switch in its overlay module; build and SHA-1 | Y5 |
| WP10 | **Library from the original libraries**: map each matched module to its object in `CL.LIB`/`CS.LIB`/`OVERLAY.LIB` of TC++ 1.00, BC++ 2.0 or BC++ 3.1, and C0 to `C0L.OBJ`/`C0S.OBJ`; split their `_DATA` and `_BSS` parts out of DGROUP; link with them | Y6 |
| WP11 | **Phase 3 work list and documentation**: per program the game modules with size, functions, share named, callers and callees, the modules shared with other programs (`derived/re/matches.tsv`) and the Y4 residue; status in this document; `00`, `90`, `derived/README.md` and `tools/README.md` updated | input to the Phase 3 gate |

## 6. Status

Results, experiment notes and counts as the work packages finish, as in `94` §6.

**EOB1 `START.EXE`: Y1 and Y2 met on 2026-11-06.** `tools/build/build.py eob1/start` generates
`derived/asm/eob1/start/` (36 modules: C0, the game's code, 33 library modules, the game's DGROUP data and BSS),
assembles, links and gets the original's SHA-1 in about 10 seconds. No instruction is written as bytes; 190 offsets
come from the library objects' fixups and 88 from X6 rules; the 90 *unsure* words stay numbers (Y4). Found on the way:

* **TLINK aligns empty segments.** TC++ 1.00's `C0S.OBJ` declares `_FARDATA` and `_OVERLAY_` (paragraph aligned, no
  bytes): they are why `_INIT_` starts at `1a90` after `_TEXT` ends at `1a85`. The emitter therefore writes C0 with
  every segment its object declares, in its order and alignment, and links C0 first.
* `_STACK` is not in DGROUP in TC++ 1.00's small model (`SS:SP` = `020d:0080`); `_BSSEND` marks the end of the BSS
  at `DGROUP:0622`.
* `NEARHEAP`'s code segment is paragraph aligned in `CS.LIB`: the 11 zero bytes before it at `17b5` are alignment,
  not code.
* The two startup records in `_INIT_` are `SETUPIO`'s and `SETENVP`'s (6 bytes each), in link order.
* UASM encodes as TCC did except for 16-bit immediates that fit a signed byte: the accumulator forms (`05`, `0D`,
  `25`, `3D iw`) and `81 /r iw`, 40 instructions in `START.EXE`. The `iw` macro in `tools/build/eob86.inc` writes
  them with the operands still symbolic.
* X6 (`offsets.py`): an absolute operand through a segment register that holds a plain number is a constant
  (`F000:C000`, the BIOS model byte); `hints.tsv` rows `offset`/`const` now override any rule.

**The six drivers and EOB2 `SETUP.EXE`: Y1 and Y2 met on 2026-11-06**, each built in 1–5 seconds; with `START.EXE`
eight of the twelve programs are done. One instruction in all eight is written as bytes (`aam 10h` in `SETUP.EXE`);
no offset is left without a base. Found on the way:

* **Drivers** are one segment at frame 0 with entry `0000:0000`, no stack and an uninitialised tail of `MINALLOC`
  paragraphs (1 in `CGA.OVL`, 33 in `MGA.OVL`, 97 in `XGA.OVL`). The slot table at offset 3 holds far pointers at
  odd offsets (`3 + 4k`, 40 or 48 relocations): they are paired with their segment words as `dd` symbols, and the
  jump tables the disassembly resolved give their entries at any alignment (X6 reads data words at even offsets).
* **`SETUP.EXE`** (BC++ 2.0) keeps `_INIT_` in DGROUP, and its last two bytes lie past the end of the file: TLINK
  writes up to the last byte an object set, and the startup record's padding is never set. The emitter writes
  everything past the end of the file as uninitialised. A 4-byte library module (`jmp word ptr [0bd8h]`) that
  libmatch does not match sits after `N_LXMUL`; code after the first library module is linked in its place.
* C0's segment starts are the fixup values minus the label's offset in the object (BC++ 2.0's C0 refers to
  variables inside `_DATA`, not to its start).
* String instructions with a segment override (`cs: xlat`, `es: lodsb`, 49 in the drivers) are written in MASM's
  operand form (`xlat byte ptr cs:[bx]`).
* X6: a register loaded with a value outside both DGROUP and the code segment (`FFFFh`) and then used as an address is
  a sentinel, a constant.

**The FBOV programs: Y1 and Y2 met on 2026-11-06, so all twelve programs are done.** EOB1 `INTRO.EXE` (116
modules, 1 overlay), `EOB.EXE` (147 modules, 7 overlays), EOB2 `START.EXE` (174 modules, 13 overlays) and EOB3
`CHGEN.EXE` (146 modules, 3 overlays) get the originals' SHA-1 in 25 seconds to 5 minutes each. Most of that time is
the analysis and the round trip in `build.py`. `link.py` writes the overlays, their stubs and the segment table
itself (link map kind `fbov`). The rules come from the originals and from small test programs that TC++ 1.00's
TLINK 3.0 linked in headless DOSBox-X (`tools/build/dosrun.py`).

Instructions written as bytes: `INTRO.EXE` 26, `EOB.EXE` 39, `START.EXE` 53, `CHGEN.EXE` 83. Their fields and
branch targets stay symbolic. No X6 *offset* is left without a base, and no library fixup without a target. Found
on the way:

* **The FBOV layout.** The load image is written whole, BSS and stack included (`MINALLOC` 0). A 16-byte header
  follows it: `'FBOV'`, u32 the size of the overlay data, u32 the file offset of the segment table, u32 its number of
  entries. Then each overlay: its code, its fixup list (u16 offsets of its segment words), free space to the
  paragraph and a reserve of **2 bytes for every far call inside the overlay that TLINK rewrote** to `nop; push cs;
  call near` (`90 0e e8`, TLINK 3.0 to 5.1 alike): TLINK sizes the fixup list before it drops those fixups. This
  rule gives the size of all 24 overlays of the four programs; one test program has 16 bytes more than it predicts,
  so the link map keeps each overlay's reserve (`pad`) instead of computing it.
* **Stubs** (class `STUBSEG`, paragraph aligned after `_1STUB_`): `CD 3F`, u16 0, u32 the code's offset in the
  overlay data, u16 code size, u16 fixup bytes, u16 number of entries, u16 0, 16 bytes of work area; then
  `CD 3F <u16 offset> 00` per entry, in the order of the overlay's publics that the link map lists.
* **`_EXEINFO_`** (last in class `OVRINFO`, in `_OVRGROUP_` with the overlay manager's data): the segment table, 8
  bytes {segment, end, flags, start} per segment of the load image in link order. Flags are 3 for a stub, 1 for code
  (class `CODE`, `_1STUB_` too) and 0 for anything else. The first member of a group carries the group's end; the
  group's later members get flags 4 and are listed at the group's frame plus their distance from the first member,
  with end = start − 1. Each entry's segment word is an MZ relocation with `_EXEINFO_`'s own frame. Then come 16
  bytes: TLINK's 12-byte buffer for the output name, with whatever was left in it (`r:start.exe`, `eob.exe` followed
  by `0 0 0 eo`), and the link date as day, month, u16 year. That gives 29 April 1991 for EOB1's two programs,
  3 January 1992 for EOB2's `START.EXE` and 25 June 1993 for `CHGEN.EXE`. The link map carries these 16 bytes.
* **TLINK's symbols** `__SEGTABLE__`, `__SEGTABEND__`, `__EXENAME__` and `__EXEDATE__` lie in `_EXEINFO_` without a
  group. TC++'s `OVRMAN` refers to the first two through `_OVRGROUP_` and to `__EXENAME__` through `_EXEINFO_`
  itself. The emitter writes `offset _OVRGROUP_:__SEGTABLE__` wherever an operand's frame is the group's.
* **Fixups in overlays.** A segment word in an overlay holds the segment table's byte offset of its frame's entry:
  for a group, its first member's; for the overlay itself, its stub's. The overlay's fixup list says where these
  words are. A reference to an overlay's public from outside the overlay resolves to its stub entry.
* **Segment order by class**, in the order TLINK first saw each class:
  * TC++ 1.00: `CODE`, `FAR_DATA`, `OVRINFO`, `INITDATA`, `EXITDATA`, `STUBSEG`, `DATA`, `BSS`, `ENDBSS`, `STACK`.
  * BC++ 2.0 and 3.1: `CODE`, `FAR_DATA`, `FAR_BSS`, `OVRINFO`, `STUBSEG`, `DATA`, `CONST`, `INITDATA`,
    `EXITDATA`, `BSS`, `BSSEND`, `STACK`; `_INIT_` and `_EXIT_` are in DGROUP.

  `INTRO.EXE`, `EOB.EXE` and EOB2's `START.EXE` each have one more DGROUP segment of class `DATA`, from an
  assembler module, at the end of its class after `_SCNSEG`.
* **An empty declaration places a segment.** A module that declares a segment without giving it bytes, linked
  before the segment's owner, fixes the segment's start with its own alignment. The emitter writes such declarations
  with the alignment they have in the original; without that, `INTRO.EXE`'s `seg07_TEXT` and others land one byte
  early. Libraries link in this order: `OVERLAY.LIB`'s `OVRMAN`, `OVRDATA` and `OVRUSER`, then `OVRHALT`, then
  `CL.LIB`'s modules (TC++); `CHGEN.EXE` has `OVRHALT` last in `_TEXT`.
* **UASM** refuses `repne` with string instructions other than `cmps` and `scas`, so those are written as bytes. It
  ignores a group override inside brackets: `ds:[offset G:x+4]` silently becomes an immediate. Memory operands
  relative to a group's frame are therefore written between `ASSUME seg:G` and `ASSUME seg:NOTHING`. `lea` ignores
  the `ASSUME`, so those few instructions stay bytes.
* **Round trip**: instructions written as bytes keep their listing offsets. A shorter encoding just before one is
  then still blamed on the right instruction (`xchg bx, ax` assembled as `93` where the original has 2 bytes).
* **X6 classified no far call target.** Capstone gives `ptr16:16` an immediate size of 0 and puts its immediate
  offset at the segment word, so the rule *far call target* never ran. Now it runs: in `EOB.EXE` 2,139 far calls
  name their target instead of carrying a number (EOB2's `START.EXE` had 2,977 instructions written as bytes before
  this, 53 after). The X6 counts in `94` §6 (2026-11-04) predate the fix.
* **Offsets in overlay code pointed into the overlay.** The emitter resolved every offset found in an overlay
  against the overlay itself, whatever frame the operand had. An operand into DGROUP or far data whose offset
  happened to lie inside the overlay's size got an overlay label: the bytes were the same, but a shifted build would
  break. That hit 206 operands in `EOB.EXE`, and 1,992 others got no base at all. The overlay's own code segment
  is now a frame of its own (`OWN`); every other frame is one of the load image (DGROUP, far data, resident code).
* **Search switches**: Borland's compilers write some `switch` statements as `mov cx, N / mov bx, values /
  L: cmp ax, cs:[bx] / je J / add bx, 2 / loop L / … J: jmp cs:[bx+2N]`, with N case values followed by N target
  words. The disassembler
  found them (`cfg.py`), but its table list gave the case values' address as the table's. The emitter then
  matched no target words, and X6 took the case values for jump table entries, so case values that lay inside the
  code segment had become code labels. `all_tables()` now gives the target words' address and `case_values()` the
  case values, which X6 calls constants. `EOB.EXE` now names 442 table entries instead of 285, and 109 data words as
  offsets instead of 379.
* **New X6 rules**, for the values left over:
  * A register loaded with a value and then moved into a segment register holds a segment (`mov ax, 0A000h /
    mov es, ax` in `INTRO.EXE`): a constant.
  * A stored code pointer, an address argument or a table base (`[bx-2]`) whose value lies outside both DGROUP
    and the code segment is a sentinel or a negative displacement (`FFFFh`, `FFFEh`): a constant.
  * A table word past the end of its code segment is data after an overestimated table: a constant.
  * An absolute operand through CS past the end of its code segment is *unsure*. `INTRO.EXE` writes `cs:[8084h]`
    from a segment 707 bytes long; at the original layout that is `DGROUP:28C4` in the BSS. (WP7 decided it: such an
    operand is an offset when its linear address lands in DGROUP, and the emitter writes it relative to the code
    segment's own frame, which UASM and our linker honour.)
* **A group member through its own frame**: BC++'s `OVRDETEC` loads `_VDISKSEG_`'s own frame into DS, while the
  emitter keeps that segment in `_OVRGROUP_`. Such operands are now written with the segment as the frame
  (`ASSUME ds:_VDISKSEG_`, `offset _VDISKSEG_:__BootHandler`). That resolved the 9 library fixups without a target
  in each of EOB2's `START.EXE` and `CHGEN.EXE`.

**WP5 done on 2026-11-06: the rebuilt programs run in the harness.** Every build writes `built.json` beside its
output: the program, the file name, its SHA-1 and the original's. `oracle.py run --rebuilt <build>` looks for the
game's file of that name with the original's SHA-1 and puts the built file in its place in the writable overlay
(`--use NAME=PATH` does the same for one file); the replay's `exe` lines accept the built SHA-1, and the report
lists what it used. `tests/run.py --rebuilt build/asm` runs all 15 replays against the byte-identical build in
about 3 minutes: all pass, a check of the plumbing rather than of the builds.

**WP6 done on 2026-11-06: `tools/oracle/lockstep.py`.** It plays a replay against two builds (the originals and a
padded build, say) and reduces each block executed to a key: program, module, segment and offset in the module's
piece, less the padding at the piece's start (from `layout.json`, which the linker writes beside every build). Blocks
in an FBOV overlay buffer are keyed the same way. The overlay's stub tells where the buffer is: the first word of
its work area (offset `10h`) is the segment the overlay manager loaded it at, 0 when it is not loaded, and the word
at `08h` its code size. It reads them again after every block of the overlay manager or a stub. Blocks outside
any layout (the harness's BIOS and DOS, code copied at run time) are keyed by their bytes. A program loaded later
hides the one it was loaded over (EOB1's `START.EXE` loads `INTRO.EXE` and `EOB.EXE` over itself with INT 21h
`4B03h`). The first differing key is reported with the blocks before it, both sides disassembled, and the call
chain: the blocks whose calls are still open, best effort, because a hardware interrupt has no call. On EOB1's intro
to tick 200 that is 743,210 blocks, and all but 9,548 of them map to a module. Added for WP7 and WP8:

* `--access TICK`: from that tick, each memory write becomes a key too. It names a piece (program, module,
  segment, offset), or else the heap above the base program (an offset from the end of its image, which moves
  with its size), or else a linear address. Reads are not watched. With a read hook over conventional memory,
  Unicorn 2.1.4 runs EOB2's `START.EXE` wrongly, even when the hook does nothing: a far return after
  `farmalloc` lands in zeros. Write hooks leave the run alone.
* `--resync N`: after a divergence, look for B's key in the next 2,000 keys of A and carry on, up to N times.
  Timer interrupts that split a block at a different instruction then show as short divergences. They are back
  in step after a few blocks. They do not hide the divergence that matters.
* `--tail`: run B alone and show how it ends: the last blocks, the call chain and the last block disassembled.
* `--from TICK`: play both runs to that tick unwatched and compare from there (a late failure in a long replay).
  Unicorn instruments a block for the hooks that exist when it translates the block, so the hooks that go in at
  that tick come with a flush of the translation cache; without it the blocks translated earlier ran unseen, and
  a comparison from a tick saw a few dozen blocks where the game ran a hundred thousand.
* `--values`: the value of each write to video memory and of every one-byte write (with `--access`), and AX to DX
  of each block of the harness's BIOS and DOS, join the keys. A frame drawn from a wrong table, or text that INT 10h
  writes from a wrong string, then shows at its first pixel or character. Segment values, the DOS memory sizes that
  `STACK_SHIFT` changes and the file offsets of a padded FBOV program differ legitimately between the builds, so it
  is for `--from` near the failure, with `--resync`.
* Stack writes outside the image are keyed relative to SP (`STACK_SHIFT` moves the stack), and each process works
  in its own `build/lockstep/<pid>/`: runs side by side had shared one folder of game files and spoiled each other.

**WP9 done on 2026-11-06: Y5 met.** GOG's `EOB.EXE` (v1.7) differs from the CD's in one byte, `74` → `EB` at file
offset `39C47h`, which is `o2106:0c77`: the `je` after the `strcmp` of the copy-protection answer becomes a `jmp`,
so every answer counts as right. A `hints.tsv` row `variant<TAB>o2106:0c77<TAB>GOG<TAB>jmp short<TAB>evidence`
makes the emitter write that instruction as

    IFDEF GOG
        jmp short l_o2106_0c92                          ; GOG o2106:0c77: v1.7, the copy-protection answer always passes (74 -> EB)
    ELSE
        je l_o2106_0c92                                 ; o2106:0c77
    ENDIF

`build.py --variant eob1-gog` assembles the committed source with `GOG` defined into `build/asm-eob1-gog/` and gets
GOG's SHA-1 (`61a22a94…`) in a second; a run over all programs builds the variants too.

**WP10 done on 2026-11-06: Y6 met.** `build.py --lib original` links each program's committed source with the
compiler's own objects in place of every module that is one: C0 from `C0S.OBJ`/`C0L.OBJ`, the matched modules and
the data-only ones (`FILES`, `CTYPE`, `OVRDATA` …) from `CS.LIB`, `CL.LIB` and `OVERLAY.LIB`, cut out of the library
from their `THEADR` to their `MODEND` (`linkmap.json` lists them as `libobjects`). All twelve programs get the
original's SHA-1 that way, every library module from its object: 38 objects in EOB1's `START.EXE`, 84 in
`INTRO.EXE`, 85 in `EOB.EXE`, 60 in EOB2's `SETUP.EXE`, 91 in `START.EXE`, 98 in `CHGEN.EXE` (the drivers have
none), in about a second each. For that the source had to hold what each
object holds and name what each object names:

* **Each library module's data in its own module.** The emitter gives every library module its own data, BSS and
  overlay manager segments instead of leaving them inside the game's DGROUP module. TLINK lays out a segment's
  contributions in module order: C0's, the game's, then the library modules' in the order TLINK took them. That
  order is the code's, merged with the order of the pieces whose place is known (by a public that a fixup names, or
  by the module's own fixups into the segment, exact for statics and BSS too). Modules without code (`FILES`,
  `FILES2`, `HEAPLEN` …) go where their data says. A segment is split only when the whole chain fits: every known
  piece where it was found, the bytes equal, the gaps zero; else it stays in the game's module and the report says
  why.
* **Empty segments count too.** Every module of `CS.LIB` declares `_DATA` and `_BSS`, mostly empty, and TLINK
  aligns each declaration: in EOB1's `START.EXE` the BSS of `SEARCHP` ends at an odd address and `STRCPY`'s empty
  `_BSS` (WORD) puts `_BSSEND` one byte later, where C0 has it.
* **Game data among the library's.** EOB2's `START.EXE` has 1,246 bytes of the game's `_DATA` (the sound code's
  strings, `"%s.SND"` …) after `OVRDATA`'s 4 bytes and before `CL.LIB`'s, and `CHGEN.EXE` has game data and BSS
  after all of the library's. Such bytes become a game data module of their own (`dgroup2` …) at that place in link
  order. Which modules TLINK had there (a library of Westwood's after `OVERLAY.LIB`, a segment of another name in
  the same class) is open.
* **Names as the objects use them.** Every public of a library object names its address, an empty segment's too:
  `SETUP.EXE`'s `REALCVT` jumps through `[0BD8h]`, which is C0's `__RealCvtVector`, an empty `_CVTSEG` at the start
  of `_INIT_`. The label stays in the module whose object defines it. The game's `main` is `_main` also when C0L calls
  it far. Every name a library object imports is public. Where the game points inside a library module at no
  public (EOB1 patches the `int 21h` in C0's `__exit`; `CHGEN.EXE`'s exit hooks default to a static `retf` in
  `EXIT`), the operand is the nearest public plus a distance (`offset __exit+18`); a far pointer with a negative one
  is written as two words, as `dd` would put the sign into the segment word.
* **Same code, other module.** BC++ 3.1's `CL.LIB` holds pairs with the same bytes (`STPCPY`/`_STPCPY`,
  `FMEMCPY`/`MEMCPY` …); libmatch took the first by name. The one TLINK took is the one whose publics the other
  matched modules import (7 in `CHGEN.EXE`). `OVRDATA`'s `ret`/`retf` (two bytes, too few to match) and `REALCVT`'s
  four were game code modules of exactly their bytes; they are those modules' code now.
* **What TLINK writes.** The overlay manager's trap `__OVRTRAP__` holds `CD 3F` (`int 3Fh`) in the program and zeros
  in `OVRDATA`'s object: our linker writes it, as TLINK does. TLINK 5.1 (`CHGEN.EXE`) writes a far jump into its own
  segment as `nop; nop; jmp near` (`90 90 E9`), as it writes a far call as `nop; push cs; call near` (`94` §6); our
  linker does both for a TLINK 5 link map, and libmatch accepts both, which found `SETARGV`, `SETBLOCK` and
  `SETENVP` in `CHGEN.EXE` (90 code segments matched, 87 before).
* `_ovrbuffer` is the game's own in EOB1 and EOB2 (TLINK took no `OVRBUFF`).
* X6 had taken `mov cx, 4` (a loop count) in `START.EXE` for the start of C0's copyright banner at `DGROUP:0004`;
  C0's own strings are now left to C0's fixups.
* **EOB2's `OVRMAN`** (a version the library does not hold, so source) reaches each overlay's stub through ES:
  `es:[10h]`, the segment the overlay is loaded at, had become OVRSWAP's one-byte flag in the OVRGROUP frame, and
  `es:[20h]` OVRDETEC's data; neither has a public. `hints.tsv` now takes the 15 `10h` words through the stub
  template's own frame (`__OvrHeapPtr`, as the manager's `__OvrDosHandle` at `18h` already was) and the 6 entry
  offsets (`20h`, `23h`) as constants. Its other stub fields below `20h` are still written as C0's `DATASEG@+k` or the
  overlay data's labels: the same bytes in every padded build, as neither moves; they go to Y4's residue.

**WP7 done on 2026-11-06: Y3 met. WP8: Y4 as far as it goes (best effort).**
`build.py --pad16`, `--pad2` and both together build all twelve programs into `build/asm-pad16/` and so on;
`tests/run.py --rebuilt build/asm-pad16` runs the 15 replays against them, each with a time limit of 900 seconds (a
shifted build that hangs fails its replay instead of blocking the suite). Every failure was traced with `lockstep.py`
to a word that held an offset as a number, or the reverse, and fixed in the database or the rules, never in the
generated source. What made that work:

* **The heap stays where it was.** A padded program is larger, so C0 would put its heap, and every buffer the game
  allocates, higher; EOB1's far heap also grows its DOS block in 1 KB steps from the PSP, so its calls to DOS came at
  other moments. `link.py` therefore places the stack of every padded program exactly `STACK_SHIFT` (C0h paragraphs,
  3 KB) above where the map has it, and the oracle loads the program that much lower (`oracle.py load_shift`): the
  heap, the DOS memory blocks and their steps are the original's, and outside what the padding moved a padded run
  executes the original's instructions.
* **Time is the instruction count**, so a padded build may be slower only where a loop runs over a size the padding
  changed. Two do: the overlay manager moves a padded overlay with 8 more words, and both games load a graphics
  driver into a heap block of 64,000 bytes and shrink it to the size the driver's init reports (`mov bx, offset end
  / mov cl, 4 / shr bx, cl / inc bx`), so a padded driver moves every later block (EOB1's far heap then grows at
  another moment, `lib_fbrk`). Hence two more builds. `--pad16r` pads everything but the overlays and the drivers;
  no size loop changes, so its replays must give the golden records exactly. `--twin16` pads nothing but appends 16
  zero bytes to each overlay and each driver file (`link.py overlay_tail`) and puts 16 uninitialised bytes before
  each driver's end label (the `TWIN16` switch), so its sizes are `--pad16`'s while nothing moves; `--pad16` and
  `--pad16 --pad2` must give the twin's records exactly (`tests/run.py --expect build/asm-twin16`). The twin's end
  label came late: until then the twin's driver blocks stayed 16 bytes smaller than pad16's, and every heap buffer
  of the game after them sat 16 bytes lower (the TGA driver copied the screen into one at tick 305). **Y3 is
  checked that way**: pad2 and pad16r against the golden sidecars, pad16 and pad16+pad2 against the twin's records.
* **Library data of modules libmatch does not match.** The overlay manager's hook defaults (`__OVRHOOK__`, the three
  `__CALLEXT*` near pointers) belong to `OVRDATA` and `OVRDAT`, which have no code to match, and EOB2's `OVRMAN` is a
  version the library does not hold. The emitter now takes every unmatched module of the program's libraries whose
  publics the matched modules want and places its data by those publics; the pair of words of an `_EXIT_` record is
  a far pointer.
* **New X6 rules** (`offsets.py`'s docstring has them all):
  * near pointer tables, `shl bx, 1 / mov di, [bx+T]` with DI then used as an address or stored to a pointer
    variable: the AdLib driver's ten channel records and 14 voice records behind tables at odd addresses in its code
    segment (unshifted, the music was wrong from tick 5, the timer's timing with it, and EOB2 quit at tick 964); and
    **tables of pointer lists**, `shl bp, 1 / mov bp, cs:[bp+T] / … / mov bp, cs:[bp]`: every graphics driver keeps
    its glyph masks so, 24 pointers at an odd address (`cs:1f39` in EOB2's `MGA.OVL`), each to 8 pointers to the masks
    of one width at one bit offset, 216 words per driver that X6 had read at the wrong alignment. A pointer table ends
    where an immediate names another address: EOB1's `seg21` has 16 pointers at `cs:15f5` and then the `xlat` table
    at `cs:1615`, whose bytes `0 1 2 3` read as the words `0100h` and `0302h` (pad16r drew the EGA wall shapes from a
    shifted table at tick 32106);
  * a graphics driver's init returns AX = its link routine and BX = its end; both are offsets;
  * an operand indexed through CS (or DS/ES holding CS, or `cs:[bp+disp]`) into the code segment, from 100h up, and
    below 100h where the bytes there are data (INTRO's keyboard tables, `cs:[si+70h]`); a driver's segment includes
    its uninitialised tail (`MINALLOC`: MGA's buffers at `cs:250Ah` and `cs:260Ah`);
  * jump table bases, counts next to far pointer pairs, table bases added to their own entries, far pointers to
    `seg:0000`, addresses through a fixed segment;
  * a parameter passed on with `push [bp+d]` takes the use of the callee it is passed to (`int86` hands its REGS
    pointers to `int86x`: SETUP's video probes); in `push cs / call near` the pushed CS is no argument. SI and DI,
    which Borland C's callees keep, are followed past direct calls to their first use, and a register pushed again
    takes the use its next callee makes of it (SETUP's centred-text routine hands its string to `strlen`);
  * a pointer comparison: `mov cx, 0C1h / xor cx, si / or ax, cx / … / je`, where the function also addresses
    `cs:00c1h` (EOB1's `EGA.OVL` and EOB2's `XGA.OVL` test whether the caller passed back their own state block);
  * AX of a one-operand `mul`/`imul`/`div` and of `cwd`/`cbw` is an arithmetic use: `mov ax, 4 / imul dx` is a
    count, not an address;
  * a switch's case values and targets are read at their own alignment (EOB1 `ovl01`'s key switch at `cs:0d33`
    has them at odd addresses; read at even ones, the keys `8001h`–`8006h` looked like pointers);
  * the offset half of a far pointer a function builds in its frame, also when stored as an immediate (`mov
    [bp-2], ds / mov word ptr [bp-4], 3DEh`) or passed on as a pair (`push [bp-2] / push [bp-4]`);
  * a table base added to a scaled index and pushed as the offset half of a far pointer argument: EOB1's `push ds
    / mov ax, [d] / mov dx, 0F3h / imul dx / add ax, 0F582h / push ax` passes a party member's name (records of
    0F3h bytes at `DGROUP:F580h`), and EOB2 does the same with its records of 159h bytes at `DGROUP:E608h`. Most of
    pad2's EOB1 failures were this one pattern;
  * the run after a load follows direct jumps (`push ds / mov ax, 5E2Ch / jmp short L / … L: push ax`), and
    after `add`/`sub` only to a push (`add ax, 0F597h / jmp short L / … L: push ax`, a field of a party member's
    record): the CGA driver's `add di, 1FB0h / jmp short top` steps to the next scan line, and the graphics
    drivers' `0140h` and `7F60h` are strides too;
  * the offset half of a far pointer in memory as well as in the frame: `mov dx, 9 / imul dx / add ax, 0B894h / …
    / mov [bx+0EF6Ah], ax / mov [bx+0EF6Ch], ds` points at a block of EOB1's maze (9 bytes each at `DGROUP:B894h`;
    pad2 read a block 2 bytes off at tick 13419 in `eob1-combat` and drew its frames 25 ticks early);
  * a register loaded with 100h or more and first used as an address past a conditional jump, along its
    fall-through path: the TGA driver's `mov bx, 30Ah / … / or al, al / je N / mov ah, al / xlat cs:[bx]` mask table
    (six words in all: drivers' `xlat` tables, an XGA buffer, a CHGEN list);
  * fewer false code pointers: an immediate stored to a location an indirect call reads is a code pointer, but where
    the call was resolved only by the address-taken fallback (every function whose address the program takes, a
    location 'field n behind any pointer'), only a value that is one of those functions' entry offsets counts.
    EOB1's `les bx, [bp+0Ch] / mov word ptr es:[bx], 16h` stores a limit through a pointer argument; a far call
    through field 0 of some other pointer had made the 16h a label in `ovl05`, which pad16 moved to 26h (tick
    26080 in `eob1-newparty`). Ten words per game went back to numbers;
  * the run follows a register copy: the CGA driver's `mov bx, 4B1h / … / mov bp, bx / add bp, ax / mov al,
    cs:[bp]` reads one of its dither tables (pad16 drew the first CGA frame from a shifted table at tick 95);
  * a value below 100h in a register that indexes a table at a displacement of 100h or more is an index:
    CHGEN's `mov bx, 0FFh / L: mov al, [bx+16A6h] / … / dec bx / jge L` counts the colours down through 256 flags;
  * an unsure displacement equal to one decided as an offset in the same code segment names the same table: EOB1's
    `seg06` reads `ds:[bx+175Ah]` eight times, two of them executed in the replays (run time: a table base), and
    pad2 broke at the six others (a wrong number to `sprintf` at tick 9645 in `eob1-camp`). That decides 313 more;
  * a string start in DGROUP with a neighbouring word of the same value, or an unsure one far from it, is no string
    start but table data: EOB1's `2318:0004` and `000c` hold `26FFh`, an `0FFh` byte and a `&`, which pad2 moved by
    2 (`eob1-combat`, tick 13507). 39 words went back to unsure;
  * a far pointer returned in DX:AX with the segment copied through the stack, `push cs / pop dx / mov ax, 312Bh`:
    EOB2's `XGA.OVL` and `MGA.OVL` hand the game their colour tables so, and pad16 converted a sprite through a table
    16 bytes too low (`eob2-ega`, tick 4445); and a pair pushed segment first, `mov si, 322Bh / push ds / push si`;
  * the run after a load goes 64 instructions along the fall-through path, through `xchg` (`xchg bx, dx / mov al,
    cs:[bx+0F6h] / xchg bx, dx / … / xlat cs:[bx]`), and where that finds no use, both ways at each conditional jump:
    a word used as an address on some path and in no other way on the others is an offset. The `xlat` tables of
    EOB1's `MCGA.OVL` (35 instructions after `mov bx, 30Ch`), `EGA.OVL` and `CGA.OVL` (`mov dx, 1F9h / … / je L / mov
    dx, [bp-14h] / … / L: … / xchg bx, dx / xlat`: only the jump's path keeps DX) broke pad16's EOB1 replays;
  * `add` of a table base to an unscaled index pushed with DS, where the function also reads the table through DS:
    `push ds / mov ax, si / add ax, 0F1ECh / push ax / call far _strcpy` next to `mov al, [si+0F1ECh]`, EOB2's word
    wrap (pad2 copied from 2 bytes off, the recursion that breaks the line never ended, and the stack ran into the
    driver at tick 26240); CHGEN has the same routine. Not `mov ax, [bp-4] / add ax, 97h / push [bp-2]`, a field of a
    record somewhere else;
  * the segment stored before the offset, `mov [bx+0DEDEh], ds / mov [bx+0DEDCh], ax` (EOB2's `ovl01`: 10-byte
    records at `DGROUP:A360h`), and an `add` followed through a jump to such a store (`add ax, 0E691h / jmp short L /
    … / L: mov [d_cc2c], ds / mov [d_cc2a], ax`);
  * 100h in a register that indexes a table at a displacement of 100h or more is an index too: EOB2's `XGA.OVL`
    fills its colour table by `neg bx / add bx, 100h / … / mov cs:[bx+2F2Bh], al`, which pad16 moved by 16 entries;
  * a value added to a register that was already used as an address just before is the step of a pointer, not a
    table base: `stosb / … / add di, 1FFEh` and `sub di, 5F64h` walk the interlaced CGA screen in the `seg21` of
    both games (50 words that pad2 moved by 2 in `eob1-cga` and `eob1-tga`);
  * two tests now come before the string-start test, as a string can start at any value: an `add`/`sub` on a
    register just loaded as the offset half of a far pointer is a step within the block it names (`mov ax,
    [d_e4d0] / mov dx, [d_e4ce] / add dx, 1770h`: EOB2's `seg03` carves its buffers out of one far block, and the
    portraits' buffer sat 2 bytes off in pad2; it broke `eob2-ega`, `eob2-camp`, `eob2-newparty` and
    `eob2-intro-full`, the first where a portrait copied at tick 11,963 was drawn at 32,278); and one on a register
    last stepped by another constant of 100h or more, past string instructions and near calls, steps it again (`add
    di, 1FFEh / call near ptr blit / sub di, 1FB2h`: nine words of EOB1's `seg21`, a wall drawn 2 bytes off at tick
    16,764 in `eob1-cga`);
  * a table base added to a sum one of whose addends was just scaled: `shl ax, 1 / shl ax, 1 / pop dx / add dx, ax
    / add dx, 30E6h / mov [bp-2], ds / mov [bp-4], dx` picks a row of EOB2's monster proximity table, which pad2
    read 2 bytes off (`eob2-combat`: another branch at tick 69,499, a frame one tick late at 69,760); EOB1 has the
    same tables at `329Bh` and `32C3h`. Not `mov dx, [bp+6] / add dx, ax / add dx, 0DDh`, a field behind a far
    pointer argument.
* **The flow analysis kept a dead path's segment registers.** It runs linearly and keeps DS and ES across a jump
  target; after `pop ds / jmp far [m]` the label behind took DS as unknown, though its only jump came with DS known.
  A label that nothing falls through to now takes the segment registers of the jumps to it, and a label reached by
  falling through keeps the stack too: CHGEN's `seg01` loops `push ds / mov ds, cs:[0e18h] / L: … / pop ds`, and DS
  is CS again after the pop. That named the timer handler's countdown in EOB1's `seg22` and EOB2's `seg24`
  (`ds:[8]` through its module's own frame, not `DGROUP:0008`).
* **Hint rows** where no rule decides: EOB2 `OVRMAN`'s `__ReadOvrDisk` offset (`04C7h`, compared and stored) and five
  `_OVRGROUP_` words after a `pop ds`; SETUP's four video probe records; the sound drivers' getters; and the timer
  countdown's reload value, 15, in both games. C0's empty `_CVTSEG` starts at the countdown's address, so REALCVT's
  `jmp word ptr [__RealCvtVector]`, which never runs, seemed to read a code pointer there, and X6 took the 15 for one
  (the padded build reloaded 31 and parted at tick 212); a rule that keys on `_CVTSEG` would be fragile, hence the
  rows. CHGEN's colour component variables at `cs:10c0h`–`10cah` (pushed with TC++'s `push ax / push bp / mov bp, sp
  / mov word ptr [bp+2], imm / pop bp`, an idiom no rule reads), its IFF chunk names at `cs:48b8h`, and its colour
  lists at `cs:14a6h` and `cs:17a6h` (`mov di, 14A6h / push cs / pop es` ahead of a conditional jump, so no rule sees
  the `stosw`); the CGA driver's two dither tables at `cs:04b1h` and `cs:05b1h`, which it toggles by XOR and reads
  far behind the loads (five rows); `MGA.OVL`'s colour table at `cs:270ah`, loaded into BX ahead of a jump through
  a code pointer stored at run time (two rows); EOB2's first DGROUP data, `EoB2DscDimData1` at `DGROUP:0092`, which
  `ovl01` reads as `mov al, [bx+92h]`, a displacement below 100h that X6 takes for a field (pad2 drew the walls from
  2 bytes off at tick 22,847 in `eob2-combat`).
* **Lockstep** (WP6) gained `--from` with a flush of Unicorn's translation cache, `--values` (video memory, every
  byte written, and the BIOS and DOS registers), keys relative to SP for the stack, and a work folder per process.
  The byte values found the `xlat` table: the same block wrote the same address with another value. Where lockstep
  sees nothing (word writes carry no value in its keys, and the harness's DOS file reads are no CPU writes), a
  write hook on one differing byte, run in both builds, leads back: the screen byte to the copy that wrote it, its
  source to the copy before, and so on to the pointer that was 2 bytes off (`eob2-ega` went back from tick 32,278
  to 92). A suite that stops on a crash reports FATAL, not the earlier frame that already differed; lockstep
  `--resync k-1` prints the context of the k-th divergence.

**Run-time evidence for the unsure displacements (WP8).** Lockstep finds one word per round. For the 1,547
displacements X6 leaves unsure, `tools/re/unsure.py targets` lists the instructions, `tools/oracle/optrace.py` plays
every replay with the originals and records at each of them the segment the operand used and the register part of
its address (two passes per replay: the first finds where each overlay is loaded; per-address code hooks, removed
after 2,000 samples), and `unsure.py decide` classes each word executed: a **table base** (an offset) when the
segment is DGROUP, the code segment or one other frame in the image and the register part always stays below the
displacement; a **field** (a constant) when the register part is a pointer, at least 100h and at least the
displacement; **run-time memory** (a constant) when the segment lies above the program, in the heap. Its `--write`
puts them into `derived/re/<game>/<program>/runtime.tsv`, which `offsets.py` reads for words its rules leave unsure.
Of 754 displacements executed in the 15 replays, 648 are table bases, 72 fields, 32 in run-time memory and 2 stay
open (the register part runs through 0 to FFFFh). Among them were the backslash checks of a path at `[bx+0F108h]`
(EOB2 `START.EXE`) and `[bx+0AA74h]` (`CHGEN.EXE`), which broke pad2 at tick 0.

**Y3 met** (2026-11-06, all twelve programs, 15 replays each; the rules and hints as committed):

| Build | Checked against | Replays passing |
|---|---|---|
| `--pad16` | the twin's records (`--expect build/asm-twin16`) | 15 of 15 |
| `--pad16 --pad2` | the twin's records | 15 of 15 |
| `--pad16r` | the golden sidecars | 15 of 15 |
| `--pad2` | the golden sidecars | 15 of 15 |

Every program is padded in at least two of the passing builds (`pad16` and `pad16 --pad2` pad all of them; `pad16r`
all but the overlays and drivers). The way there, as the failures fell: pad16 8 → 15, pad2 3 → 15, pad16+pad2
3 → 15 passing replays. The replays execute about half of each program (`94` §6), so Y3 proves the executed paths;
the rules and the hint rows decide the rest statically, and what they leave unsure is Y4's residue.

**Y4 (best effort).** X6's unsure words before WP7 and WP8 (the analysis database at the start of 2026-11-06) and
now (`offsets.py --tsv`); "decided by run time" counts the words `runtime.tsv` settles, which the rules leave unsure:

| Program | Unsure before (imm / disp / data) | Unsure now (imm / disp / data) | Decided by run time |
|---|---|---|---|
| EOB1 `START.EXE` | 20 / 12 / 82 = 114 | 16 / 9 / 83 = 108 | 0 |
| EOB1 `CGA.OVL` | 59 / 18 / 621 = 698 | 52 / 14 / 578 = 644 | 4 |
| EOB1 `EGA.OVL` | 58 / 4 / 223 = 285 | 55 / 0 / 198 = 253 | 4 |
| EOB1 `MCGA.OVL` | 46 / 18 / 365 = 429 | 43 / 14 / 149 = 206 | 4 |
| EOB1 `TGA.OVL` | 47 / 18 / 271 = 336 | 43 / 14 / 225 = 282 | 4 |
| EOB1 `INTRO.EXE` | 141 / 75 / 1,338 = 1,554 | 135 / 16 / 1,343 = 1,494 | 19 |
| EOB1 `EOB.EXE` | 355 / 571 / 5,920 = 6,846 | 334 / 118 / 5,924 = 6,376 | 293 |
| EOB2 `SETUP.EXE` | 27 / 11 / 185 = 223 | 17 / 2 / 185 = 204 | 8 |
| EOB2 `MGA.OVL` | 33 / 4 / 217 = 254 | 30 / 0 / 185 = 215 | 4 |
| EOB2 `XGA.OVL` | 50 / 4 / 823 = 877 | 44 / 0 / 631 = 675 | 4 |
| EOB2 `START.EXE` | 453 / 689 / 7,557 = 8,699 | 374 / 227 / 7,565 = 8,166 | 301 |
| EOB3 `CHGEN.EXE` | 176 / 123 / 1,283 = 1,582 | 143 / 36 / 1,288 = 1,467 | 38 |
| **All** | 1,465 / 1,547 / 18,885 = **21,897** | 1,286 / 450 / 18,354 = **20,090** | 683 |

1,807 fewer words are unsure: 683 settled by the run-time evidence, the rest by the rules WP7 added (net: the
string-start test sent 39 back to unsure). The displacements fell from 1,547 to 450, all but 2 of them never
executed in the replays. What stays unsure is mostly data: 18,354 words of tables of small numbers in DGROUP and the
drivers' data in code, which no instruction addresses as a pointer table; and 1,286 immediates (the run-time
evidence covers displacements only). They stay numbers (the default, `--unsure const`); the padded builds pass with
them so. The residue per module is in `docs/data/phase3_worklist.tsv` (columns `unsure imm/disp/data`, WP11) and
goes to Phase 3, where each module's C source names its data anyway. `build.py --unsure offset` writes every unsure
word as a symbol instead; padded, that moves all of them at once, so it serves to test a suspect word, not as a
build to pass. Lockstep over `--unsure` builds (WP8's first plan) gave way to the run-time evidence, which decides
every executed displacement in one pass over the replays instead of one word per lockstep round.

**WP11 done on 2026-11-06: the Phase 3 work list.** `tools/re/worklist.py` writes `docs/data/phase3_worklist.tsv`,
one row per game module of the twelve programs as the emitter cut them (243: code segments, overlays, the drivers
and the game's DGROUP data), with its bytes, functions and named functions, the modules that call into it and that
it calls, the functions other programs share (885 of 2,875, by `derived/re/matches.tsv`) and Y4's residue in it
(17,883 unsure words; the other 2,207 lie in C0 and library modules, which Route M takes from the original
objects, Y6). The largest are EOB2 `START.EXE` (86 modules, 959 functions), EOB1 `EOB.EXE` (62, 808), `CHGEN.EXE`
(53, 406) and `INTRO.EXE` (32, 228). Only 56 functions have names yet. `00`, `90`, `derived/README.md` and
`tools/README.md` are updated. **Phase 2's exit criteria are met** (Y4 as best effort); Phase 3 starts at its
decision gate (`90` Phase 3).

## 7. Order

1. **EOB1 `START.EXE` end to end** (WP1–WP4): small model, 3 relocations, no overlays. First byte-identical
   program; most of WP2's encoding table comes from it.
2. **The six drivers and EOB2 `SETUP.EXE`**: MZ relocations, data in code, no FBOV.
3. **The FBOV programs**: `INTRO.EXE` (one overlay), `EOB.EXE`, EOB2 `START.EXE` (run-time patches of the overlay
   manager and the exit code, emitted as the original bytes), `CHGEN.EXE` (TLINK 5.1). **Y1 and Y2 met.**
4. **WP5, WP6, then WP7 and WP8 together** until **Y3** holds; Y4 settles alongside. **Y3 met; Y4 done as best
   effort, its residue listed for Phase 3.**
5. **WP9** (Y5) and **WP10** (Y6). **Y5 and Y6 met.**
6. **WP11** and the Phase 3 gate (`90` Phase 3; Route M is already decided). **WP11 done; the gate is next.**

For calibration: Phase 1, budgeted at 1–1.5 PM, met its exit criteria within two days of starting
(2026-11-03 to 2026-11-04), and its generated replays were finished on 2026-11-05.

## 8. Owner decisions (all decided 2026-11-05)

1. **D1: the generated assembler source is committed** to `derived/asm/`. This repository stays private; a separate
   public repository comes later (§4).
2. **D2: variants: EOB1 GOG and EOB2 GOG** (English 1.1, the base target). No translations: the project will not
   include them, so EOB2 1.6 de and 1.0 es are out, and so is EOB2 1.0 en. The EOB1 Unofficial Patch becomes optional
   game rules and features that can be switched on at the start of a game (`90` Phase 8), not a rebuilt binary.
3. **D3: Phase 2 runs through to completion** without stopping for input between tasks, as Phase 1 did.

Nothing new has to be obtained: UASM, TASM 2.51 and 3.1, the TLINKs of TC++ 1.00, BC++ 2.0 and BC++ 3.1, and
DOSBox-X are installed and pinned (`tools/toolchain.lock`).

## 9. Risks

| Risk | Effect | Mitigation |
|---|---|---|
| TLINK details no rule explains (relocation order, stub fields, the overlay area's trailer) | Y1 delayed | record them in the link map keyed by module and offset, which also survives padding; find rules by experiment with the original TLINKs only where a later phase needs them |
| UASM encodes some instructions differently from TCC, BCC or TASM | Y1 delayed, less readable source | WP2's round trip lists every form; macros keep the operands symbolic; TASM 3.1 assembles the same source if UASM fails at something |
| EOB1's DGROUP has 16 bytes of headroom | Y3's DGROUP padding stays small; Phase 3 C that grows EOB1's data cannot link in the original layout | 2-byte pads at several points, each in its own build; Phase 3 matches sizes anyway; Phase 4's native build has no 64 KB group |
| Padding changes instruction counts (a loop over a size, a check of free memory, the overlay buffer size) and so the timing of interrupts | a padded replay diverges for a reason that is not a wrong literal | pad only where nothing iterates; explain every count difference; lockstep shows the first divergence and its cause |
| The replays execute about half of each program (`94` §6) | Y3 proves the executed paths only | static X6 rules and hint rows decide the rest; new scenarios where a gap matters; the residue is listed for Phase 3 (Y4) |
| Code that reads its own layout (the `EXEC` blob copying itself, the overlay manager reading the EXE by file offset, run-time patches at fixed offsets) | a padded build fails | sizes written as label differences; FBOV offsets computed by the linker; patch targets checked as X6 items in the padded builds |
| The database cache goes stale after a hint change | a build from old facts | cache keyed by the program's SHA-1 and the hashes of the analysis tools and hints |
