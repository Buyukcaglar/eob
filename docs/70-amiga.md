# 70 — Amiga material: EOB1/EOB2 AGA conversions, encrypted sources, Westwood tool kit

Scope: everything Amiga-related under `_references/` (and the PC tools/docs bundled with it), studied for later
phases (automap, localisation, format cross-checks). Static inspection only: no program was executed, no password
was guessed. Evidence = file contents, archive metadata (names, sizes, CRC32, dates) and CRC32 matching against
known plaintext files. Claims not directly proven are marked *(inferred)*. Dates are archive/file dates as stored
(no time zone recorded).

## Executive summary

* **EOB1 AGA 1.09** and **EOB2 AGA 1.05** (both "beta", 22.12.2006, giftware) are fan ports by **CFou!** (Bertrand Jardel). They are *not* new engines: the original Amiga Westwood executables were disassembled with ReSource, patched and re-assembled for 68020+/AGA, so they load **PC VGA graphics** while keeping **Amiga sound/music** and the Amiga EOB1 game data.
* New features: in-game **automap** (TAB key; cheat mode; parchment screen; explored cells kept in a `*.MSK` file saved with the game), **multi-language text** (EN/DE/FR/IT/PL, chosen from the Workbench locale), bug fixes, AGA end sequence (EOB1), morphing intro pictures (EOB2).
* Provenance by CRC32: EOB1 AGA has 387 files: 111 identical to DOS EOB1, 78 identical to Amiga EOB1, 178 new or changed. EOB2 AGA has 439 files: 194 identical to DOS EOB1/EOB2, 112 identical to Amiga originals, 132 new or changed.
* The two **AES‑256 zips cannot be read without the password**. Their listings show CFou's **EOB2 AGA project**, stored twice (both halves are identical): a 1.47 MB ReSource disassembly plus include modules (`.EOB1-automap.i`, `.EOB1-Translations.i`, …), ECS/VGA data sets and translation tools (2005–2012). `UnCPS-AGA_SRC.zip` holds the source of his CPS tool and `westwoodtool.library`.
* `Westwood_PC_tools`: a 2006 community kit. It has Bato's C&C format doc (Format80/40, CPS/SHP/WSA), the eob.wikispaces INF opcode doc, a Java EOB1 (Amiga data) loader with format notes and Paul Mueller's C sources, `inf-map.c`, CPS decompressors, map viewers/editors, test saves, and an LSD doc disk with level maps.
* For us this is **reference material**: an automap design (look, legend, controls, save state, cheat), a localisation model, independent format notes and test data for our DOS decoders, and a list of known Amiga/DOS data differences. It is not code we can reuse (licences below).

---

## 1. "EOB1 AGA MAP 1.09" and "EOB2 AGA MAP 1.05"

### 1.1 Identity

| | EOB1 AGA | EOB2 AGA |
|---|---|---|
| Reference archive → extracted | `eob1/amiga/EOB1-AGA-MAP-1.09.lha` → `_extracted/eob1/amiga_map_1.09/` | `eob2/amiga/EOB2-AGA-MAP-V1.05.lha` → `_extracted/eob2/amiga_map_1.05/` |
| README title | "Eye Of The Beholder AGA Multi languages V1.09 (beta) on 22.12.2006" | "Eye Of The Beholder II v1.05 AGA (beta) on 22.12.2006" |
| Author | CFou! (all code, ReSource work); the `westwoodtool.readme` names him as Bertrand JARDEL | same |
| Credits (README) | end-sequence graphics: Marco Pedrana; translations: Marco Pedrana (IT), Denis Lechevalier (FR), Mailman (PL), CFou! (DE, adapted from the German ECS version); format help: DK2, JackAsser, Xyquaatu, Zetr0; OS help: Wepl; AmigaGuide manual and solution: Mrodfr | format help as for EOB1; JOTD (`_LVO` auto-seeker); German: CFou! |
| Status | giftware (Dune II AGA and maybe Lands of Lore were planned) | same |
| Needs | AGA (checked at start-up since 1.07), `westwoodtool.library` (OS 3.0+, 68020), `lowlevel.library`, `diskfont.library` | AGA, Workbench 3.0+, fast RAM, `lowlevel.library`, `westwoodtool.library` ≥ v1.0 |
| Start | WHDLoad `EOB-AGA.Slave`, or the Workbench script `EyeOfTheBeholder-AGA` (`cd data-vga` / `run eob`) | `EOB2-AGA.Slave`, or `EyeOfTheBeholder2-AGA` (`run eobII-aga`) |
| History (README) | 1.05 first full AGA → 1.07 external library → 1.08 multi-language → 1.09 automap + cheat + MSK, potion names, FR beta | 1.01 (15.09.06) → 1.02 morph intro → 1.03 `.SPR` 16-of-256-colour sprites, multi monster palettes, protection removed → 1.04 DE/EN → 1.05 automap, cheat, MSK, FR/IT beta, German level 11 crash fixed |
| Known bug / to-do | — | automap shadows wrong on 68060; "special locations" still to be added to the automap; translations unfinished |
| Extras | `DOCS/`: AmigaGuide manual + solution (Mrodfr, Nov 2006), 25 GIF screenshots, 12 IFF level maps (identical to the LSD14 doc disk, §3.1) | — |

### 1.2 Executables (AmigaOS hunk format; layout read with a hunk parser; roles *(inferred)* unless stated)

