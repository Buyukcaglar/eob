# 20 — Eye of the Beholder I & II (DOS): Westwood engine binaries — disassembly / recompilation analysis

Targets: EOB1 v1.7 (`_extracted/eob1/cd_eye_pak/`, pristine; GOG = same + 1‑byte crack) and EOB2 v1.1 en‑US
(`_extracted/eob2/gog/en-US/`), with EOB2 v1.0 / de / es and EOB3's `CHGEN.EXE` as secondary targets.
Tools: `tools/survey/bovl_map.py` (segment/overlay map), `exeinfo.py`, `funcmatch.py`, `bindiff16.py`, `pak.py`.
Raw outputs: `docs/data/eob1_*_segments.txt`, `docs/data/eob2_*_segments.txt`, `docs/data/exe_fingerprints.txt`.

## Executive summary

* Both games are **16‑bit real‑mode, large‑model Borland C programs** — EOB1 built with **Turbo C++ 1.0 (1990)**, EOB2 with
  **Borland C++ 2.0 (1991)** — using **VROOMM overlays** (`FBOV`, `INT 3Fh` stubs). **No executable packer**, no FPU use,
  essentially pure **8086** code. This is the friendliest possible starting point for a byte-exact reassembly.
* Size: EOB1 `EOB.EXE` ≈ **128 KB resident code + 50 KB overlay code (7 overlays), ~780 functions**, 64 KB DGROUP;
  EOB2 `START.EXE` ≈ **148 KB resident + 79 KB overlay (13 overlays), ~930 functions**. Plus 4 (EOB1) / 2 (EOB2) loadable
  **graphics driver** modules (`*.OVL`, 6–13 KB each) and EOB1's separate `INTRO.EXE` (59 KB + 12 KB overlay) and `START.EXE` launcher.
* The two games are one engine lineage: ~**55 %** of EOB1's code (by instruction count) has a recognisable counterpart in EOB2
  (fuzzy match ≥0.5), 32 % at ≥0.7, but only ~11 % is instruction-identical — because the compiler changed. ScummVM's
  single "EoB core" implementation for both games independently confirms the shared design (see `95-prior-art.md`).
* The engine is built on the **Westwood library** of the era (file manager with a static `FileData[]` table, LCW/"format 80"
  decompression, CPS images, Westwood fonts/shapes, page/buffer graphics through a driver pointer table, AdLib driver
  compiled into the EXE, custom INT 9 keyboard, INT 33h mouse, reprogrammed PIT timer).
* Game rules are partly **data-driven**: per-level `LEVELn.INF` files contain a bytecode "INF script" (events, doors, traps,
  teleports, messages) plus monster/decoration/wall-set definitions; `LEVELn.MAZ` is a 32×32 grid with 4 wall bytes per cell.
  An automap can be generated **natively** from MAZ + wall-type tables + the engine's "visited" flags.
* Recommended path (details in `90-roadmap.md`): (1) build an analysis database with an FBOV-aware loader; (2) produce a
  **byte-identical reassemblable source** (+ custom MZ/FBOV linker) as the "recompile" milestone; (3) readable C by
  **matching decompilation** with the original compilers (TC++ 1.00 / BC++ 2.0; proven on comparable Borland games, and an
  unlicensed EOB2 reconstruction already claims it, see `95-prior-art.md`), falling back to translation + lifting behind a
  DOS/hardware HLE layer; (4) port the dual-target C to the SDL3 platform layer with differential testing.

## 1. Program inventory

