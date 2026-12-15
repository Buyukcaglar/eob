# Eye of the Beholder I–III: recompilation, decompilation and unified engine — survey

Survey of 2026-11-03 for rebuilding the DOS engines of *Eye of the Beholder* I, II and III, then decompiling them to
human-readable portable C, integrating the All-Seeing Eye automaps natively and merging everything into one engine.
Nothing here was executed from the game or tool packages; all findings come from static analysis, emulation of
small unpacker stubs, and the scripts in `tools/survey/`. Statements marked *(inferred)* are not proven.

## Key findings

1. **EOB1 (GOG)** is the final DOS release v1.7 with a one-byte copy-protection crack. The pristine EXE was recovered
   from GOG's `EYE.PAK`. → `01`
2. **EOB2 (GOG)** contains English v1.1, German V1.6 and Spanish v1.0. The "EOB3 disk images" are really **EOB2 v1.0
   floppies**, so there is no second EOB3 build to compare. → `01`
3. **EOB3 (GOG) is newer than retail and runs a different engine.** Retail EOB3 ran on AESOP/16. GOG ships John Miles'
   32-bit **AESOP/32** runtime from late 1993, which SSI apparently never released and the VOGONS community revived in
   2009. It runs on the retail 1993 `EYE.RES` converted by **DAESOP 0.85**. The binaries are byte-identical to
   `runtime.zip`, whose **source we have**. The superseded retail resources are still inside `EYE.RES`, and the
   retail file was rebuilt from them (structurally verified). As with EOB1, GOG cracked the copy protection with one
   changed byte. → `01`, `10`, `11`, `50`
4. **EOB1/EOB2** are unpacked Borland real-mode large-model programs (TC++ 1.0 / BC++ 2.0) with VROOMM overlays:
   about 780 / 930 functions, plain 8086 code, and only tens of unresolved indirect jumps. They are ideal for a
   **byte-identical reassembly**, followed by a **matching decompilation** with the original compilers. → `20`
5. **EOB3** game logic is 376 AESOP classes of bytecode on 133 C natives (an 88-opcode VM). The plan is to **port the
   runtime and keep the bytecode as data**. Binary-only helpers: `CINE.EXE` (cut-scenes), `CHGEN.EXE` (EOB2-lineage
   chargen), the LZEXE-packed `CHARCOPY.EXE`/`SOUND.EXE`, and the `XFER` party-import object. → `10`, `50`