| File | Size / hunks | Role and evidence |
|---|---|---|
| EOB1 `data-vga/eob` | 5,856 B, 2 CODE | launcher (console window, `council.cps`, "User Abort Requested"); same size as the original Amiga EOB1 `eob` |
| EOB1 `data-vga/EOB1` | 55,012 B, 4 hunks | intro player: loads `TITLE/WTRDP1-3/ORB/KING/… .CMP` (PC EOB1 intro pictures) and `INTRO*.CPS`/`NEWINTRO1.SMUS` (Amiga audio), `Languages/TEXT.CGB`; the original Amiga `EOB1` is 40,508 B |
| EOB1 `data-vga/eob2` | 231,600 B, 22 hunks | **main game**. The original Amiga EOB1 `eob2` is 190,400 B with 17 hunks. AGA hunks #8–#21 have exactly the sizes of original hunks #1–#14, and the main code grew from 153,388 to 162,432 B. New hunks: #1 CODE 6,404 B = **automap** (disassembled, §1.6); #2 DATA 1,572 B = MSK buffer (1,569 B rounded up); #3 DATA 1,464 B; #4 CODE 15,384 B; #5 CODE 1,332 B (language loader; uses `Languages/%s.%s`); #6/#7 pointer tables (315/126 relocations, string tables) |
| EOB2 `data-vga/EOBII-AGA` | 336,936 B, 55 hunks | main game (code hunk 174,068 B, 5,601 relocations). The source zip also lists `EOBII.old` 299,696 B, which is presumably the original Amiga EOB2 executable |
| `westwoodtool.library` | 17,072 B (EOB1, v1.0, 09.09.06) / 17,872 B (EOB2, 16.09.06) | CFou's shared library (Aminet `util/libs`), 40 functions per `westwoodtool_lib.i`: read/pack/unpack CPS, Format80 pack/unpack, read/test/display VCN/VMP, convert VGA VCN to planar, palette conversion (VGA 6-bit ↔ RGB4 ↔ RGB32), screen setup. The doc and readme are shipped too |

### 1.3 Data provenance (CRC32 match of every file; full per-file tables in `docs/data/amiga_eob{1,2}_aga_*_files.csv`)

| Class | EOB1 AGA 1.09 | EOB2 AGA 1.05 |
|---|---|---|
| Identical to DOS (GOG) data | 111 (EOB1 PAK members: 48 CPS, 17 CMP, 11 MAZ, 5 VCN, 5 VMP, 5 PAL, 7+2 COL, 4 DAT, …) | 186 DOS EOB2 (113 CPS, 15 MAZ, 5 VCN/VMP, 22 PAL, 6 DEC, 9 DCR, …) + 8 DOS EOB1 |
| Identical to original Amiga files | 78 Amiga EOB1: 41 audio `*.CPS` (IFF 8SVX ×19, INST ×12, SMUS ×3 stored; 6 method-3 and 1 method-1 files not decoded), all 12 `LEVEL*.INF`, `ITEM.DAT`, `ITEMTYPE.DAT`, `BLUE.DAT`…, 13 language files (the original English INF/TEXT), fonts | 100 Amiga EOB2 (23 `.SAM`, 6 `.OUT`, 32 CPS, 15 INF, 2 DAT…; matched against the `.ECS_*` folders of the zip listing) + 12 Amiga EOB1 (`SFX1‑4.CPS`, flute samples, fonts) |
| New or changed by the project | 178 (104 language files, executables, `AutoMap.CPS`, `automap.pal`, `EOBDATA.MSK`, `LEVEL3.MAZ` fix, developer saves `EOBDATA.SAV-*`, …) | 132 (51 language files, 29 `.SPR`, new palettes, morph intro, `.MSK`, saves, …) |

So both builds use **PC VGA graphics** (CPS, VCN/VMP, palettes; EOB2 also DEC/DCR) and **original Amiga audio**. EOB1 also keeps the **Amiga game data** (INF scripts, item tables). EOB2 uses the Amiga INF files, and its README notes that sounds were fixed "using VGA 'INF' files". Both releases contain the same `AutoMap.CPS` (9,193 B) and `automap.pal` (768 B).

### 1.4 File types → DOS equivalents