| Game | Program | Role | Toolchain / layout |
|---|---|---|---|
| EOB1 | `START.EXE` 8,652 | launcher: video mode (CGA/Tandy/EGA/VGA), sound (AdLib/SB, PC speaker, Tandy, none), mouse → runs `INTRO.EXE`, then `EOB.EXE` | Turbo C++ 1.0, small model |
| EOB1 | `INTRO.EXE` 88,032 | intro sequence (`*.CMP` full-screen LCW images, `*.COL` palettes) | TC++ 1.0, large model, 34 code segs + 1 overlay (11.7 KB) |
| EOB1 | `EOB.EXE` 264,480 | the game (incl. character generation, ending) | TC++ 1.0, large model, 58 code segs + **7 overlays** |
| EOB1 | `CGA/EGA/MCGA/TGA.OVL` | graphics drivers (MCGA = 256‑colour VGA, TGA = Tandy) | relocatable MZ modules, 47-slot pointer table |
| EOB2 | `START.EXE` 333,328 | **everything**: intro, menus, game, chargen, EOB1 party import, finale | Borland C++ 2.0, large model, 74 code segs + **13 overlays** |
| EOB2 | `SETUP.EXE` | sound/graphics configuration | BC++ 2.0, small model |
| EOB2 | `MGA.OVL`, `XGA.OVL` | graphics drivers: `MGA` = MCGA/VGA (uses DAC port 3C8h), `XGA` = 256K EGA (uses 3C4h/3CEh) — SETUP offers "256K EGA" / "MCGA/VGA" | relocatable MZ, 54-slot pointer table |
| EOB3 | `CHARGEN\CHGEN.EXE` 152,512 | EOB3 character generator, EOB2 engine lineage, uses EOB2's `MGA.OVL`/`XGA.OVL` (byte-identical) | Borland C++ 3.1 (C0 and library match, `94` §6); 50 code segs + 3 overlays |

## 2. Executable structure (verified)

| Metric | EOB1 EOB.EXE | EOB1 INTRO.EXE | EOB2 START.EXE v1.1 | EOB3 CHGEN.EXE |
|---|---|---|---|---|
| Header / load image | 10,240 / 201,552 | 3,584 / 72,160 | 12,800 / 238,800 | 4,096 / 132,848 |
| MZ relocations | 2,504 | 806 | 3,102 | 805 |
| DGROUP segment (C0 `mov dx,DGROUP`) | 0x212E (64 KB, starts with RTL copyright) | 0x0E9F | 0x2B16 (62 KB) | 0x15AA |
| FBOV segment table entries | 99 | 54 | 269 | 100 |
| Resident code bytes / prologues | 127,829 / 637 | 59,252 / 232 | 148,064 / 705 | 79,415 / 404 |
| Overlay segments / code / prologues | 7 / 50,641 / 143 | 1 / 11,741 / 22 | 13 / 78,556 / 224 | 3 / 15,001 / 54 |
| Overlay entry points (stub slots) | 125 | 22 | 191 | — |

**FBOV layout** (as implemented in `bovl_map.py`): at the end of the load image: `'FBOV'`, u32 overlay-area size,
u32 **absolute file offset** of the segment table, u32 entry count. Segment-table entries are `{u16 seg, u16 maxoff,
u16 flags (1 = code, 2 = overlay, 4 = data), u16 minoff}`. An overlaid segment's resident stub at `seg:0` is
`CD 3F, u16 memswap, u32 code offset (rel. to FBOV), u16 code size, u16 fixup bytes, u16 entry count, u16 prev, 16-byte
workarea` followed by 5‑byte entries `CD 3F <u16 target> 00` (patched into `JMP FAR` when the overlay is resident).
Overlay fixups (u16 offsets of segment words) follow each overlay's code.

**Overlay feature map** (from string cross-references inside each overlay):

