# 95 — Prior art and tooling (web survey)

Survey date: 2026-11-03. Scope: public projects, tools, specifications and licences relevant to rebuilding EOB1 (`EOB.EXE`,
Turbo C++ 1.0, VROOMM), EOB2 (`START.EXE`, Borland C++ 2.0, VROOMM) and EOB3 (AESOP: `INTERP.EXE` Watcom/DOS4GW plus 16-bit
helpers). Facts about the local files are in `01`, `10`, `20`, `50`; this file adds only what public sources say.
Conventions: **(unverified)** = seen only in secondary or forum sources, or not checked against code; **(self-reported)** = a
project's own claim; dates are as published (UTC where a time is given). Sites that refused automated access (VOGONS,
ScummVM wiki/forums, tt-forums, DoomWiki, web.archive.org) were read through mirrors where possible, otherwise marked.

## Executive summary

* ScummVM (GPLv3+) already plays all major EOB1/EOB2 builds (DOS EN/DE/ES/IT-fan + EOB2 zh-TW, Amiga, PC-98, FM-Towns, Sega CD), imports/exports original saves, and since **2026.4.0 (Oct 2026)** has an optional EOB automap. It is the best behavioural oracle, but it is a reimplementation, not a decompilation.
* **`nixheb/eob2-sources`** (pushed 2026-10-11, **no licence**) claims a byte-exact hand reconstruction of EOB2 `START.EXE` with Borland C++ 2.0. It is the most relevant lead found. No public EOB1 decompilation exists.
* EOB3: John Miles' AESOP/32 sources are public (permission given in forum posts, no licence text). **Thirdeye** (GPLv3, C++20, 0.89.0 of 2026-07-13) reimplements the VM; by its own account EOB3 is playable but chargen (`CHGEN.EXE`) and cut-scenes are unfinished.
* Byte-identical rebuilds with the original Borland tools are proven elsewhere: Keen 1–3 (Turbo C++ **1.00**, not 1.01), Betrayal at Krondor (BC++ 2.0/3.x under QEMU), ReC98 (TC++ 4.0J). The known traps are the exact point release, BSS order by symbol hash, the TLINK overlay timestamp, and DOSBox failing on protected-mode compilers.
* Tool gap: Ghidra cannot load Borland FBOV/VROOMM overlays (issue #5543, open, "Future"). IDA's DOS loader can, and that loader's source is MIT (`HexRaysSA/ida-sdk`, `src/ldr/dos/dos_ovr.cpp`). Hex-Rays has no 16-bit decompiler.
* Hybrid emulate-and-replace methods (OpenDUNE 2009–11, Spice86/Cryogenic, OpenCiv1) work in real mode. Their address-keyed overrides clash with VROOMM's moving overlays, and Spice86 cannot run EOB3's 32-bit `INTERP.EXE`.
* The licence decision decides what can be reused. Under GPLv3, ScummVM and Thirdeye code can be reused. Under any other licence they are references only, and the work builds on permissive or LGPL parts (Nuked-OPL3, Munt, ymfm/Opal, AIL2, the AESOP sources).
* Recommendation: for EOB1/EOB2, use Ghidra with our own FBOV loader and the original Borland tools in scripted DOSBox/QEMU builds, reach a matching decompilation, then port to SDL. For EOB3, port the AESOP runtime C/ASM to portable C (byte-matching only as a sanity check) and reverse-engineer `CHGEN`/`CINE`.

## 1. Existing reimplementations, ports and decompilations

### 1.1 ScummVM, Kyra engine (EOB1 and EOB2)

| Item | Finding | Source |
|---|---|---|
| Code | `engines/kyra` in https://github.com/scummvm/scummvm | repo |
| Licence | GPLv3+ in master since Dec 2021; first release under it is 2.6.0; 2.5.1 was the last GPLv2+ release. `sound/drivers/adlib.cpp` also carries an LGPL-2.1+ notice (probably from the 2006 AdPlug dual-licensing request). | https://lists.scummvm.org/pipermail/scummvm-devel/2021-December/012707.html |
| People | Kyra team: athrxx (Florian Kagerer; the active EOB maintainer, e.g. the 2026 automap rework and bug triage), vinterstum, eriktorbjorn; LordHoto and cyx retired | `engines/kyra/credits.pl`, git logs, tracker |
| Status | Active. Latest release 2026.4.0 "Never-slop" (NEWS 2026-10-10, announced 2026-10-11). Compatibility rating for both games: "Excellent", no known issues | https://www.scummvm.org/compatibility/DEV/kyra:eob/ , `…/kyra:eob2/`, https://www.scummvm.org/news/ |

**Supported variants** (`engines/kyra/detection_tables.h`, master, Nov 2026):

| Game | DOS | Amiga | PC-98 | FM-Towns | Sega CD |
|---|---|---|---|---|---|
| EOB1 | EN, DE, ES, IT (fan translation) | EN, DE | JA | — | EN, JA |
| EOB2 | EN, DE, ES, ZH-TW | EN, DE | JA | JA | — |

The EOB2 Autodesk/FLIC demo is detected but flagged unsupported. There are no French entries. Whether the GOG EOB1 v1.7 and
EOB2 v1.1 / DE "V 1.6" / ES v1.0 builds (see `01`) hash-match ScummVM's entries was not checked here **(unverified)**.

**History** (`NEWS.md`): 1.6.0 (2013-05-31) first EOB1+EOB2 DOS support · 1.9.0 (2016-10-17) Italian EOB1 update ·
2.1.0 (2019-10-11) Amiga EOB1/2, FM-Towns EOB2 · 2.1.1 (2020-01-31) fixes · 2.2.0 (2020-09-27) Sega CD EOB1, PC-98 EOB1,
Spanish EOB1/2 · 2.5.0 (2021-10-09) Japanese Sega CD · 2.8.0 (2023-12-30) Chinese EOB2, PC-98 EOB2 · 2.9.0 (2024-12-22)
opt-in "Faithful AD&D rules" plus rule and bug fixes · 2026.1.0 (2026-01-31) lower CPU use, opt-in thrown-weapon behaviour,
an EOB1 NPC data fix moved behind a flag · 2026.4.0 (2026-10-10) optional automap overlay.

**What is implemented** (file names from the GitHub API, Nov 2026):

| Area | Files | Notes |
|---|---|---|
| Core | `engine/eobcommon.cpp/.h` (96 KB + 43 KB), `eob.cpp`, `darkmoon.cpp`, `kyra_rpg.cpp` | One "EoB core" with a subclass per game (also shared with Lands of Lore in `kyra_rpg`) |
| INF script interpreter | `script/script_eob.cpp` (42 KB) | Class `EoBInfProcessor`: 30 opcode handlers (EOB1 commands −27…−1, EOB2 −31…−1; v1/v2 variants of `printMessage`, `eval`, `createItem`). `eval` is a postfix mini-language on a 30-entry stack. Flag table of 18×32-bit words (level, global and monster flags), a 10-deep subroutine stack, and state save/load (12 flags for original EOB1 saves). |
| Character generation and transfer | `engine/chargen.cpp` (92 KB) | Includes EOB1→EOB2 party transfer (ScummVM `.fin` file plus `kEoB2Transfer*` tables) |
| Rules and world | `magic_eob.cpp`, `items_eob.cpp`, `sprites_eob.cpp` (monsters), `timer_eob.cpp`, `scene_eob.cpp` | — |
| Sequences | `sequence/sequences_eob.cpp` (92 KB), `sequences_darkmoon.cpp` (57 KB), `seqplayer_eob_segacd.cpp` | Intros, finales, Sega CD player |
| GUI | `gui/gui_eob.cpp` (165 KB), `gui_eob_segacd.cpp` | Menus, camp, spellbook, Sega CD UI |
| Saves | `gui/saveload_eob.cpp` (47 KB) | ScummVM format. **Imports** original `EOBDATA.SAV` (EOB1) and `EOBDATA0–5.SAV` (EOB2), including Amiga big-endian and FM-Towns layouts (PC-98 uses the DOS layout). **Exports** back to the original format (not Sega CD). EOB1 spell-effect flags are dropped on import/export. |
| Automap (new) | `gui/automap_eob.cpp` (55 KB) | Commits of 2026-08-25 (Alex Djioev, athrxx). Launcher option `automap`, on by default. Tab opens/Esc closes a full-screen north-up map with explored and glimpsed cells, doors, levers, niches, floor items, the party arrow, a legend and per-cell **notes** (N key, per the initial commit). Map data is stored in savegame version 25. Level names are hard-coded (EN/DE) because the games have none. |
| Sound | `sound/drivers/adlib.cpp` (Westwood ADL driver, with EOB-specific workarounds), `pcspeaker_v1/v2.cpp`, `segacd.cpp`, `mlalf98.cpp`/`capcom98.cpp` (PC-98) | The mapping of drivers to platforms was not checked line by line **(unverified)** |

**kyra.dat / create_kyradat.** `devtools/create_kyradat` (GPLv3+) builds `kyra.dat` from data compiled in from
`devtools/create_kyradat/resources/*.h`. There are 25 EOB files, one per game × platform × language; for example
`eob1_dos.h` holds ≈160 tables: chargen min/max stats, saving-throw tables, intro file lists, monster/item/spell
properties, CGA mappings, NPC presets, and so on. `kKyraDatVersion` = 123. The headers carry **no EXE offsets or comments**.
The tables were historically extracted from the original executables (2009 mailing-list discussion; the exact history is
**unverified**). For us they are a ready-made **cross-check for tables located in `EOB.EXE`/`START.EXE`**. The arrays are
the rights holders' game data inside GPL code, so they must not be shipped by a non-GPL project.

**Known bugs and gaps.**
* Ticket #16701 (EOB1 DOS: thrown items freeze in mid-air until save/load) was still "new" on 2026-05-03:
  https://lists.scummvm.org/pipermail/scummvm-tracker/2026-May/056480.html
* #16590 (EOB1 compass) was fixed on 2026-03-15.
* Optional deviations ("Faithful AD&D rules", thrown-weapon replacement, NPC data fix) are opt-in, so the defaults follow
  the original. ScummVM is still a C++ reimplementation, presumably written from disassembly **(unverified)**. It is not a
  binary-level oracle: timing, RNG call order and memory layout will differ **(unverified)**.
* There is no EOB3/AESOP support. A ScummVM AESOP engine was announced in Dec 2012 (James Lacey); no surviving public code
  was found **(unverified)**: https://lists.scummvm.org/pipermail/scummvm-devel/2012-December/010792.html

### 1.2 Other EOB1/EOB2 remakes, ports and fan tools

| Name | URL | What it offers | Licence | Status (Nov 2026) |
|---|---|---|---|---|
| DeepCrawlerForge | https://github.com/Archawk/DeepCrawlerForge | Single-file browser engine for EOB1 that runs on the user's DOS files; a seeded RNG and a 250 ms clock make games replay exactly; automap, turn-based mode, rewind; "certified" against DOS | GPL-3.0+ | v0.205.0 preview (released 04 Oct, year 2026 inferred); levels 1–3 (self-reported) |
| eob-go | https://github.com/retro-ware/eob-go | Go + Ebiten EOB1 reimplementation. Done: PAK, LCW/CPS/CMP, VCN/VMP, MAZ, 3D view, OPL2 + PC speaker. To do: INF scripts, monsters, GUI. README notes `EOB.EXE` = Turbo C++ 1990 + FBOV with DGROUP at file offset 0x23AE0 | none stated | 45 commits, early |
| OndrejKozacik/EOB1 | https://github.com/OndrejKozacik/EOB1 | Godot 4.7 remake. Reads rules, tables and text from `EOB.EXE`, runs the INF bytecode, uses pre-rendered OPL2 audio and two automap styles (Amiga parchment taken from CFou!'s AGA build) | none stated | playable (self-reported); written with Claude Code by its own statement |
| Spectalum | https://sourceforge.net/projects/spectalum/ | C++ EOB2 engine remake that runs on the original data | GPLv2 | alpha; last update 2018-01-22 |
| Dungeon Eye | https://opengameart.org/content/dungeon-eye | C#/OpenTK EOB-style engine (ArcEngine) | ? | 2010, stale **(unverified)** |
| eob1-waterdeep | https://github.com/grimrock/eob1-waterdeep | EOB1 rebuilt as a Legend of Grimrock mod | ? | hobby project |
| C64/C128 port | https://timeextension.com/news/2022/11/new-eye-of-the-beholder-c64-port-lets-you-play-the-game-with-dual-monitors ; interview https://www.indieretronews.com/2018/07/eye-of-beholder-dungeon-crawling.html | Full EOB1 port by Andreas "JackAsser" Larsson and demoscene friends. Lineage: his ~2007 disassembly of the DOS EXE (~250 k lines) → Java → Obj-C (iOS prototype) → 6502. Dual-screen map on C128. RE notes were on eob.wikispaces.org | free download (CSDb); source not public **(unverified)** | released Nov 2022 |
| CFou! AGA versions | https://www.indieretronews.com/2013/03/eye-of-beholder-1-2-aga-versions-now.html | Amiga AGA EOB1/EOB2 rebuilds (2006 onward) with full automap (Tab) and more colours; local copies `EOB1-AGA-MAP-1.09`, `EOB2-AGA-MAP-V1.05` (see `70`) | closed | done |
| Sega CD EOB1 (official) | — | Has a built-in automap (ScummVM comment); ScummVM supports it | commercial | — |
| All-Seeing Eye (ASE) | https://ase.zorbus.net/ | Windows companion automapper for EOB1 "v1.7 or 1.9" (1.9 is probably the fan patch, **unverified**) and EOB2 v1.1, English only; reads DOSBox memory; monsters, items, clue-book solutions on the map, editors, teleport, save backup | closed freeware (Joonas, zorbus.net) | v1.10 of 2020-05-12. A cut-down version (no teleport/editors) is bundled with Steam's "Forgotten Realms: The Archives" (SNEG, 2022): https://steamcommunity.com/app/1882240/discussions/0/3462723449750522625 |
| ASE3 | https://ase3.zorbus.net/ | EOB3 (GOG) automapper; walls and floors only | closed freeware | v0.12, 2019 (local copy) |
| Hack the Beholder | https://github.com/mcarosio80/hack-the-beholder | C++ library and CLI save editor for EOB1/EOB2 | MIT | 11 commits |
| Unofficial EOB Patch 1.9.2 | https://www.gamepressure.com/download/eye-of-the-beholder-unofficial-eye-of-the-beholder-patch-v19-mod/z511f9d | Fan-patched EOB1 EXE and data; local copy dated 2025-06-15; the bug catalogue can feed "fix" switches (see `01` §6) | ? | author attribution conflicts between sources |

### 1.3 Public disassemblies and decompilations

| Name | URL | What it offers | Licence | Status |
|---|---|---|---|---|
| **nixheb/eob2-sources** | https://github.com/nixheb/eob2-sources | Hand reconstruction of **EOB2 `START.EXE`**: 99 files in `src/` (77 `.c`, 20 `.asm`, 2 `.inc`). Game modules include `script.c`, `spells.c`, `camp.c`, `chargen.c`, `transfer.c`, `finale.c`; Westwood library parts include `lcwpack.asm`, `adlib.asm`, `keyboard.asm`, `ovrman.asm`. Headers name **Borland C++ 2.0** and the flags (`-ml -G -O -Z -y`, plus `-r-` per file) and cross-reference Ghidra addresses and file offsets. BSS order is reproduced by generated `bssXXXX.c` files that declare variables in address order, because BCC orders BSS by symbol hash and the original names are lost (generator: `tools/bssdef.py`). `ovrint.c` re-implements the game's INT 3Fh hook that reopens `START.EXE` for floppy swaps. Byte-identity is said to be checked with `tools/bcc.py`. | **none** (all rights reserved) | One "Initial commit", 2026-10-11 20:43 UTC. The `tools/` scripts and build files are **not** in the repo. The byte-exact claim is **(unverified)**. |
| EOB1 | — | No public disassembly or decompilation was found (GitHub, GitLab, forums). Partial knowledge: eob-go notes, Larsson's private 2007 disassembly, archived eob.wikispaces.com | — | gap |
| eob.wikispaces.com (archive) | https://web.archive.org/web/20130923004015/http://eob.wikispaces.com/ | Larsson's and CFou!'s format and RE notes (linked from ModdingWiki) | ? | content **(unverified)**; web.archive.org was not reachable from this survey |
| CFou! INF dumps | via https://moddingwiki.shikadi.net/wiki/Eye_of_the_Beholder_Maze_Information_Format | Commented 68000-assembler dumps of all INF files (EOB1 June 2006, EOB2 Nov 2006) | ? | archived downloads |
| commercial-game-sources/eye_of_the_beholder_ii | https://github.com/commercial-game-sources/eye_of_the_beholder_ii | **Mislabelled.** Despite the name it holds the AESOP/EOB3 bundle (arun build 2a, DAESOP 0.85, aesop32, eob3fix, runtime, sound, saved forum threads), mirrored from an archive.org item whose title calls it the 1991 Westwood "EOB2 engine source". **It is not EOB2 source.** | none | archived 2026-02-11 |

### 1.4 AESOP, EOB3 and Dungeon Hack

| Name | URL | What it offers | Licence / terms | Status |
|---|---|---|---|---|
| VOGONS t=20601, "[New] AESOP/16, AESOP/32 engine thread" | http://www.vogons.org/viewtopic.php?t=20601 (refused automated access; read through the saved copy in the repo above, `Docs/`) | Restarted on 2009-01-22 by mirekluza (Mirek Luza) after the original thread (cached up to 2009-01-12) was deleted. Attachments: `aesop32.zip` (compiler + docs), `runtime.zip`, `sound.zip` (MOD32SND by John Ratcliff). Includes the arun build recipe and EOB3-on-AESOP/32 play reports (SB16 popping; DOSBox 0.74 pops where 0.73 does not) | forum | last reply in the saved copy: 2011-02-10 |
| John Miles' release terms | same thread; ScummVM forum t=2397 (bot-blocked) | Miles stated that he holds the copyright to the AESOP package and allowed its use without restrictions. Later projects (Thirdeye, the daesop port) describe it as **public domain**. The thread also says the runtime interpreter was first withheld because it contained SSI material, yet the local survey finds runtime source + exact EOB3 binaries in `runtime.zip` (`01`, `10`). | permission by forum statement; **no licence text** | provenance of SSI-specific parts (`EYE.C`, xfer) is an open legal question |
| AESOP interpreter build 2a ("arun") | in the bundle above | Open Watcom project that rebuilds the AESOP/32 runtime: `ARUN.EXE` is renamed `INTERP.EXE`. `src/` has 13 `.c` + 19 `.h` (incl. `EYE.C`, `RT*.C`, `EVENT.C`, `GRAPHICS.C`, `SOUND32.C`) and `asm/RT.ASM`; **VFX only as `VFX.OBJ`/`VFXA.OBJ` + `VFX.H`**; party-transfer (xfer) code binary-only. Needs Miles' AIL and VFX libraries. EOB3's `EYE.RES` must first be converted with DAESOP. | as above | 2007 (per `01`) |
| DAESOP 0.85 | bundle; modern port https://github.com/thomashodgkinson1987/daesop | Resource extract/replace, bytecode disassembler, EOB3 → AESOP/32 conversion (bitmaps, fonts, patches) | original: public domain (Luza); port: MIT, AI-assisted | port 24 commits, 2026 |
| **Thirdeye** | https://github.com/psi29a/thirdeye ; https://mindwerks.net/projects/thirdeye/ | From-scratch C++20 AESOP/16+32 host (SDL3, OpenAL, WildMIDI, Qt6 launcher). VM ports the `RT.ASM` dispatcher (88 opcodes); event system; RES/GFF readers; VFX shape-table and font decoders; XMIDI via WildMIDI plus a built-in OPL3 synth; ports of DAESOP and Miles' ARC compiler. **Automap** (M key) with fog of war, saved per slot while keeping saves DOS-compatible. Docs on the EOB3 save format, `ITEM.DAT`, `CREATE.SAV`, and a radare2 disassembly of arun's xfer. | **GPL-3.0** (all code since 0.86) | Started 2013 by Bret Curtis. 0.89.0 = 2026-07-13; 0.90.0 (Dungeon Hack) unreleased. EOB3 "playable", but char-gen is partial (`CHGEN.EXE` has no source), party restore is stubbed, only the intro cinematic is wired, and pages are flattened to one surface (self-reported, `docs/progress.md`, Aug 2026). The repo contains `CLAUDE.md` (AI-assisted). |
| pc-dungeonhack-doc | https://github.com/vs-sr-dev/pc-dungeonhack-doc | Dungeon Hack / AESOP/16 docs: RES container and dictionaries, object model, 165 kernel calls, 88-opcode bytecode checked over 334 classes and 83,399 instructions, `MAZE.EXE`; Python tools | MIT | updated 2026-08-26 |
| dungeon-hack-plus | https://github.com/Ekco-S64QTN6/dungeon-hack-plus | Patcher that adds EOB1–3 art, monsters and sounds to Dungeon Hack (shows EOB3 ↔ DH asset compatibility) | ? | 2026-10-31 |
| AIL 2 source | https://github.com/Tronix286/AIL2 (mirror) | Miles AIL V2.14 (real mode) and AIL/32 V1.05 sources and `.ADV` drivers: the sound layer of EOB3 and its helpers | Miles' release of 2000-05-26: "open-source freeware", any purpose | mirror (+CMS driver) |
| Windows/SDL ports of the released runtime | — | None found apart from Thirdeye **(unverified)** | — | — |

## 2. Methodologies proven on comparable games

### 2.1 Case studies

| Project | URL | Target / toolchain | Method | Licence | Status / lesson |
|---|---|---|---|---|---|
| **OpenDUNE** | https://github.com/OpenDUNE/OpenDUNE ; https://forum.dune2k.com/topic/20614-opendune/ ; https://forum.dune2k.com/topic/23770-opendune-05-released/ | Dune II 1.07 (Westwood, Borland, overlays) | Sept 2009: an in-house *runtime-guided* decompiler (16-bit real mode → C; a JIT variant was dropped) plus **LibEMU** (DOS + 80386 emulation) produced a playable build that was C but still emulated. **Overlays** were the main obstacle: they load at varying addresses, self-modify, and some functions differ by one bit. Functions were then rewritten by hand. 0.5 (2011-07-28) had all functions in real C; LibEMU was dropped by 2011-08-03 (0.6). | GPL-2.0 ("or later" not verified) | Active (last push 2026-09-30). About 2 years from "emulated C" to native C. The decompiler was never published as a reusable tool **(unverified)**. |
| **Cryogenic + Spice86** | https://github.com/OpenRakis/Cryogenic | Cryo *Dune* CD (real mode) | Runs the original EXE in Spice86 and replaces functions with C# overrides keyed by segment:offset. Uses dumps (CFG, execution flow) and auto-generated memory accessors. Driver segments are remapped to fixed addresses at load time. | Apache-2.0 | Fully playable as a hybrid; about 80 overrides |
| OpenCiv1 | https://github.com/rajko-horvat/OpenCiv1 | Civilization 475.05 | Disassembly → C#, with code not yet translated running on a virtual CPU and replaced step by step | **(unverified)** | WIP (2024 press coverage) |
| Restunts | https://github.com/4d-stunts/restunts ; https://wiki.stunts.hu/wiki/Restunts | Stunts | An IDA script exports reassemblable ASM; the rebuild works; functions are ported to C one at a time | ? | Disassembly done; C port minimal (Nov 2023) |
| f15se2-re + **mzretools** | https://github.com/neuviemeporte/mzretools | F-15 SE II (MSC 5.x) | IDA listings → ASM/C headers. `mzdiff` is a relocation-aware instruction-level comparison; `mzsig`/`mzdup` give signatures and similarity; `mzptr`; `dosbuild.sh` runs DOS compilers in headless DOSBox | GPL-2.0 | Active; Microsoft-C-centric |
| **ReC98** | https://github.com/nmlgc/ReC98 ; https://rec98.nmlgc.net/blog | Touhou PC-98 (Turbo C++ 4.0J + TASM) | Full matching decompilation, built with MS-DOS Player + Tup on Windows; the blog documents Borland code generation | see repo | TH01 complete (2022); crowdfunded; best Borland know-how base |
| **Keen 1–3 reconstruction** (K1n9_Duk3) | https://pckf.com/viewtopic.php?t=18248 | Commander Keen 1–3: **Turbo C++ 1.00** (explicitly *not* 1.01) + TASM ≥2.0; later versions need BC++ 2.0 | Byte-identical after LZEXE/PKLITE. BSS order (by symbol-name hash in TC++ 1.x) was recovered by compiling randomly named probe variables, then mapping the names (`BSSCHEAT.H/.EQU`). BC++ 3.0 orders variables differently, which can cause serious bugs. | GPL | 2025-12-15, update 2026-01-05. **Directly relevant to EOB1.** |
| Cosmore | https://github.com/smitelli/cosmore | Cosmo's Cosmic Adventure (Turbo C 2.0 + TASM 1.0, in DOSBox) | Reconstruction with about 96 % byte agreement; later native port digows/cosmo (MIT) | see repo | done |
| **Betrayal at Krondor** | https://github.com/canassa/betrayal-at-krondor | `KRONDOR.EXE` + `SX.OVL` + `VMCODE.OVL`, BC++ 3.1/3.0/2.0, TASM, TLINK | Byte-matching tree for 1.00 and 1.02. Built under **QEMU + FreeDOS**: KVM for bcc31/TASM, TCG for the BC++ 2.0/3.0 objects. DOSBox fails on those ("illegal descriptor"). The **DOS clock is pinned** because TLINK stamps overlay info with the date. The toolchain tarball is hash-pinned with Nix. | MIT (own code) | 2026; 8 of 207 modules cleaned; `CLAUDE.md` present |
| gamesrc-ver-recreation | https://www.doomwiki.org/wiki/Gamesrc-ver-recreation (403 to automated fetch) | Wolf3D/SOD/Catacomb (Borland C++ 3.x), Doom/Strife etc. (Watcom) | Modifies released sources until they reproduce the shipped EXEs byte for byte. Leftover differences: garbage between string literals and `__LINE__`. | per game | since 2014 (repo location **unverified**) |
| Duke3D 1.5 recreation | https://forums.duke4.net/topic/10026-restoration-of-a-few-games-exes-versions/ | Watcom C **10.0 exactly** (not 10.0a/b) | Partial recreation | — | Shows how sensitive Watcom point releases are |
| pcrecomp | https://github.com/sp00nznet/pcrecomp | 16-bit MZ → C static recompiler (`lift16`, MSC patterns, overlay decode) with an SDL2 runtime; Wolf3D and Blake Stone playable | Its README notes that lifted output is a derivative of the original binary | MIT | Active; FBOV not mentioned |
| comclash | https://github.com/cunhalima/comclash | Watcom 9.5C LE (*Complex Clash*): regenerates source from the EXE and rebuilds it, with a `make compare` target | — | MIT | Small, but a Watcom-9.5/LE precedent for EOB3 |

### 2.2 Tools

| Tool | URL | What it offers | Licence | Status / caveats |
|---|---|---|---|---|
| Ghidra | https://github.com/NationalSecurityAgency/ghidra | MZ loader; `x86:LE:16:Real Mode` decompiler; FID databases (Borland/TC libraries must be self-built) | Apache-2.0 | 12.2 (22 Oct; year 2026 inferred). Segmented far pointers and large-model code confuse analysis (forum reports). **FBOV unsupported**: issue #5543, open since 2023-07-10, label "Status: Future" (2026-06-08): https://github.com/NationalSecurityAgency/ghidra/issues/5543 |
| Ghidra FBOV workarounds | same issue thread | NancyAurum/NancySadkov's "mzap" (pre-relocates FBOV, or adds the overlay segments to the MZ relocation table); GeReV's `LoadBorlandOverlays.java` script; `tp_overlay.py` (gg-sl-oss "binary-comp") | various **(unverified)** | community, 2024–2026 |
| Ghidra LE/LX loaders | https://github.com/oshogbo/ghidra-lx-loader ; https://github.com/nautilusbits/retrokit | DOS/4GW LE (EOB3 `INTERP.EXE`). retrokit adds Watcom calling conventions, Open Watcom runtime signatures, Miles/period library recognition, XMIDI conversion and an MCP server | Apache-2.0 | lx-loader builds up to Ghidra 10.3 (2023); retrokit v0.1.0 (13 Oct, year 2026 inferred), Ghidra 12 |
| IDA Home/Pro | https://hex-rays.com | DOS loader handles **Borland FBOV**, Microsoft and Turbo Pascal overlays; staff confirmed IDA Home includes the MZ loader (2025-01-31) | commercial | No 16-bit Hex-Rays decompiler (no current official statement found; the 2021 product list shows 32/64-bit x86 only). Legacy IDA Freeware 5.0 handled MZ/FBOV (per the #5543 reporter). |
| **IDA SDK** | https://github.com/HexRaysSA/ida-sdk | Source of that DOS loader: `src/ldr/dos/dos_ovr.cpp` (`LoadCppOverlays` = FBOV header + segment table; `LoadMsOverlays`; `LoadPascalOverlays` with INT 3Fh stubs) | MIT (repo-level; the file header has no licence text) | v9.x tags; **reusable reference for our own FBOV loader** |
| FBOV note (ReWolf) | https://habr.com/en/articles/264947 (2015-08-17) | FBOV header: magic `FB` `OV`, u32 overlay size, u32 `exeinfo` (offset from the MZ start), i32 segment count; 4×u16 records (seg, maxoff, flags, minoff); a variant where `exeinfo` points past the table; an IDA bug fix | article | — |
| Reko | https://github.com/uxmal/reko | General decompiler with MS-DOS real-mode support; overlays not documented | GPL-2.0 | 0.12.5 (2026-09-29) |
| dis86 | https://github.com/xorvoid/dis86 | Rust 16-bit real-mode decompiler, function by function, flat text segment only; output aimed at an unreleased "Hydra" hybrid runtime | none stated | WIP |
| **Spice86** | https://github.com/OpenRakis/Spice86 | .NET 10 real-mode emulator for RE: 8086 complete, 80186 except BOUND, **no protected mode**. DOS 5-like INT 21h, EMS/XMS, VGA/EGA/CGA. GDB server (port 10000, `monitor dumpall`). CFG/function dumps and C# code generation. OPL/SB ported from DOSBox Staging. | Apache-2.0 | 16.1.0 (NuGet 2026-08-05). Not usable for DOS/4GW. Overlay handling is not documented. |
| Spice86 Ghidra plugin | https://github.com/OpenRakis/spice86-ghidra-plugin | Imports Spice86 dumps | Apache-2.0 | Ghidra 11.3.1 only; C# generation broken |
| DOSBox heavy-debug (SVN/Staging) | build with `--enable-debug=heavy`; command lists in VOGONS posts and e.g. https://yurichev.com/blog/55/ | Memory breakpoints (BPM/BPPM/BPLM), `LOG` → `LOGCPU.TXT`, `MEMDUMPBIN` | GPL-2.0+ | mature (forum-level documentation, **unverified** per version) |
| DOSBox-X | https://dosbox-x.com | Built-in debugger; a GDB/QMP server only in forks (e.g. lokkju/dosbox-x-remotedebug, `--enable-remotedebug`; `gdbserver=true`, port 1234; QMP 4444) | GPL-2.0+ | forks **(unverified)**; one report of an empty `LOGCPU.TXT` in DOSBox-X |
| radare2 | https://github.com/radareorg/radare2 | Used by Thirdeye to disassemble arun's xfer functions via the `.map` | LGPL-3.0 | — |
| objdiff | https://git.axiodl.com/encounter/objdiff | Object diff for matching decompilations; an `omf` branch exists | ? | OMF/16-bit support **(unverified)** |
| Recompendium | https://recompendium.com/en/ | Catalogue of decompilations, recompilations and ports (finding more precedents) | — | — |

### 2.3 Original compilers: availability and legal status

| Compiler | Needed for | Availability | Legal status / notes |
|---|---|---|---|
| Turbo C++ **1.00** (May 1990) | EOB1 `EOB.EXE`, `INTRO.EXE`, `START.EXE` | Abandonware sites only (WinWorld lists TC++ 1.x/1.01; a 1.00 image there is **unverified**) | Proprietary (Borland → Embarcadero/Idera); never released for free |
| Turbo C++ 1.01 (Feb 1991) | **Not** a substitute: its code generation differs from 1.00 (Keen 1–3) | Formerly a Borland/Embarcadero "Antique Software" download (all rights reserved, no redistribution, reportedly for registered users); the Embarcadero item page now returns 404 | free download historically; redistribution prohibited |
| Borland C++ **2.0** (1991) | EOB2 `START.EXE`/`SETUP.EXE` (EOB3 `CHGEN.EXE` is BC++ 3.1, found later: `94` §6) | WinWorld (abandonware); the BaK project ships it inside its toolchain tarball (legal grey zone) | Proprietary. Real-mode `BCC` runs in DOSBox; the protected-mode `BCCX` (A.I. Architects 286 extender) needs QEMU or real DOS (BaK). |
| Borland C++ 2.0–3.x / TASM / TLINK | `AESOP.EXE` (1993 RTL), `CINE.EXE` (1991 RTL), `CHARCOPY.EXE`/`SOUND.EXE` (per `01`) | as above | Proprietary |
| Watcom C/386 **9.x** | EOB3 `INTERP.EXE` (AESOP/32 V1.00, 1992–93) | Abandonware only | Proprietary (Sybase/SAP); exact version (9.0/9.01/9.5) is an open question |
| Open Watcom 1.9 / 2.0 | arun-style rebuilds, native helper tools | https://github.com/open-watcom/open-watcom-v2 | Sybase Open Watcom Public License 1.0 (OSI-approved; not FSF/Debian-free). A relicensing to Apache-2.0 was discussed (wiki, 2023) with no outcome found. Derived from Watcom 11, so it is not expected to reproduce 9.x code byte for byte **(unverified; Duke3D shows that even 10.0 vs 10.0a matters)**. |

Byte-matching pitfalls seen in these projects:

* the exact point release (TC++ 1.00 vs 1.01; Watcom 10.0 vs 10.0a);
* BSS/variable order set by a symbol-name hash (Keen, nixheb), so names must be probed or emulated;
* register variables (`-r-`) and loop shape (nixheb's `goto` note);
* TLINK writing the DOS date into overlay info (BaK), so the clock must be pinned;
* executable packers (LZEXE for `CHARCOPY`/`SOUND`, see `01`);
* garbage bytes between string literals and `__LINE__` differences (gamesrc-ver-recreation);
* the GOG one-byte crack in `EOB.EXE` (see `01`).

### 2.4 Pros and cons for our three targets

| Approach | EOB1 (TC++ 1.0, FBOV, `.OVL` drivers) | EOB2 (BC++ 2.0, FBOV) | EOB3 (AESOP) | Pros | Cons |
|---|---|---|---|---|---|
| Matching decompilation with original tools (Keen, BaK, ReC98, nixheb) | Fits well; needs TC++ 1.00 | Fits well; nixheb lead | Runtime source exists, so only the exact Watcom 9.x is needed (VFX/AIL OBJs are in the bundle); `CHGEN`/`CINE`/`CHARCOPY` (Borland) fit | Provable correctness (hash match); readable C | Compiler licences; slow builds in emulators; FBOV link layout must be reproduced |
| Hybrid emulate-and-replace (OpenDUNE, Spice86, OpenCiv1) | Works (real mode); overrides must be keyed by overlay + offset | same | Spice86: helpers only; no DOS/4GW | Always playable; incremental | VROOMM moves code at runtime; C#/.NET runtime does not fit "portable C" |
| Static recompilation (pcrecomp `lift16`, OpenDUNE stage 1) | Possible once FBOV is unpacked | same | `INTERP.EXE` not needed (source exists) | Fast route to a native build | Unreadable output; derivative work; no FBOV support out of the box |
| Clean reimplementation (ScummVM, Thirdeye, eob-go) | Already exists (ScummVM) | Already exists (ScummVM) | Thirdeye (partial) | Readable, portable | Cannot give byte-identical binaries; licence (GPL) |
| Decompiler-first (Ghidra, Reko, dis86, IDA) | Needed for analysis | same | LE loader + Watcom signatures | Speed | Output not compilable as-is; 16-bit far pointers need manual typing |

## 3. Supporting libraries and specifications

### 3.1 Westwood and EOB file formats

| Spec / code | URL | Coverage | Licence | Status |
|---|---|---|---|---|
| ModdingWiki, EOB index | https://moddingwiki.shikadi.net/wiki/Eye_of_the_Beholder | PAK, ADL, CPS/CMP/EGA, PAL/COL, `item.dat`, `itemtype.dat`, `text.dat`, decorations (`.dat`/`.dec`), font v2, INF, MAZ, SAV, VCN, VMP | wiki | partial |
| PAK (Westwood) | https://moddingwiki.shikadi.net/wiki/PAK_Format_(Westwood) | Three versions; **v1 = EOB1**. About half of EOB1's PAKs have garbage end offsets; the game uses a size table hard-coded in the EXE. | wiki | good |
| LCW ("Format 80") | https://moddingwiki.shikadi.net/wiki/Westwood_LCW | Absolute and relative variants. References: EA's C&C sources (`LCW.CPP`, `LCWCOMP.ASM`), Vladan Bato (Pascal), OmniBlade's output-matching C++ reconstruction | OmniBlade: GPL | good |
| XOR delta ("Format 40") / WSA | https://moddingwiki.shikadi.net/wiki/Westwood_XOR_Delta , https://moddingwiki.shikadi.net/wiki/Westwood_WSA_Format | Delta frames | wiki | good |
| INF | https://moddingwiki.shikadi.net/wiki/Eye_of_the_Beholder_Maze_Information_Format | EOB1 header, 30 monster records, decoration commands (0xEC, 0xFB), event opcodes 0xFF…0xE2; EOB2 block layout; EOB1 localised builds are uncompressed (`.dro`/`.elo`). Many opcodes undocumented → ScummVM `script_eob.cpp` is the full reference. | wiki | stub |
| VMP / VCN / MAZ | https://moddingwiki.shikadi.net/wiki/Eye_of_the_Beholder_VMP_Format (+ `_VCN_Format`, `_Maze_Format`) | VMP (PC) is LCW-compressed; tile index = z-mask bit + mirror bit + 14-bit VCN index; 22×15 view cone; backdrop + 4 wall layers; 6 wall types | wiki | partial |
| SAV | https://moddingwiki.shikadi.net/wiki/Eye_of_the_Beholder_Save_Game_Format | EOB1 character block only (TheAlmightyGuru, 2021) → use ScummVM `saveload_eob.cpp` for the full layout | wiki | partial |
| ADL | https://moddingwiki.shikadi.net/wiki/ADL_Format | Pointer tables per game (EOB1, EOB2, Kyra 1/2, Dune II, LoL 1) | wiki | stub |
| EA C&C source releases | https://github.com/electronicarts (2020 Remastered DLLs; 2025-02-27 TD/RA/Renegade/Generals) | Later Westwood library code (LCW etc.) usable for library-function identification; overlap with 1991 code **(unverified)** | GPLv3 | released |
| UnCPS-AGA | https://aminet.net/package/util/pack/UnCPS-AGA | CPS/CMP/VCN/VMP pack/unpack/view (Amiga) | ? | old |
| ScummVM `engines/kyra` | (above) | Working code for every format above, including original saves | GPLv3+ | active |

### 3.2 Sound (ADL, OPL, MT-32, Miles/XMIDI)

| Library | URL | Use for us | Licence | Status |
|---|---|---|---|---|
| ScummVM Westwood AdLib driver | `engines/kyra/sound/drivers/adlib.cpp` | ADL playback with EOB quirks (stop-sound restart on fast CPUs, teleporter sound offset EOB1 vs EOB2) | GPLv3+ with an LGPL-2.1+ notice | active |
| AdPlug `adl.cpp` | https://github.com/adplug/adplug | ADL player derived from the ScummVM code (dual-licensed 2006) | LGPL-2.1+ or GPL-2+ (Debian copyright file) | maintained |
| Nuked-OPL3 | https://github.com/nukeykt/Nuked-OPL3 | Accurate OPL3 core (also OPL2 use) | LGPL-2.1 | stable |
| DOSBox `dbopl` | DOSBox source | Fast OPL2/OPL3 | GPL-2.0+ | stable |
| ymfm | https://github.com/aaronsgiles/ymfm | OPL/OPL2/OPL3 cores | BSD-3-Clause | stable |
| Opal | from Reality Adlib Tracker, https://www.3eality.com/productions/reality-adlib-tracker | OPL3 (no rhythm mode) | public domain | stable |
| Munt (mt32emu) | https://github.com/munt/munt | MT-32/CM-32L/LAPC-I (EOB3 via AIL) | LGPL-2.1+ (library) | 2.7.3 |
| ScummVM Miles drivers | `audio/miles_adlib.cpp`, `audio/miles_midi.cpp`, `audio/midiparser_xmidi.cpp` | AIL AdLib/OPL3 and MT-32 driver emulation, XMIDI | GPLv3+ | active |
| AIL2 sources | https://github.com/Tronix286/AIL2 | Original driver logic and timbre handling (`.ADV`, `.AD` banks) | "open-source freeware" (Miles, 2000) | mirror |
| WildMIDI | https://github.com/Mindwerks/wildmidi | XMI/MIDI rendering (used by Thirdeye) | library LGPL-3.0+, player GPL-3.0+ | maintained |
| libADLMIDI | https://github.com/Wohlstand/libADLMIDI | OPL MIDI synth with AIL XMI support; several OPL cores | mixed (LGPL-2.1+ … GPL-3.0+ parts) | 1.6.2.1 (2026-08-30) |
| SSI MEL (in `CINE.EXE`) | — | No public documentation found | — | gap |

### 3.3 AESOP-specific formats (VFX and friends)

* **Specs and code.** RES container with dictionaries, the object/class model, bytecode, VFX shape tables, VFX fonts and GFF
  containers are covered by Thirdeye (GPLv3, working decoders), DAESOP (public domain), pc-dungeonhack-doc (MIT, best prose
  spec), the AESOP manuals (`aesop32.zip`: `DOC/AESOP.doc`, `DOC/MANUAL.DOC`) and `VFX.H` in arun.
* **VFX.** The VFX implementation itself is published only as object files. A port needs our own blitter/shape code;
  Thirdeye's decoders are a reference.

### 3.4 DOSBox memory notes for ASE-style tools

* **How ASE attaches.** ASE finds the DOSBox window by its title (the default fits official DOSBox 0.74; the string is
  configurable), then scans the process memory for the party's character records after a game is loaded. For details see
  https://www.dosgameclub.com/forums/topic/the-all-seeing-eye-ase and `40`/`60` for the decoded memory maps.
* **Address translation.** DOSBox keeps guest RAM in one host allocation (`MemBase`). Guest physical address = host address −
  `MemBase`; in real mode that is segment×16 + offset. The base changes per build and run, so external tools must search for
  it. Exposing it as named shared memory was proposed on VOGONS (not merged, **unverified**):
  https://www.vogons.org/viewtopic.php?p=280866
* **Alternatives to scanning.** Run DOSBox under a host debugger with hardware watchpoints; use the DOSBox-X GDB/QMP forks;
  or use Spice86's GDB server and memory dumps.
* **EOB3.** `INTERP.EXE` runs flat 32-bit under DOS/4GW. Whether its linear addresses equal guest physical addresses
  depends on the extender's paging under DOSBox **(unverified)**. An ASE3-style reader must translate them.
* **For the unified engine.** Expose game state through an API (party, level, position, map buffer, explored flags) instead
  of scanning memory, and keep ASE's data model as that API's shape.

## 4. Recommendation

### 4.1 Per target

**EOB1** (`EOB.EXE` + `INTRO.EXE` + `START.EXE` + `*.OVL`)
1. **Analysis.**
   * Ghidra 12 with **our own FBOV loader or script**, porting the logic of `dos_ovr.cpp` (MIT) and ReWolf's header notes.
   * Load the `.OVL` drivers as separate programs.
   * DOSBox-X/Staging debug builds for dynamic work; Spice86 runs for coverage and CFG dumps (real mode).
   * Use IDA Home only as an optional cross-check.
2. **Recompile milestone.**
   * Toolchain: Turbo C++ **1.00** + TASM + TLINK, run in a scripted headless DOSBox (QEMU + FreeDOS as fallback), with the
     DOS date pinned.
   * Write our own MZ+FBOV-aware diff tool, modelled on mzretools `mzdiff`.
   * Reproduce BSS order with the Keen/nixheb technique.
   * Target: the pristine v1.7 EXE (see `01`).
3. **Semantics.** Use ScummVM's EOB code and the `kyra.dat` resource tables as the behavioural oracle and to identify
   tables. Read only, unless the project goes GPLv3.
4. **Port.** Replace the video drivers, AdLib/PC-speaker, keyboard and timer with SDL, keeping the game modules as C (the
   OpenDUNE / cosmo pattern).

**EOB2** (`START.EXE`, `SETUP.EXE`, `MGA/XGA.OVL`)
* Use the same pipeline with Borland C++ **2.0** (real-mode `BCC` in DOSBox; QEMU if `BCCX` turns out to be needed).
* **First contact nixheb** about a licence and the missing `tools/`. Until there is a licence, treat the repo as unusable
  and avoid copying from it.
* Share code with EOB1 only where it is instruction-identical (~11 %, `20`). The same pipeline later covers EOB3's
  `CHGEN.EXE`.

**EOB3**
* `INTERP.EXE`: the source exists and matches the shipped binaries (`01`, `10`). A byte-identical relink needs the exact
  Watcom C/386 9.x plus the VFX/AIL OBJs, so keep it as an optional sanity check.
* Main effort: port the runtime (C plus `RT.ASM` → C, as Thirdeye did) to portable C, and replace VFX with our own
  renderer and AIL with Nuked-OPL3/Munt + XMIDI.
* `CHGEN.EXE` → EOB2 pipeline. `CINE.EXE` (MEL/GFF) and `CHARCOPY.EXE` → Ghidra + DOSBox.
* Use Thirdeye (GPLv3) as a behaviour and design reference, and pc-dungeonhack-doc/DAESOP for formats. Analyse `INTERP.EXE`
  in Ghidra with retrokit or the LX loader.

**Automap (ASE features).** Build it natively from engine state, MAZ data and the wall tables. Use ScummVM 2026.4.0's
automap, Thirdeye's automap, CFou!'s AGA maps and the Sega CD map as UI references. Do not reuse ASE code or data,
especially the clue-book texts, which are SSI copyright, without Joonas' permission.

### 4.2 Reuse matrix (licences)

**Decision 2026-11-03: the project is GPLv3**, so the column "In a GPLv3 project" applies (`90-roadmap.md` Phase 0).

| Component | Licence | In a GPLv3 project | In an own/permissive-licence project |
|---|---|---|---|
| ScummVM EOB code, Miles/XMIDI drivers, kyra tables | GPLv3+ | yes (game-data tables: user-extracted only) | reference only |
| ScummVM `adlib.cpp` | GPLv3+ with an LGPL-2.1+ notice | yes | possibly under LGPL; check the notice's scope first |
| Thirdeye, DeepCrawlerForge | GPL-3.0(+) | yes | reference only |
| OpenDUNE, Spectalum | GPL-2.0 | only if "or later" | reference only |
| Spice86, Ghidra, retrokit, IDA SDK, pcrecomp, comclash, Hack the Beholder, pc-dungeonhack-doc, daesop port | Apache-2.0 / MIT | yes | yes |
| Nuked-OPL3, Munt, WildMIDI, AdPlug | LGPL | yes | yes (LGPL compliance / dynamic linking) |
| Unicorn (oracle-harness CPU core) | GPL-2.0 | not in one binary with GPLv3 code; standalone test tools only | standalone tools only |
| ymfm, Opal | BSD-3 / public domain | yes | yes |
| AESOP sources, DAESOP (original), AIL2 | permission by statement / PD / freeware | probably | probably; provenance risk for SSI parts |
| nixheb/eob2-sources, eob-go, EOB1 Godot remake, dis86 | no licence | no | no |
| ASE, ASE3, CFou! AGA builds | closed | no | no |
| Game executables, data and extracted tables | rights holders | user-supplied only | user-supplied only |

### 4.3 Risks

* **Legal: derivative code.** Reconstructed source and rebuilt EXEs are derivatives of copyrighted code; pcrecomp's README
  says the same about lifted output. The rights chain is unclear: SSI/Westwood code; the D&D licence with WotC; the 2022
  digital re-release published by SNEG. Keep reconstructed code private or get advice before publishing, and never ship
  game data.
* **Legal: toolchain.** TC++ 1.00, BC++ 2.0 and Watcom 9.x are proprietary and not redistributable, so a public CI
  cannot ship them.
* **Taint.** Reading unlicensed code (nixheb) or GPL code and then writing non-GPL code invites claims. Decide the licence
  first and document clean-room boundaries.
* **AESOP provenance.** There is only a forum-level permission and no licence file. The SSI-specific parts (`EYE.C`, xfer)
  may not be Miles' to give.
* **Technical.**
  * The FBOV tooling gap (custom loader and linker work).
  * TC++ 1.00 availability (1.01 is not equivalent).
  * DOSBox cannot run Borland's protected-mode compilers.
  * VROOMM overlay layout must be reproduced at link time.
  * ScummVM is not bit-exact.
  * Several young, AI-assisted projects (Thirdeye, BaK, EOB1-Godot, DeepCrawlerForge, daesop port) make self-reported
    claims that need verification before anyone relies on them.
* **Duplication.** ScummVM already gives faithful EOB1/2 play plus an automap. The value of this project lies in the
  verified decompilation, unifying with EOB3, and ASE-level features.

## Open questions

1. Exact compiler builds and flags: TC++ 1.00 (and which edition) for `EOB.EXE`/`INTRO.EXE`; BC++ 2.0 (BCC vs BCCX) for EOB2
   `START.EXE` and `CHGEN.EXE`; Watcom C/386 9.0/9.01/9.5 for `INTERP.EXE`. Identify them from RTL fingerprints (`01`).
2. Will nixheb publish a licence and the `tools/` (`bcc.py`, `bssdef.py`, `unoverlay.py`)? Does the claimed byte-exact
   build reproduce v1.1 or v1.0?
3. Is there a written permission or licence for the AESOP runtime, including the SSI-specific `EYE.C` and xfer code? Why
   does arun need DAESOP-converted resources if `runtime.zip`'s binaries equal the shipped ones (`10`)?
4. Would Joonas (ASE/ASE3) allow reuse of data models or documentation? Which parts of ASE's item, monster and clue data
   are SSI-derived?
5. Would ScummVM's EOB maintainer (athrxx) share original RE notes or databases? Could a non-GPL project get an exception
   for specific files (e.g. `adlib.cpp`'s LGPL notice)?
6. What are the licences of GeReV's `LoadBorlandOverlays.java` and the "mzap"/`tp_overlay.py` tools?
7. Where is gamesrc-ver-recreation hosted now? Is K1n9_Duk3's BSS-probing method documented beyond the forum post?
8. Is there any documentation of SSI's MEL sound system and the GFF cut-scene format beyond Thirdeye's reader?
9. How does DOS/4GW map linear to physical memory under DOSBox (for ASE3-style readers and our validation harness)?
10. ~~Which licence will the unified engine use?~~ GPLv3 (decided 2026-11-03), so ScummVM and Thirdeye code can be reused.
11. Who holds the EOB1–3 code rights today (SSI → Mattel → Ubisoft? Westwood → EA? WotC for the D&D marks), for any
    permission request?