| Amiga/AGA file | Format (verified unless marked) | DOS EOB1/EOB2 equivalent | Notes |
|---|---|---|---|
| `*.CPS` (images) | Westwood CPS, method 4 (LCW), 320×200 chunky (64,000 B), optional 768-byte 6-bit palette | same files | byte-identical PC files |
| `*.CPS` (Amiga EOB1 sounds/music) | CPS container. Method 0 (stored) wraps **IFF 8SVX** samples, **INST** records (`LEVELSAM*`) and **SMUS** songs; methods 3 (RLE *(inferred)*) and 1 also occur | `*.ADL`/`*.SND` (no equivalent) | in the samples checked, the first word is the file size for methods 0/1/3 and size − 2 for method 4 |
| `*.OUT` / `*.SAM` (EOB2) | CPS (LCW) wrapping IFF SMUS songs / IFF INST lists | `*.ADL`/`*.SND` | Amiga only |
| Amiga 32-colour CPS (`ITEMICN.CPSecs`, originals) | unpacks to 40,000 B (5 bitplanes of 8,000 B one after another, 320×200) + optional 64 B palette (32 × `0RGB`, big-endian) = 40,064 B | same name `.CPS` | the palette sits inside the unpacked data, and the palette-size field is 0 (`Eob.java` reads `raw[8000*plane+byte]`) |
| `*.VCN` (Amiga original) | u16 tile count **little-endian** (BLUE.VCN: `e0 05` = 1504 tiles, which matches the file size), 16 × `0RGB` colours, 40 B per tile (8 rows × 5 planes) | `*.VCN` (count, 2×16 palette maps, 32 B/tile at 4 bpp) | `eob1spec_amiga.txt` says "HI,LO" order; the data proves that wrong. AGA builds use the PC VCN |
| `*.VMP` | same as PC ("Exactly the same as the PC-version") | `*.VMP` | |
| `*.MAZ` | 6-byte header + 32×32×4 wall bytes | `*.MAZ` | identical except EOB1 `LEVEL3` (§1.5) |
| `*.INF` | CPS/LCW script | `*.INF` | see §1.5; language variants `LEVELn.I<LL>` |
| `*.CMP`, `*.COL`, `*.PAL` | LCW full-screen intro pictures; 768-byte palettes | same | identical PC files |
| `ITEM.DAT`, `ITEMTYPE.DAT` | **big-endian** on Amiga | little-endian | same record layout (14 / 16 bytes) |
| `TEXT.DAT` | u16 **little-endian** offset table + strings, on Amiga too | `TEXT.DAT` | |
| `EOBDATA.SAV` | Amiga EOB1 33,107 B (fields start `00 01`, so big-endian *(inferred)*); Amiga EOB2 46,897 B | DOS EOB1 33,101 B | not interchangeable *(inferred)* |
| `LEVELS.TMP` | engine's compressed level state (string "Map compression failure: size of map = %d") | same name (24,480 B in both the Amiga EOB1 sample and DOS patch 1.9.2) | |
| `*.MSK` | **new**: automap explored mask (§1.6) | none | |
| `*.SPR` (EOB2) | **new**, 20 B: u16 flag (0000/FFFF), u16 count, 16 palette indices (16-of-256 colour remap for items/monsters) *(inferred)* | none | built by `_MakeSpriteFiles.spr.asm` |
| `fonts/eobf6`, `eobf8` | Amiga diskfonts | `*.FNT` | |
| `Languages/*` | per-language copies, §1.7 | separate localised DOS releases | |
| `*.Slave`, `*.info` | WHDLoad slave, Workbench icons | — | |

### 1.5 Original Amiga EOB1 data vs DOS EOB1 (Amiga copy in the Java package vs GOG PAKs, decoded)

| File | Difference |
|---|---|
| `LEVEL*.MAZ` | 11/12 identical. `LEVEL3`: one cell differs, (x4,y30): Amiga `01 03 02 08`, DOS `01 0d 02 12`. The AGA build's `LEVEL3.MAZ` (= `LEVEL3.MAZ.fixedMap`; `.old` = Amiga original) also changes (x9,y18) west face `0x17`→`0x02`, a map fix *(inferred)* |
| `LEVEL*.INF` (unpacked) | header byte 0x2D (in the "max monsters / time-diff" field of inF_explain) is **lower on Amiga in levels 2–12**, by 10 in all but level 4 (DOS→Amiga: 80→70, 100→90, 150→120, 50→40); level 1 is 0 in both. For levels 2–5, 7, 8 and 11 this is the only difference. LEVEL1: 8 bytes in the monster area (two fields hold 0/4 swapped); LEVEL3 also byte 0x28 (`ff` vs `01`); LEVEL10: 30 bytes; **LEVEL6, 9, 12 differ a lot** (different sizes) |
| `ITEM.DAT` | 448 items; 444 identical after the endian swap; 4 differ (flag byte, and the unidentified/position fields of item 11) |
| `ITEMTYPE.DAT` | 57 types; 56 identical; type 4: the 16-bit field at offset 12 reads `0x0500` vs `5`, so that field is probably two bytes, not one word *(inferred)* |
| `TEXT.DAT` | 51 strings; 3 differ, including #50 (the ending text). Amiga has a graphical end sequence (`FINALE*.CPS`; the AGA README calls its own a "GFX adaptation of ECS version") |

### 1.6 The automap (reference for our automap)

**Behaviour (README):** press TAB in game to open a full-screen map of the current level. Explored cells are kept in `EOBDATA.MSK` (EOB2: `EOBDATAn.MSK`, one per save slot *(inferred)*) and saved and loaded with the game. **Cheat mode** shows hidden buttons, fake walls and the full map, and lets you move freely on the map with the cursor keys. To-do: "special locations". Bug: shadows wrong on 68060.

**Look:** `AutoMap.CPS` is a 320×200 parchment (burnt dark-brown border, a title rule at the top right), drawn with `automap.pal`. From the code: the grid starts at **(8,4)** with **7×6-pixel cells**, so 32×32 cells fill 224×192 px on the left. The legend and level name go in the right column (x ≥ 232).

**Legend strings** (from `Languages/EOB1.GB`, `EOB2.GB`, and also inside the EOB1 executable):
* Shared: Pit, Ceiling Pit, Flagstone, Teleport, Closed door, Opened door, Stairs, Button/Lever, Niche, Portal, Fake wall, Hidden button.
* EOB1 special places: Falls, Dwarf's camp, Kenku's nest, Jail, Golem, Beholder.
* EOB2 special places: Darkmoon, Tomb, Jail, Torture room, Fragile wall, 4 Winds wall, resurrection, Sword wall, Mantis nest, Mouth, Wasp nest, Beholder, Ants nest, Altar, Mage room, Secret stairs, Alcove, Spec. button, Ornament wall, Sculture room [sic], Medusa room, Mirrors room, Lights room.