6. **ASE / ASE3** are Delphi tools that scan DOSBox's memory for known patterns. Everything they read is plain engine
   state, and for EOB3 even has names in `EYE.RES` (`dungeon.lvlmap`, `kernel.party_x` …). They track exploration
   themselves. The plan is to **re-implement them natively** without their code or data (no licence; their hint texts
   come from SSI's clue book). → `40`, `60`
7. **Unified engine**: a shared SDL3 platform/audio/video layer, an inspector API, the automap and the front-end, on
   top of a **Westwood core** (EOB1 + EOB2 + EOB3 chargen) and an **AESOP core** (EOB3). → `80`
8. **Prior art**: ScummVM (GPLv3) plays EOB1/EOB2 and has an automap. `nixheb/eob2-sources` (no licence) claims a
   byte-exact EOB2 reconstruction. Thirdeye (GPLv3) reimplements AESOP. No EOB1 decompilation exists, and Ghidra
   lacks an FBOV loader. → `95`
9. **Amiga**: CFou!'s AGA versions are patched, reassembled Amiga executables that load PC VGA graphics. They are a
   design reference for the automap and localisation. The two source archives are AES-encrypted (password needed). The Amiga phase (9) was dropped by the owner
   on 2026-11-19; this stays as research. → `70`
10. **Roadmap**: about **21–38 person-months** for one person to the unified engine. The critical path runs through the
    EOB1/EOB2 reassembly and decompilation, with EOB3 and the automap in parallel. The licence is decided: **GPLv3**
    (2026-11-03), which allows reusing ScummVM and Thirdeye code. Still open: the original compilers, author contacts,
    and when to publish the decompilation-derived code. → `90`

## Documents

| File | Content |
|---|---|
| `00-README.md` | this index |
| `01-sources-and-versions.md` | reference inventory, extraction method, version identification of all games |
| `10-aesop.md` | AESOP engine: archives, provenance/licence, RES format, VM, natives, saves, EOB3 `EYE.RES` analysis, port plan |
| `11-aesop-vogons-thread.md` | digest of the VOGONS AESOP thread (t=20601) and what it changes |
| `20-eob1-eob2-westwood-engine.md` | EOB1/EOB2 binaries: structure, overlays, driver ABI, formats, control flow, code sharing |
| `40-ase.md` | All-Seeing Eye (EOB1/EOB2): features, memory reading, data, integration plan, permissions |
| `50-eob3.md` | EOB3 program set, process chain, helpers, copy protection, rebuild assessment |
| `60-ase3.md` | All-Seeing Eye 3: features, memory reading, EOB3 save format, native automap plan |
| `70-amiga.md` | Amiga AGA conversions, encrypted sources (listing), Westwood tool kit |
| `80-unified-engine.md` | what the games share, target architecture, inspector API, convergence plan |
| `90-roadmap.md` | phases, milestones, effort, tests, decisions, risks |
| `91-phase0.md` | Phase 0 in detail: exit criteria and their status, work packages, harness design, schedule |
| `92-replay-format.md` | replay files (EOBREPLAY 1) and hash sidecars (EOBHASHES 1): time, events, hashes |
| `93-hle.md` | the machine the oracle harness provides: memory, time, hardware, BIOS, mouse, DOS; observed surface |
| `94-phase1.md` | Phase 1 in detail: analysis database, exit criteria, work packages, status and baseline |
| `95-prior-art.md` | public projects, tools, specifications and licences |
| `96-phase2.md` | Phase 2 in detail: byte-identical and shiftable rebuild, exit criteria, design, work packages, owner decisions, status (exit criteria met 2026-11-06) |
| `97-phase3.md` | Phase 3 in detail: matching decompilation to readable dual-target C, exit criteria Z1–Z7, design, work packages, the gate's owner decisions G1–G6 (planned and started 2026-11-07; **exit criteria met 2026-11-09**: every game module C, assembler by origin or listed residue, all programs identical and shiftable; Phase 4's input in `data/phase4_handoff.tsv`) |
| `98-phase4.md` | Phase 4 in detail: the portable native build of EOB1 and EOB2, exit criteria N1–N8, design (lowering pass, platform layer, sync events and the check against the oracle), work packages, status (**exit criteria met 2026-11-13**: 13 replays equal to the oracle's state digests on Windows and Linux; both games played by the owner) |
| `99-phase5.md` | Phase 5 in detail: EOB3 native (the AESOP VM run on the user's `EYE.RES`, the cut-scene player, CHGEN and the EOB2 import in one process), exit criteria Q1–Q9, the 32-bit oracle for `INTERP.EXE`, the check by the VM's inputs, work packages, status (planned and started 2026-11-13; Q1–Q7 met on Windows, Linux and macOS moved to Phase 10, the owner's manual test Q9 left for later) |
| `9a-phase6.md` | Phase 6 in detail: the inspector (a read-only view of each game's state) and the native automap for all three games (its textured style withdrawn 2026-11-14); exit criteria A1–A8, design, work packages, owner decisions D1–D8, status (planned and started 2026-11-13; A1–A7 met 2026-11-14 in M8a–M8c, the owner's manual test A8 open) |
| `9b-phase7.md` | Phase 7 in detail: one executable `eob` for the three games, the launcher, detection by hashes, `eob.ini`, the save manager, the party-transfer wizard, the shared Westwood core (`derived/*/ww/`); exit criteria U1–U8, status (planned and started 2026-11-19; U1–U7 met 2026-11-19, the owner's manual test U8 open) |
| `9c-phase8.md` | Phase 8 in detail: game rules from the EOB1 Unofficial Patch, the original EGA/CGA/Tandy graphics drivers in C (a restart-time option), scale modes and filters, key remapping, quick-save, EOB3's MIDI music, accessibility; exit criteria E1–E9, status (planned and started 2026-11-19; E1–E8 met 2026-11-19, the owner's test E9 open) |
| `9d-phase10.md` | Phase 10 in detail: the Linux and macOS ports (one POSIX path through SDL3, the checks on a machine without the oracle's tool chain, ARM64, the constant data the games write, packages), exit criteria X1–X9, status |
| `9e-automap-perspective-study.md` | Rotatable oblique automap implementation, controls, original-game materials, validation and the preceding visual study; plain map retained |

Data (`docs/data/`): `file_hashes.tsv` (size/MD5/SHA-1 of every game file per variant), `exe_fingerprints.txt`,
`*_segments.txt` (FBOV/segment maps), `ww_functions.tsv` (EOB1's and EOB2's functions by name and text, `tools/dec/wwmap.py`), `eob1_EOB.EXE_diffs.txt`, `eob3_eye_res_index.tsv` / `eob3_eye_res_orphans.tsv` /
`eob3_crfd_native_functions.tsv` / `eob3_aesop_opcodes.tsv` (AESOP), `eob3_res_parse.py` (RES parser), `aesop_doc_*.txt`
(text of the AESOP manuals), `ase_tables.txt`, `ase3_pc_record.csv`, `ase3_exe_map.txt`, `amiga_*.csv`.

## Tools (`tools/survey/`, Python 3, stdlib + capstone/unicorn; run with `python -I`)

| Script | Purpose |
|---|---|
| `inno_extract.py` | GOG Inno Setup 5.6.2 extractor (LZMA1/2, zlib-wrapped files, MD5/SHA-1 verification, language trees) |
| `blast.py` | PKWARE DCL "explode" + EOB1 `EYE.PAK` member extractor |
| `pak.py` | Westwood PAK list/extract/diff |
| `exeinfo.py` | MZ/LE fingerprinting (compiler, packer, overlays) |
| `bovl_map.py` | Borland FBOV/VROOMM segment and overlay map |
| `funcmatch.py` | function-level similarity between Borland EXEs |
| `bindiff16.py` | byte diff with seg:off mapping and 16-bit disassembly |
| `cmpdirs.py` | directory comparison |
| `unlzexe_emu.py` | unpack LZEXE executables by emulating their own stub (memory image for inspection) |
| `inno_probe.py`, `inno_dataentries.py`, `inno_files.py` | early Inno format probes (superseded by `inno_extract.py`) |

## Extracted trees (`_extracted/`, generated)

Since 2026-11-28 the private development repository (`eob-dev`) carries `_references/eob1-3` and `_extracted/eob1-3`
(without the installers' `_tmp_` folders), by the owner's decision, so that another machine can pull and work; the
other folders stay local, and nothing of either tree goes to the public repository (`eob`).

`eob1/{gog/<lang>, cd_eye_pak (pristine v1.7), pak/EOBDATA1-6, unofficial_patch_1.9.2, amiga_map_1.09}`,
`eob2/{gog/<lang>, floppy_1.0, amiga_map_1.05}`, `eob3/{gog, floppy_d1-d3}` (the floppies are **EOB2 v1.0** disks),
`aesop/{aesop32, runtime, sound, AESOP_INTERPRETER_BUILD_2a, DAESOP_0_85, ADDITIONAL_DH_RUNTIME_FUNCTIONS5}`,
`ase/{ase, ase3}`, `amiga/{Westwood_PC_tools, nested}`.

## Conventions

Record times are UTC (forum dates as displayed). DOS file times have no zone. Offsets are hexadecimal when written
`0x…`. Game data and binaries are the owners' property and are referenced by hash only.