| EOB1 overlay seg | Size | Feature | EOB2 overlay seg | Size | Feature |
|---|---|---|---|---|---|
| 20F6 | 10.9 KB | character generation (SELECT RACE/CLASS/ALIGNMENT) | 2AC3 | 10.3 KB | character generation |
| 2102 | 9.9 KB | spell memorisation / camp menus | 2AD2 | 9.8 KB | camp menus, options (tunes/sounds/bar graphs/mouse) |
| 2106 | 3.3 KB | item/decoration init, save-load errors, **copy-protection check** (GOG's 1-byte patch is here) | 2ADD | 3.4 KB | item init, main menu (`V 1.1`) |
| 210C | 7.0 KB | level loading (MAZ/INF/wall sets/palettes), LEVELS.TMP, save game | 2AE3 / 2AED | 6.9 / 5.1 KB | level loading (`%s.dcr`); save/load (`EOBDATA%d.SAV`, `FINAL.SAV`) |
| 211E | 8.1 KB | NPC join/resurrection, **ending (XDEATH1‑3)** | 2AF4 | 6.2 KB | NPC dialogue, portals, dream sequences, Kheldran |
| 212A | 3.3 KB | resting ("Hours rested") | 2AD7 | 5.4 KB | resting |
| 2116 | 8.3 KB | (no string refs — engine logic) | 2B03 | 4.2 KB | **import EOB1 party** ("You may only take four characters…") |
| | | | 2B09 | 7.6 KB | intro sequence (FADING.DAT, PALETTE0‑4.PAL) |
| | | | 2ABA, 2ACD, 2B00, 2B10 | 8.5/1.7/0.4/9.1 KB | (no string refs) |

Startup is standard Borland C0 (`mov dx,DGROUP; mov cs:DGROUP@,dx; mov ah,30h; int 21h …`), so the C0/RTL can be
recognised with signature matching (a FLIRT-like library for TC++ 1.0 and BC++ 2.0 large-model RTL is recommended).

## 3. Runtime services used (static counts in the image)

| Service | EOB1 EOB.EXE | EOB2 START.EXE | Port implication |
|---|---|---|---|
| DOS `INT 21h` | ~91 sites | ~90 | file I/O, memory, exec (EOB1 chains EXEs) → libc/HLE |
| Mouse `INT 33h` | 7 | 6 | input layer |
| Keyboard | no `INT 16h`; custom INT 9 handler *(inferred)* | idem | input layer (scan codes) |
| Timer | PIT ports 40h/43h written (14 / 14 `out 40h`) | idem | fixed-rate tick emulation (game & music timing) |
| AdLib | port 388h/389h written directly (11+1 sites) — **driver compiled into the EXE**; `ADLIB.DAT`/`*.ADL` are data | idem | OPL2 emulation (e.g. Nuked OPL3) or ScummVM-style driver re-implementation |
| PC speaker / Tandy | `PCSOUND.DAT`, `PCGAMESN.DAT` data (EOB1) | `*.SND` | synthesiser |
| Overlays | 133 `INT 3Fh` | 205 `INT 3Fh` | removed in any rebuild (link everything resident) |
| FPU / emulator | none (no INT 34h–3Dh) | none | — |
| CPU level | 8086 (186+ opcodes only appear when data is swept as code) | 8086; three 186 shift/rotate-by-immediate instructions in Borland's overlay manager (also in EOB3 `CHGEN.EXE`; `94` §6) | simple instruction coverage for an emulator/translator |

## 4. Graphics driver ABI (`*.OVL`)

Relocatable MZ modules loaded by the game (header 512 bytes, 40–48 relocations). Image layout: `JMP init` at offset 0,
then a table of far pointers at offset 3. `init` (far) returns **BX = paragraphs required** and **AX = offset of a
"link" routine**. The link routine walks a caller-supplied far-pointer table and, slot by slot, either **imports** a game
callback (non-null caller slot) or **exports** its own entry (null caller slot). EOB1 drivers have **47 slots, 40 exported**;
EOB2 drivers **54 slots, 47 exported** (slot count is stored in the driver's CS). The drivers contain the low-level
blitters (page copy, shape/sprite draw, fills, palette, EGA latch tricks — `OUT 3CEh` in EGA.OVL). For a port, the VGA
driver (`MCGA.OVL` for EOB1, `MGA.OVL` for EOB2) defines the reference
semantics; CGA/EGA/Tandy paths become optional "authentic palette" render modes. Port usage confirms the mapping:
EGA.OVL and EOB2 XGA.OVL program the EGA sequencer/graphics controller (3C4h/3CEh/3CFh); MCGA.OVL / MGA.OVL work on the
linear A000h frame buffer (MGA also touches the DAC at 3C8h); CGA.OVL / TGA.OVL write B800h.

## 5. File system & data formats

The Westwood file manager uses a **compiled-in table of every data file** (`FileData[]`, error strings: *"File name not
listed in FileData[]"*, *"File length does not match size listed in FileData[]"*, functions `Seek_File`, `File_Exists`,
`Get_Resident_Index`). EOB1 looks files up inside `EOBDATA1‑6.PAK`; EOB2 uses loose files. Formats (headers verified):

| Ext | Format (verified bytes) | Used for |
|---|---|---|
| `.PAK` (EOB1) | `[u32 offset][name\0]…[u32 archive size]`, then data | containers (184 files over 6 PAKs) |
| `.CPS`, `.CMP`, `.VCN`, `.INF` | Westwood CPS header `u16 size‑2, u16 method (4 = LCW/format80, 0 = raw), u32 unpacked size, u16 palette size` | screens (320×200 = 0xFA00 bytes), intro pictures, wall-block tiles, level files |
| `.MAZ` | `u16 w=32, u16 h=32, u16 bytes/cell=4`, then 32×32×4 wall-type bytes (N/E/S/W) — identical in EOB1/EOB2 | maze geometry (→ automap) |
| `.INF` (unpacked) | level definition: maze name, wall-set (`BRICK`, `BLUE`, `GREEN`, `XANATHA`, `DROW` in EOB1; `AZURE`, `CRIMSON`, `SILVER`, `MEZZ`, `FOREST`, `DUNG` in EOB2), monsters, decorations, item drops, **INF script bytecode** | per-level logic |
| `.VMP` / `.EMP` | `u16 count` + count×u16 block indices | wall-set block maps (VGA / EGA) |
| `.VCN` / `.ECN` | CPS-compressed 8×8 tile blocks (+ palette data) | wall-set graphics |
| `.DAT` (wall set), `.DEC`, `.DCR` | decoration/wall overlay tables; monster decoration rectangles (EOB2) | rendering |
| `.PAL` / `.COL` | 768-byte 6-bit VGA palettes (EOB2 also `*.EGA` 16-colour remaps) | palettes |
| `TEXT.DAT` | u16 offset table + strings | UI text |
| `ITEM.DAT` / `ITEMTYPE.DAT` | u16 count + item records / item-type records | items |
| `.FNT` | Westwood font (offset table + glyphs) | fonts |
| `.ADL` / `.SND` (EOB2), `ADLIB.DAT`/`SOUND.DAT`/`PC*.DAT` (EOB1) | AdLib / PC-speaker music & SFX data for the in-EXE driver | audio |
| `EOBDATA*.SAV`, `LEVELS.TMP` | save games / per-level state (EOB2 `EOBDATA%d.SAV`, `FINAL.SAV`, `EOSPREFS.DAT`) | saves (EOB2 imports EOB1 saves; EOB3 `CHARCOPY` imports EOB2) |

Copy protection (both games): manual lookup ("On the page with this symbol… Find line %d"). EOB1 GOG = original + 1 byte.

## 6. What makes these binaries easy / hard to rebuild

Easy: unpacked; standard Borland C0/RTL; 8086 only; MZ relocation table marks every segment reference in resident code;
overlay fixup lists mark every segment reference in overlay code; per-module code segments (large model) give natural
"source file" boundaries; strings and tables in a single DGROUP.

Hard / needs care:
1. **Offsets are not relocated** — only segment words are. Distinguishing `mov ax, 1234h` (constant) from
   `mov ax, offset label` needs data-flow heuristics, DGROUP-range checks and manual review (classic reassembly problem).
   Any byte-exact rebuild must keep layout identical, or every offset reference must be symbolic before code can move.
2. **Code/data mixing**: Borland switch jump tables in code segments; driver/callback far-pointer tables; tables of near
   function pointers in DGROUP — must be recovered to get complete control flow.
3. **VROOMM overlay manager** (resident RTL module + `INT 3Fh` stubs that are patched at runtime, return-address trapping):
   reproduce for a byte-exact build; drop entirely (all segments resident) for any functional rebuild/port.
4. **Runtime-loaded code**: graphics drivers (`*.OVL`) and EOB1's chained executables (START → INTRO → EOB).
5. **Hardware coupling**: INT 9 / INT 8 handlers, PIT reprogramming, direct VGA/EGA/AdLib port I/O, vertical-retrace waits.
6. **Determinism**: Borland `rand()` LCG and timer-tick dependent logic must be reproduced exactly for save/replay parity.
7. **Compiler change between games**: EOB1 (TC++ 1.0) and EOB2 (BC++ 2.0) produce different code from similar source, so
   matching/lifting work is per game, while *naming* (symbols, structures) can be transferred via fuzzy matching (§7).
8. **Save-game compatibility**: save files are raw dumps of in-memory structures (party, items, level state) *(inferred)*;
   a C port must keep the exact binary layout when (de)serialising, including EOB1→EOB2 and EOB2→EOB3 party import.

### Control-flow statistics (linear sweep inside detected functions, resident + overlay code)

| Kind | EOB1 EOB.EXE | EOB2 START.EXE | Resolution strategy |
|---|---|---|---|
| direct far calls (`9A`) | 2,196 | 2,971 | segment via MZ/overlay fixup → exact target |
| direct near calls | 960 | 1,507 | exact |
| **indirect far calls** (`call dword ptr`) | 253 | 346 | mostly graphics-driver/callback pointer table slots → map slot → function; remaining function pointers via data-flow + runtime tracing |
| indirect near calls | 7 | 8 | manual |
| switch jump tables (`jmp cs:[bx+tbl]`) | 38 | 34 | standard Borland pattern (bounds check + table in CS) → automatic |
| other indirect jumps (near/far) | 7 | 5 | overlay manager / RTL (`longjmp`, exec) → manual |

The amount of genuinely unknown control flow is small (tens of sites), so a **complete** static control-flow graph — the
prerequisite for both byte-exact reassembly and static translation to C — is realistic.

## 7. Code sharing between the Westwood programs (`funcmatch.py`)

| Pair | Instruction-identical functions | Fuzzy (4‑gram Jaccard) ≥0.5 | ≥0.7 | ≥0.9 |
|---|---|---|---|---|
| EOB1 EOB.EXE → EOB2 START.EXE | 176 functions (11 % of EOB1 insns) | 427/717 fn (**55 %** of insns) | 32 % | 16 % |
| EOB2 START.EXE → EOB3 CHGEN.EXE | 158 functions (25 % of CHGEN insns) | 267/859 fn (22 % of START insns) | 16 % | 12 % |
| EOB1 EOB.EXE ↔ EOB1 INTRO.EXE | 190 functions (40 % of INTRO insns) | — | — | — |

Interpretation: EOB2 is a re-compiled evolution of the EOB1 code base; EOB3's chargen is a cut-down EOB2 program.
A symbol/structure database built for one binary can be propagated to the others semi-automatically.

## 8. Effort drivers (for planning)

| Item | EOB1 | EOB2 |
|---|---|---|
| Functions to name/understand (game + Westwood lib, excl. RTL) | ~650 *(inferred: ~780 minus RTL)* | ~800 *(inferred)* |
| Data structures to recover (party/char, item, monster, level, wall sets, script VM state, UI) | shared, ~40 | shared + EOB2 extras |
| INF script opcodes (interpreter) | ~25–30 *(inferred, see ScummVM `script_eob.cpp`)* | same + extensions |
| Driver modules | 4 (CGA/EGA/MCGA/Tandy) | 2 |
| Separate programs | START, INTRO, EOB | START, SETUP |

## 9. HLE surface (Phase 0 API scan)

`tools/re/dosapi_scan.py` sweeps each program and driver linearly and records every `INT n` with the AH/AX loaded
before it, every `IN`/`OUT` port constant, the time sources and the memory-manager probes. Output:
`data/dosapi_<game>_<program>.tsv` (kind, key, value, count, sites). A linear sweep also decodes some data as code,
so single odd entries (`INT 1Dh`, ports 00h, 14h, F6h) are artefacts; the dynamic counts in
[`93-hle.md`](93-hle.md) §6 are what the replays actually call.

| Program | DOS (INT 21h) | Other services | Time sources | Memory managers |
|---|---|---|---|---|
| EOB1 `START.EXE` | 06, 0E, 19, 1A, 25, 29, 2F, 30, 35, 3B, 3D–3F, 40, 42, 44, 47, 48–4C, 4E, 4F | 10h 0F/12/1A, 16h 00, 33h 00 | INT 1Ah | none |
| EOB1 `INTRO.EXE`, `EOB.EXE` | 06, 0E, 19, (1A, 29, 2F, 4E, 4F intro), 25, 2A–2D, 30, 35, 3B–44, 47–4C | 33h 00/03/04/0C | INT 1Ah, INT 21h date/time, PIT counter read | none |
| EOB2 `START.EXE` | 06, 0E, 19, 25, 2A–2D, 30, 35, 3B–44, 47, 4A–4C | 15h 87/88, 33h 00/03/04/0C | BIOS tick 0040:006C, INT 1Ah, INT 21h date/time, PIT counter read | EMS (INT 67h 40–48h, vector check via 21h/35h), XMS (2Fh 43xxh) |
| EOB2 `SETUP.EXE` | 07, 0B, 25, 30, 35, 3C–3E, 40, 42–44, 4A, 4C | 10h text-mode functions, 11h, 12h, 16h 00, 33h 00 | BIOS tick, INT 1Ah, PIT | none |
| Drivers (`*.OVL`) | none | 10h 10 (CGA/MCGA palette), 10h 05 (EGA) | — | — |
| EOB3 `CHGEN.EXE` | as EOB2 plus 58h, 67h | 10h 00/02/0F, 15h, 33h | INT 1Ah, INT 21h date/time | EMS, XMS |

Ports, games and drivers together: PIT 40h/42h/43h, PIC 20h/21h, keyboard 60h/61h, VGA 3C5h/3CEh/3CFh/3C8h/3DAh (and
`dx`-relative DAC access), OPL 388h/389h. No CMOS, no joystick. The harness answers all of them (`93` §3) and reports
EMS/XMS as absent, which both games accept: EOB2's overlay manager falls back to conventional memory.

Consequences for the replay header (`92` §2): the date and time (`clock`), the PIT state at power-on (`pit0`) and
virtual time (`cpu ips`) are the whole input besides the keys and the mouse; there is no other source of
randomness.

## Open questions

1. Exact semantics of each driver slot (needs runtime tracing in DOSBox‑X with breakpoints on the link routine).
2. Whether GOG's EOB2 v1.1 copy-protection check is neutralised (requires runtime test or an original v1.1 binary). *Answered 2026-11-28:* yes, one byte (`74`→`EB` at file offset 0x4742F), against the compilation CD's pristine v1.1 (`01` §7).
3. Whether the engine keeps any per-level "visited" bits at all. Probably not: ASE and CFou!'s Amiga AGA ports both track
   exploration themselves (`40-ase.md`, `70-amiga.md`). Confirm in the code; the native automap stores its own exploration data.
4. Which Borland overlay-manager version/options were used (affects a byte-exact relink); `TLINK /o` configuration.
5. EOB2 de-DE "V 1.6" and es-ES "V 1.0" code differences vs en-US v1.1 (language-only or logic fixes?).