**Implementation (static disassembly of EOB1 `eob2` hunk #1; the same ×7/×6 cell code is at file offset ≈0x40B3E in `EOBII-AGA`, so the module is shared):**
* It walks the **live in-memory maze**, 32×32 cells with a **10-byte stride** (`adda.l #$a,a0`): 4 wall bytes N/E/S/W + 6 bytes. This matches `inf-map.c`'s `TMapBlock {Wall[4]; ItemID; InfOffs; unk1}` for EOB2. Doors opened and walls changed by scripts are therefore shown.
* Every wall byte is looked up in a 256-entry table that gives a class: 0 none, 1–2 wall, 3 door, 4/5 stairs, 6 other. This fits `walltypes.txt` (Air, Wall1, Wall2, Open-Door, Stair-up, Stair-down, Teleporter) *(inferred)*.
* Walls are drawn by testing each neighbour's facing side (byte offsets −318, +13, +320, −9 = the S side of the north cell, W of east, N of south, E of west), with checks at the map edges.
* Icons are placed at `x = 8+7·cx (+dx)`, `y = 4+6·cy (+dy)`. Per-side offsets are N(0,−6) E(7,0) S(0,6) W(−7,0), and the direction steps are (0,−1)(1,0)(0,1)(−1,0). Door icons are 0x0E/0x0F (+2 for some door IDs), chosen by orientation. Stair icons are 0x12+direction (+4 for class 5). Fixed icons are used for specific wall IDs (0x1A, 0x1B, 0x1C, 0x34, 0x24–0x2E). These IDs are hard-coded and specific to a level set *(inferred)*.
* When a global flag is set (the cheat mode *(inferred)*), wall IDs 0x39/0x40/0x42/0x43 of class 1–2 that are marked in a second table get an extra marker (fake walls or hidden buttons *(inferred)*). A helper decides whether each cell is drawn, presumably by testing the explored bit *(inferred)*.

**MSK file format (verified on 3 files):** 1 byte (0 in all samples) + N × 128-byte level slots (32 rows × 4 bytes, 1 bit per cell, MSB = x 0) + 32 bytes (all zero in samples). EOB1: N = 12 (1,569 B); EOB2: N = 32 (4,129 B). The slot-to-level mapping and the first/last bytes are not confirmed (Open questions).

**What this teaches us (design, not code):** keep 1 bit per cell per level for explored state and store it with the save. Draw from the live maze state, not from the `.MAZ` file. Classify walls through the level's wall mapping (INF `0xFB` mapping to wall type) instead of hard-coded IDs. Make legend and special-location labels data-driven and translatable. Keep a debug "reveal" mode. The original engines seem to have no explored flags the port could reuse, since CFou added his own mask *(inferred)*; compare doc 20, open question 3.

### 1.7 Translation support

* **Languages:** EOB1 AGA has GB, DE, FR (beta), IT, PO; EOB2 1.05 has GB, DE, FR/IT (beta) and PO strings. The 2008 project data (zip listing) adds complete IT and PL work.
* **Selection:** `lowlevel.library` picks the language from the Workbench locale (IT/FR/EN/DE). A 2-byte file `Languages/EOB1.language` (or `EOB2.language`) holding `GB`/`IT`/`DE`/`PO`/`FR` forces one. Inactive samples ship as `EOB1.language1/2` (contain `PO`) and `EOB2.language1/2` (contain `DE`).
* **File naming** `<base>.<first letter of original extension><LL>`:
  * `LEVELn.I<LL>`: CPS-packed INF with translated strings (`LEVEL1.IGB` is 1,971 B, the same as the Amiga `LEVEL1.INF`).
  * `TEXT.D<LL>`: `TEXT.DAT` format.
  * `*.C<LL>`: CPS screens containing text (`CHARGENB`, `INVENT`, `TEXT`, `TEXT2`).
  * `CREDITS.T<LL>`.
  * `EOB1.<LL>` / `EOB2.<LL>`: plain newline-separated text with the strings taken out of the executable (menus, messages, item names, automap legend).
  * The folders also hold translators' alternates (`EOB1.IT-hexaae`, `-marco`, `.luca` …): EOB1 `Languages/` has 122 files, EOB2 `languages/` 73.
* **Tooling (zip listing, not readable):**
  * `.translations-Works/` has `English`, `French`, `German`, `Italian`, `Polish` and a `Language-xx` template.
  * Each has an `EOB2-LangFilesMaker-<LL>` script, INF/TEXT/CREDITS as editable `.asm` sources (`LEVELn.INF-EOB2-IT.asm`), and `CHARGENB`/`INVENT` screens as AGA raw (64,000 B) and ECS raw (40,000 B) or IFF.
  * `.EOB2-TEXT-INF-REssourcer/` holds `EOB2-INF-ReSourcerV2`, `EOB2-TextFileResourcerV2`, `EOB2-Credits-REsourcerV01` (converters from game files to source and back *(inferred)*), `EOB2-German-Rip.lha` and `ITEM.DAT-EOB2.asm`.
* **Model for us:** keep all engine strings in per-language tables, keep per-language variants of text-carrying data (INF, TEXT.DAT, text screens), and pick the language automatically with an override. Note that German DOS INF files are **uncompressed** (inF_explain), so our loader must accept both.

---

## 2. Encrypted source archives

**Status:** `amiga/EOB1&2-AGA-SRC-full.zip` and `amiga/UnCPS-AGA_SRC.zip` use WinZip AES‑256 (Deflate). Every file entry is encrypted, so **contents cannot be read without the password**. No password was tried. Readable: the central directory (names, sizes, CRC32, dates). `_extracted/amiga/EOB12-AGA-SRC-full/` and `_extracted/amiga/UnCPS-AGA_SRC/` were already there: zero-filled or zero-length placeholders from an earlier failed extraction. **Do not use them.** Full listings with CRC matches: `docs/data/amiga_src_zip_listing.csv`, `docs/data/amiga_uncps_zip_listing.csv`.

### 2.1 `EOB1&2-AGA-SRC-full.zip` — 3,536 files / 112 dirs, 68.3 MB unpacked

* **Duplicate halves:** `EOB1_AGA_SRC/` and `EOB2_AGA_SRC/` hold the same 1,768 files with identical size, CRC32 and date. The top folder entry is dated 2023‑01‑11 (when the archive was made *(inferred)*).
* **It is the EOB2 project:** `EOBII-AGA.asm`, `EOB2-AGA.Slave` (CRC equal to the 1.05 release) and EOB2 data. **No EOB1 AGA main disassembly is listed** *(inferred: not included)*, although the include files are named `.EOB1-*`; they are probably the shared module set.

| Path (under `EOB1_AGA_SRC/`) | Files | Dates | What it is |
|---|---|---|---|
| `EOBII-AGA.asm` | 1 (1,472,606 B) | 2008‑09‑02 | full **ReSource 6 disassembly** of Amiga EOB2, patched for AGA (68k asm); `.src/` keeps the 2006‑12‑16/19 versions |
| `.EOB1-automap.i` | 48,834 B | 2006‑12‑21 | **automap module** (asm include); `.src/` copy 48,814 B, 2006‑12‑16 |
| `.EOB1-Translations.i` | 50,281 B | 2006‑12‑10 | language/translation module |
| `.EOB1.i`, `.EOB2.i`, `.DOS_High_Functions_CF!.i`, `.Sprite.Asm`, `westwoodtool_lib.i` | — | 2006 | shared engine patches, DOS-library helpers, sprite code, library offsets |
| `EOB2-Linker.script`, `EOB2.file1‑4.asm`, `eob2.table`, `Overlay/` (`Overlay.doc`/`.readme` 1998) | — | 2006–2008 | build by **overlay linking**. `EOB2.0`…`EOB2.4` (284–304 KB, 2008‑09‑02) are build outputs or overlay parts *(inferred)* |
| `EOBII-Linker_WHD.asm/.slave/.inf` | — | 2005‑09 | WHDLoad loader for the original game (pre-AGA work) |
| `EOBII.old` | 299,696 B | 2006‑08‑17 | original Amiga EOB2 executable *(inferred)* |
| `_MakeSpriteFiles.spr.asm`, `ItemMaz.iff/.raw`, `WBfed` (1992 font editor *(inferred)*) | — | 2006 | asset tools: `.SPR` generator, automap item graphics *(inferred)* |
| `.files-ECS-VGa/.ECS_GFX/_Others/_SFX/_VCN_VMP` | 127/60/64/21 | 1992 originals | **original Amiga EOB2 data** (64/64 SFX and 54/60 others found in the AGA release; Amiga saves `EOBDATA0‑5.SAV` 46,897 B) |
| `.files-ECS-VGa/.VGA_GFX/_SFX/_VCN_VMP/_others` (+`_En_plus`, `_Missing-ecs`) | 215/22/21/67 | 1991 originals | **PC EOB2 data**: 214/215 GFX and all SFX are CRC-equal to GOG EOB2. `START.EXE` is 333,328 B (size of v1.1) but has a different CRC (`8F6B81BD`; GOG `D3A4D75F`), a patched copy *(inferred)* |
| `.reworkedFiles/` (`.EOB2morphIntro`, `.ITemICN`, `.NewDoor`, `.SPR`, `.fixedFiles`, `.fonts`, `.newOutPorts`, `.newPal`, `.notneeded`) | 149 | 2006 | new and fixed assets that went into the releases |
| `data-ecs/`, `data-vga/` | 271 / 355 top-level (+ fonts, libs, 90 language files) | to 2012‑12‑13 | runnable data trees for the ECS and AGA builds; 345 of the 355 top-level `data-vga` files are CRC-equal to the 1.05 release |
| `.translations-Works/` | 211 | 2006‑10 … 2008‑09‑09 | translation projects (§1.7) |

Dates run from 2005‑09 (WHDLoad work) through Dec 2006 (releases) to Sept 2008 (rebuild and translations), with stray files up to 2012. The project continued after 1.05 *(inferred)*.

### 2.2 `UnCPS-AGA_SRC.zip` — 228 files / 12 dirs, 4.1 MB unpacked (2006‑07 … 2006‑11; 2015 repack)

| Path | What it is |
|---|---|
| `UnCPS-AGA.asm`, `.UnCPS.i`, `.UnVCN_VMP.i`, `.ViewAGA.i`, `.DOS_High_Functions_CF!.i`, `UnCPS-AGA` (binary), `UnCPS-AGA(-0.8/-0.9).lha`, `.readme` | CFou's Amiga **CPS/VCN/VMP viewer, packer and unpacker** (Aminet); `.src/.old-WithoutLibrary/` = pre-library version |
| `WestwoodTool.library.asm`, `westwoodtool.doc/.readme/_lib.i/.lha` | library source (68020 asm) |
| `.DOCS-Formats/`: `CrunchCPS.asm`, `decrunchCPS.asm/.exe`, sample `TEXT-GB.CPS`/`.raw`, `XANATH*.CPS`, `WESTWOOD.CPS` | LCW **packer** and unpacker in asm, with test pairs (packed and unpacked) |
| `.DOCS-Formats/CPS-format-info/`: `ccfiles4-all-formats.txt`, `inF_explain.txt`, `smus.txt/.lzx` (CRC-equal to the plaintext copies in `Westwood_PC_tools`), `EobViewer.java` (7,533 B, a different file from `Eob.java`) | format docs |
| `.example-Files/`: `32colors/` (Amiga EOB1 CPS), `VCN/` (EOB1/EOB2 VCN/VMP, Amiga and VGA), `vga/`, `LandsOfLore/` (incl. `PARCH.CPS`, `parch.iff`, `parch2.iff`) | test data |
| `UNSUPPORTED/skelwar.CPS`, `WIZARD.CPS` | CPS **method 1** files that the tool did not support (CRC-equal to the Amiga EOB1 `WIZARD.CPS`) |

**If the password ever becomes available:**
* `.EOB1-automap.i` would be a direct automap reference.
* `.EOB1-Translations.i` and the LangFilesMaker/ReSourcer tools are a localisation pipeline.
* `CrunchCPS.asm` is an LCW encoder.
* `EOBII-AGA.asm` is a labelled 68k disassembly of the whole EOB2 engine. Amiga code, but the same Westwood game logic, so it can help name functions in the DOS binaries.

---

## 3. `_extracted/amiga/Westwood_PC_tools/.OthersPC-AMigaTools-DOCS/`

### 3.1 Catalogue (nested archives extracted to `_extracted/amiga/nested/<name>/`; nothing executed)

| File | What it is (evidence) | Relevance |
|---|---|---|
| `DOCS/CPS-SHP-WSA--SMUS-format-info/ccfiles4-all-formats.txt` | "Command & Conquer File Formats, Revision 4" by Vladan Bato: MIX, PAL, template/BIN, SHP, **CPS**, WSA, **Format80** and **Format40** with Pascal code (from Mix Manager) | high: LCW spec (validated, §3.2) |
| `…/inF_explain.txt` | eob.wikispaces article: EOB1 INF layout (header ≈0x1F2, decoration commands `0xEC`/`0xFB`, **event opcodes 0xFF…0xE2** with pseudo-code for Set/Change wall, annotated LEVEL1 header) + **EOB2 INF block A/B/C** layout (30 monster records × 30 B, scripts, 6-byte "maze specials") | high: INF interpreter cross-check |
| `…/smus.txt` | e-mail from Don Adan to CFou (31 Aug 2006): SMUS tempo word at byte 20; PAL/NTSC playback-rate patch | low (Amiga music only) |
| `…/smus.lzx` | LZX archive, one member `smus` (47,165 B, presumably EA's SMUS spec); 7-Zip cannot open LZX, so **not extracted** | low |
| `DOCS/EyeOfTheBeholderDocs-LSD14.lha` | LSD doc disk #14: hints, manual parts 1–2, solution, strategy, treasure guide (text), and **12 IFF level maps** (2006‑03‑06 repack) | medium: map checks for test levels; text is SSI manual material |
| `eob1loaderjavasrc.zip` | **Java EOB1 loader** (§3.3) + `spec/` notes + Paul Mueller C sources + **Amiga EOB1 data** (268 files, including derived `.CP_`/`.TXT` dumps and `s/SKID_ROW`, a cracked release) | high for cross-checks; do not redistribute data |
| `some-inf-code.zip` → `inf-map.c` | C, "cloning MAP/SCRIPTING from EOB II", for the German (uncompressed) PC INF files. Documents the **in-game 10-byte map block** (`Wall[4]`, `ItemID`, `InfOffs`, `unk1`), 32×32 map, 30 monsters | high (EOB2 INF/runtime layout) |
| `walltypes.zip` → `walltypes.txt` | EOB1 wall IDs/types: air 0, walls 1/2, open door 3, stairs up 4 / down 5, teleporter 6, plus decoration examples (button 60, lever 55, door 8/3/12, pipe, inscription, alcove, pressure plate) | medium (automap classes) |
| `uncps.zip` → `uncps.exe` | Win32 console (MinGW, linked 2005‑11‑13), `Usage: %s <file.cps>`; the original eob.wikispaces decompressor *(inferred)* | low (we have our own) |
| `eob_uncps.zip` → `eob_uncps.exe` | .NET 2.0 "EOB UNCPS for Windows", "Copyright (c) Microlynn 2006", part of eob.wikispaces.com; routines `cps_copy`/`cps_rle`/`cps_lz77`, Format30/Format80 menus | low; hints at the CPS method 1/3 decoders |
| `enc80_full.zip` → `enc80_full.exe` | Win32 (UPX-packed, 2006‑02‑16), Format80 **encoder** *(inferred from name)* | low (binary only) |
| `EoBMapEdit.zip` → `EoBMapEdit.exe` | Win32 (UPX, Delphi-style 1992 link stamp; file 2004‑01‑04), EOB map editor *(inferred)* | low (binary only) |
| `WestPak2.exe` | Win32 (UPX, Delphi-style), Westwood PAK tool *(inferred)* | low |
| `xwe116.zip`, `xwe_beta.zip` | XWE (eXtendable WAD Editor) with palettes `eob1.act`, `eob1-t.act`, `eob1-t2.act`, `eob3.act` | low |
| `amiga/EOB1-2-Viewer.lha` → `EOBI&IIViewer.zip` | AMOS program "Editeur de niveaux de EYE OF THE BEHOLDER I & II" (FireWorks © 1993, French): MAZ viewer (`.AMOS` source + compiled Amiga exe + `amos.library`) | low |
| `amiga/eob_icons.lha` | 2 Workbench icons used by the AGA releases *(inferred)* | none |
| `amiga/eob levels.zip` | 7 Amiga EOB1 saves `level 1…7/EOBDATA.SAV` (33,107 B), same as the AGA `EOBDATA.SAV-L1…L7` | low (Amiga saves) |
| `NomDesTraducteursEOV.txt` | French list of translators (Polish: Sebastian Rosa, Italian: Marco Pedrana, French: Denis Lechevalier), then a pasted part of Bato's CPS/Format80 text | none |

### 3.2 Format knowledge and its use for DOS EOB1/EOB2

* **CPS container.** Bato reads the header as `size−2, 0004h, ImSize, Palette`. The EOB reading is: u16 size−2, u16 method, u32 unpacked size, u16 palette bytes (0/768). These are the same 10 bytes. All 79 `CPS/CMP/INF` members of the DOS EOB1 PAKs use method 4; doc 20 also lists method 0 (raw). Amiga data also uses methods 1 and 3 (and 0 for audio). Method 3 is RLE *(inferred)*. Method 1 is unknown (UnCPS-AGA could not handle it; `eob_uncps` has a "`cps_lz77`" routine).
* **Format80 / LCW.** Five command forms: short relative copy `0ccc pppp pppppppp`, literal `10cccccc`, medium absolute copy `11cccccc p16`, fill `FE c16 v`, long absolute copy `FF c16 p16`. A Python decoder written from this text decodes 78 of the 79 method-4 `CPS/CMP/INF` members of the DOS EOB1 PAKs, and all 12 Amiga EOB1 INF files, to exactly the header size. The exception is `EOBTITLE.CMP` (EOBDATA4.PAK, header says 64,000 B): it decodes to 162,511 B, the top ≈100 rows look right and the rest is garbled. This is flagged for the DOS-format work. The engine also **compresses** (`LEVELS.TMP`), so an encoder is needed for save compatibility. References: `CrunchCPS.asm` (encrypted), `enc80_full.exe` (binary only), `wwtPackFormat80` (library binary).
* **Format40 / SHP / WSA / MIX / PAL.** Not used by DOS EOB1/EOB2: there are no WSA/SHP files in their file lists (EOB uses CPS + DAT rectangles, DEC/DCR). Of value only if Lands of Lore/Kyrandia-style assets come up.
* **PAK.** `eobSpec.txt`: u32 offset + NUL name; version 0 (EOB1) ends with the file size (sometimes "garbage"); later versions differ. This matches our EOB1 `EOBDATA*.PAK` reader.
* **VCN/VMP.** PC: count, two 16-byte palette maps (background and walls), 4 bpp tiles. VMP: 22×15 background tile words + wall-set blocks; bit 15 set means foreground. Amiga: see §1.4.
* **MAZ / INF.** MAZ is 32×32×4 face bytes (N,E,S,W). INF (EOB1): wall mapping `0xFB` (`mappingIndex, wallType, decorationID, flags…`) and event opcodes `0xFF` set wall … `0xE2` special window pictures. EOB2: blocks A/B/C, with 13-byte file names. Use as a second source next to our own disassembly. The Amiga/DOS INF deltas are in §1.5.
* **ITEM.DAT / ITEMTYPE.DAT / TEXT.DAT / SAV.** `eobSpec.txt` (with Paul Mueller's notes) gives the 14-byte item and 16-byte item-type records, TEXT.DAT control codes (`0x0D` new line, `0x06 xx` colour, `0x01` page break) and a rough SAV split (20 + 2070 + 92 + 8400 + 32000 + 4210 + 3 + 96 bytes). That split sums to 46,891 B, which is not the EOB1 size (33,101 B). It probably describes **EOB2** saves *(inferred)*: Amiga EOB2 saves are 46,897 B, 6 bytes more, just as Amiga EOB1 saves (33,107 B) are 6 bytes larger than DOS ones. Treat all of this as a hypothesis until checked against our disassembly.
* **Amiga images.** `eobamiga.txt` (linus@lovic.net) and `eob1spec_amiga.txt` describe the 5-bitplane, 32-colour `0RGB` layout. Only needed if we ever support Amiga data.

### 3.3 Java EOB1 loader (`nested/eob1loaderjavasrc/eob1loader/`)

* `Eob.java` (17 KB, Dec 2005; no author or licence in the file) has:
  * a `VCN` loader for **Amiga** VCN (5-plane, 40-byte tiles, `0RGB` palette);
  * `Test`, which shows a decompressed CPS (`INVENT.CP_`);
  * `Test2`, a working **first-person view renderer**: it combines `PLAYFLD` + VCN/VMP + MAZ through a 25-position field-of-view table and wall-block arrays (side and front walls at 4 depths) and looks up `m_level[(x+y*32)*4 + dir]`;
  * `Eob`, a top-down maze viewer *(inferred)*.
* `spec/eobSpec.txt` is a 27 KB format notebook. It points to Roman's "rdos" project, credits Paul Muller, and holds PAK/VCN/VMP/DEC/ITEM/TEXT/SAV/INF notes plus annotated LEVEL1.INF hex.
* `spec/paul-source/` has `eobwall.c`, `lolshp.c`, `lolvcn.c`: Paul Mueller's EOB wall renderer and LoL SHP/VCN code, **GPL v2 or later** (file headers).
* `data/` holds the cracked Amiga EOB1 files, plus `*.CP_` (raw unpacked CPS) and `*.TXT` dumps.
* Use: algorithm cross-check for our 3D view (field-of-view order, wall arrays) and Amiga-vs-DOS test data. The Java code is not something to port.

---

## 4. Using this material later; legal and provenance

### 4.1 Planned uses

| Phase / topic | Material | How |
|---|---|---|
| Automap (EOB1/EOB2, then EOB3) | AGA builds (§1.6), legend lists, `AutoMap.CPS` look, MSK format, `walltypes.txt`, `inf-map.c` block layout | design reference: explored bitset in the save, draw the live maze, data-driven legend and labels, cheat/debug reveal. Write our own code and art |
| Localisation | §1.7 naming and selection scheme, translation tooling layout | per-language string tables + per-language INF/TEXT/screens, locale auto-select with override |
| DOS decoders / test oracles | Bato LCW text, inF_explain, eobSpec, Amiga↔DOS deltas, `LEVELS.TMP`/SAV samples | second source for decoder unit tests; `docs/data/amiga_*.csv` CRC tables to identify files |
| Engine logic naming | encrypted `EOBII-AGA.asm` (only if the password is obtained legitimately) | label cross-reference for EOB2 functions |
| Variant handling | `LEVEL3.MAZ` fix, Amiga INF timing byte, EOB1 graphical ending | list of "known variants/bugs" for options in our port |

### 4.2 Legal and provenance notes

| Material | Owner / licence (as stated or inferred) | Implication |
|---|---|---|
| Game data and executables (DOS, Amiga ECS, data inside the AGA builds) | © Westwood / SSI / Electronic Arts (README: "(c) Westwood studios/EA L.A") | never redistribute; our port loads data the user owns |
| CFou's AGA executables, `westwoodtool.library`, new assets (`AutoMap.CPS`, `.SPR`, fonts, translations) | "giftware", no licence text, so **all rights reserved** by default; translations by the named translators | reference only; do not copy art, text or code; ask the author if needed |
| Encrypted sources | same author; access is controlled by password | do not attempt to decrypt; use only if the password is supplied legitimately |
| Paul Mueller C sources (`eobwall.c`, `lol*.c`) | GPL v2 or later (file headers) | reading is fine; copying code would make our code GPL. Clean-room use only |
| `inF_explain.txt` (eob.wikispaces) | CC BY-SA 2.5 | facts are free to use; quoting text needs attribution and share-alike |
| `ccfiles4` (V. Bato), `eobSpec.txt`, `eobamiga.txt`, `inf-map.c`, `Eob.java`, Delphi/.NET tools | no explicit licence | use facts only |
| Amiga EOB1 data in `eob1loaderjavasrc` | cracked release (`s/SKID_ROW`) | analysis only; never ship |
| LSD14 docs / Mrodfr guides | transcriptions of SSI manuals and fan text | reference only |

Files written by this survey: this document; `docs/data/amiga_eob1_aga_1.09_files.csv`, `amiga_eob2_aga_1.05_files.csv` (per-file provenance by CRC32); `docs/data/amiga_src_zip_listing.csv`, `amiga_uncps_zip_listing.csv` (encrypted-zip listings, `EOB1_AGA_SRC` half only, with CRC matches); nested extractions under `_extracted/amiga/nested/` (15 folders).

---

## Open questions

1. Is an EOB1 AGA source (the main disassembly) anywhere? The zip holds only EOB2, and its `.EOB1-*.i` includes are named after EOB1.
2. What are `EOB2.0`…`EOB2.4` (2008‑09‑02, 284–304 KB): overlay nodes, language builds, or ECS/AGA variants?
3. MSK: the meaning of the leading byte and the 32-byte trailer, and the slot↔level mapping. EOB2 has 32 slots for 16 levels; sub-levels?
4. Meaning of INF header byte 0x2D (lower on Amiga by 10, or 30 in level 4). A monster/timer speed tuned for Amiga timing?
5. CPS method 1 (Amiga `WIZARD.CPS`) and method 3 (`INTRO1.CPS`, `KUOTOAMOV1.CPS`): exact algorithms (only matters for Amiga data).
6. Is `AutoMap.CPS` derived from the Lands of Lore `PARCH.CPS` found next to it in the tool's example files?
7. Contents of `smus.lzx` (needs an LZX extractor; low priority).
8. Does the DOS engine keep any per-cell "visited" state that a native automap could use (cross-check with doc 20, open question 3)? The AGA port's separate mask suggests not, but this is unconfirmed.
9. Why does DOS EOB1 `EOBTITLE.CMP` not decode to 64,000 B with standard LCW (§3.2)? Another LCW variant, a different layout, or a file the game never uses?
