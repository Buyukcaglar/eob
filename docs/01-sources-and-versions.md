# 01 — Reference material, extraction and version identification

Survey date: 2026-11-03. All facts below were verified with the scripts in `tools/survey/` unless marked *(inferred)*.
Machine-readable companions: `docs/data/file_hashes.tsv` (size/MD5/SHA-1 of every game file per variant),
`docs/data/exe_fingerprints.txt`, `docs/data/*_segments.txt`, `docs/data/eob1_EOB.EXE_diffs.txt`.

## Executive summary

* **EOB1 (GOG)** = the final official DOS release, **"Version 1.7"** (CD build, `EOB.EXE` dated 1991‑04‑29).
  GOG ships the original files plus a **one‑byte crack** in `EOB.EXE` (manual-lookup copy protection bypass).
  The pristine original is recoverable from `EYE.PAK` (the CD's install archive, PKWARE‑DCL compressed) — done, CRC‑verified.
* **EOB2 (GOG)** = **English v1.1**, **German "V 1.6"**, **Spanish v1.0**, all three in one installer.
* **The "Eye of the Beholder III disk images" are not EOB3.** `_references/eob3/dos/disk images/EOB2 D1‑D3 1_0.img`
  are the **Eye of the Beholder II v1.0 (English) floppies** (PKZIP 1.1 self-extractors dated 1991‑12‑04).
  Compared with GOG EOB2 v1.1: 230 of 232 files are byte-identical; only `START.EXE` (v1.0 → v1.1) and `CREDITS.TXT` differ.
  → GOG EOB2 is indeed newer; there is **no second EOB3 version** in the references to compare against.
* **EOB3 (GOG) is newer than the retail release, and it is not the retail engine.** Retail EOB3 ran on **AESOP/16**.
  GOG ships John Miles' **AESOP/32** runtime (late‑1993 "Release 2.0/1025", 32-bit Watcom C + DOS/4GW; per the VOGONS
  thread SSI never shipped it, see `11-aesop-vogons-thread.md`) with the 1996 Borland launcher `AESOP.EXE`. Its
  `INTERP.EXE`, `AESOP.EXE`, `DOS4GW.EXE`, `A32*.DLL`, `MCGA.DLL` are **byte-identical** to the binaries in
  `_references/aesop/runtime.zip`, which also contains the **C/ASM source of that runtime** (see `10-aesop.md`).
  GOG's `EYE.RES` is the retail 1993 data (Release 1.1/706, 1993‑07‑06) **converted by the community tool DAESOP 0.85**
  (2006/07): resource 3 is byte-identical to DAESOP's `SAMPLE.RES` resource 3 and sits at the end of the file, and all
  317 superseded original resources are still inside, so the retail file can be reconstructed. The retail AESOP/16
  interpreter is **not** in the references. The GOG build is therefore the one to analyse: it is the only EOB3 build available.
* EOB3's character generator (`CHARGEN\CHGEN.EXE`) is a **Westwood/EOB2‑lineage program** (Borland C++ 1991, VROOMM
  overlays) and uses **byte-identical EOB2 v1.1 files** (`MGA.OVL`, `XGA.OVL`, `ITEM.DAT`, `CHARGEN.CPS`, fonts…).
* **Added 2026-11-28:** the retail EOB3 1.0 floppies (§5) and the owner's 1995 compilation CD (§7) now give the retail
  AESOP/16 interpreter, the retail 1.1 `EYE.RES` (= our reconstruction, byte for byte) and the pristine EOB2 v1.1
  `START.EXE` (GOG's crack: one byte). The statements above about what the references lack predate them.
* Two Amiga source archives are **AES‑256 encrypted** (password needed; listing only — see `70-amiga.md`).

## 1. What is in `_references/`

| Path | What it is (verified) |
|---|---|
| `aesop/aesop32.zip` | AESOP development kit: compiler/tool C sources (`DEV/`: SOPCOMP, RSCOMP, ARC, LEXAN, PREPROC, RESFILE, MAPCOMP, PALCOMP…, 1993) + `DOC/AESOP.doc`, `DOC/MANUAL.DOC` |
| `aesop/runtime.zip` | AESOP/32 runtime source (RT.ASM, RT*.C, EVENT, GRAPHICS, GIL2VFX, INTRFACE, EYE.C, SOUND32, MOUSE…) **plus the exact EOB3 runtime binaries** |
| `aesop/AESOP_INTERPRETER_BUILD_2a.zip` | 2007 community rebuild "arun" (Watcom project, .map/.sym, modified sources, binary-only VFX/AIL/XFER objects) |
| `aesop/DAESOP_0_85.zip` | 2006/07 AESOP resource decompiler (C source + readme) |
| `aesop/sound.zip` | AESOP sound modules (SOUND32, MODSND32, MOD32.ASM) |
| `aesop/ADDITIONAL_DH_RUNTIME_FUNCTIONS5.ZIP` | text: extra runtime functions used by Dungeon Hack (same engine family) |
| `aesop/readme.txt` | only a link: vogons.org thread t=20601 (provenance; digest in `11-aesop-vogons-thread.md`) |
| `eob1/dos/setup_eye_of_the_beholder_1.7_(28044).exe` | GOG installer, Inno Setup 5.6.2 (u); 145 data entries; en/de/es (only manuals differ for de/es) |
| `eob1/dos/EyeOfTheBeholderUnofficialPatchV1.9.2.7z` | fan "Unofficial Patch v1.9.2" (2025‑06‑15): full game folder with patched EXE/data |
| `eob1/amiga/EOB1-AGA-MAP-1.09.lha` | Amiga AGA EOB1 build with automap (see `70-amiga.md`) |
| `eob2/dos/setup_eye_of_the_beholder_ii_..._1.1_(28044).exe` | GOG installer, Inno 5.6.2 (u); 433 data entries; full en‑US, de‑DE, es‑ES game trees |
| `eob2/amiga/EOB2-AGA-MAP-V1.05.lha` | Amiga AGA EOB2 build with automap |
| `eob3/dos/setup_eye_of_the_beholder_iii_..._4.1.60_(28044).exe` | GOG installer, Inno 5.6.2 (u); 185 data entries; en only. "4.1.60" is SSI's own number (banner of `SOUND.EXE`: "SSI Sound Installer, Eye of the Beholder III 4.1.60") |
| `eob3/dos/disk images/EOB2 D1/D2/D3 1_0.img` | 720 KB FAT12 floppies = **EOB2 v1.0** (INSTALL.EXE + EOB1‑6.EXE PKSFX archives, 1991‑12‑04) |
| `ase/ase.zip` | All‑Seeing Eye automap for EOB1/EOB2 (Delphi, 2020) + EOB1/EOB2 Explorer tools |
| `ase/ase3.zip` | All‑Seeing Eye 3 automap for EOB3 (Delphi, v0.12, 2019) |
| `amiga/EOB1&2-AGA-SRC-full.zip` | **encrypted** (AES‑256) source of the Amiga AGA versions, 3,536 files |
| `amiga/UnCPS-AGA_SRC.zip` | **encrypted** (AES‑256) CPS tool source |
| `amiga/_Westwood_PC_tools.lha` | collection of PC/Amiga tools and format documents (CPS/SHP/WSA/INF docs, Java EOB1 loader source, map editors…) |

## 2. Extraction (reproducible)

| Step | Tool | Output |
|---|---|---|
| zip / lha / 7z / FAT images / PKSFX | 7‑Zip 25.01 (installed) | `_extracted/<area>/<archive>/` |
| GOG Inno Setup 5.6.2 installers | **`tools/survey/inno_extract.py`** (own, stdlib only; running the downloaded *innoextract* binary was not permitted) | `_extracted/eobN/gog/[<lang>/]` + `_inno_manifest.tsv` |
| EOB1 `EYE.PAK` (CD install archive) | **`tools/survey/blast.py`** (PKWARE DCL "explode", port of zlib `blast.c`) | `_extracted/eob1/cd_eye_pak/` |
| EOB1 `EOBDATA1..6.PAK` | **`tools/survey/pak.py`** (Westwood PAK) | `_extracted/eob1/pak/EOBDATAn/` |
| EOB2 floppies | 7‑Zip on `EOB1..6.EXE` (PKZIP 1.1 SFX) | `_extracted/eob2/floppy_1.0/` |

GOG installer specifics (needed to reproduce): each game file is stored **zlib-compressed** inside the Inno payload and
named indirectly: the `[Files]` entry installs `{tmp}\xx\yy\<md5>`; the Pascal-script calls
`before_install('<md5>', '<final name>', n)` / `after_install('<md5>', <stored size>, <final size>)` inflate and rename it.
Multi-language installers gate entries with `check_if_install('<lang>#', …)`. The extractor verifies every Inno chunk by
SHA‑1 **and** every inflated file against the script's MD5 — **0 mismatches for all three installers**.
Known cosmetic limitation: names not coming from `before_install` (e.g. `gog.ico`) are best-effort.

## 3. Eye of the Beholder I — versions

| Variant | Source | EOB.EXE MD5 | Notes |
|---|---|---|---|
| **v1.7 original (CD)** | members of GOG `EYE.PAK` | `1bde1dd37b40ab6de8ad11be33a44c5a` | 17 members, all CRC32 OK; data dated 1991‑03‑06, EOB.EXE/INTRO.EXE 1991‑04‑29, START.EXE 1991‑04‑17 |
| **GOG v1.7** | installer | `40c1fe4b7be43cfabd4039ee6b361a1d` | = original except **1 byte**: file 0x39C47 (overlay data +0x60F7, inside the copy‑protection overlay) `74`→`EB` (`jz`→`jmp`) |
| Unofficial Patch 1.9.2 | 7z | `faf70822a5c3a0431a608b0486a86216` | vs original: 69 bytes in 18 ranges of EOB.EXE, **all inside DGROUP data** (spell-name strings such as "M's Acid Arrow"→"Acid Arrow", "…Wnds", "Prot-Evil" hyphens; and static game tables at DGROUP+0x72A9…0x7A57, e.g. monster/item stat records) — no code changes, and the copy-protection byte is *not* patched; START.EXE "Version 1.7"→"1.9"; data: LEVEL1‑4.MAZ, LEVEL9.MAZ ("restored blocked rooms"), ITEM.DAT changed; ships EOBDATA.SAV/LEVELS.TMP |

* `START.EXE` (launcher) prints *"Eye of the Beholder Version 1.7"* and asks for graphics (CGA/Tandy/EGA/VGA) and sound (AdLib/SB, PC speaker, Tandy, none), then runs `INTRO.EXE` and the game.
* All GOG EOB1 data files (`EOBDATA1‑6.PAK`, `.OVL`, fonts, `INTRO.EXE`, `START.EXE`) are byte-identical to the CD originals.
* `EYE.PAK` itself is redundant at runtime (the game never references it); it is only the CD installer archive.
* `INSTALL.BAT` text ("Install must be run from the Eye of the Beholder CD") confirms the CD lineage.

## 4. Eye of the Beholder II — versions

| Variant | START.EXE | Size | Version string |
|---|---|---|---|
| Floppy v1.0 (the "EOB3" images) | `1acb6cb5…` | 333,296 | `V 1.0` (also contains a debug string "Now playing sound # %d") |
| GOG en‑US | `9dd15b06…` | 333,328 | `V 1.1` |
| GOG de‑DE | `2a871a4a…` | 336,208 | `V 1.6` (German menus: "ALTES SPIEL LADEN") |
| GOG es‑ES | `45fbc92d…` | 333,296 | `V 1.0` (Spanish menus; extra `*.X` files = Spanish graphics/text overlays) |

Floppy v1.0 vs GOG v1.1 (English): **230 identical**, 2 differ (`START.EXE`, `CREDITS.TXT` — reformatted).
Language trees differ in TEXT.DAT, ITEM.DAT, all LEVELn.INF (texts inside level scripts), fonts, some CPS screens, SETUP.EXE.
Copy protection: v1.1 still contains the manual-lookup prompt strings ("On the page with this symbol… Find line %d");
whether GOG neutralised the check was **not verified** (no original v1.1 binary to diff against) — open question.
*Answered 2026-11-28 by the compilation CD (§7):* its pristine v1.1 `START.EXE` (SHA-1 `de49ace3…`) differs from GOG's
in one byte, file offset 0x4742F, `74`→`EB` (`je`→`jmp short`, o2add:0ccf): GOG's crack, as the rebuild's `cpatch` row
already assumed. Every rebuilt `START.EXE` without that patch equals the CD's file.

## 5. Eye of the Beholder III — versions

| File | Facts |
|---|---|
| `INTERP.EXE` (160,629) | "AESOP/32 Runtime Host Interpreter V1.00 … Copyright 1992, 1993 Miles Design"; Watcom C/C++32 1993; DOS/4GW LE executable; identical to `aesop/runtime/INTERP.EXE` |
| `AESOP.EXE` (52,857) | Borland C++ 1993 launcher built from `AESOP.C` (1996‑02‑18 in runtime.zip) |
| `EYE.RES` (6,845,522) | AESOP resource file, header string `AESOP/16 V1.00`, created 1993‑04‑13, modified 1993‑07‑06 (DOS times in the header); retail data **converted for AESOP/32 by DAESOP 0.85** (bitmaps and fonts converted GIL→VFX, `menu` handler patched, resource 3 replaced), originals still embedded; plus a **one-byte copy-protection crack** (`NOT`→`SETB` at file offset 0x3FE064, `10-aesop.md` §4.3) |
| `CINE.EXE` | Borland C++ (1991 RTL), cut-scene player for `INTRO/LICH/DARK/FINALE.GFF` (Miles `GFFI` containers) via `XVA.DRV`; contains "Mel Version 1.8.5, 03/08/93" (SSI MEL sound system); launched by the AESOP VM, re-executes `aesop.exe` when done |
| `CHARGEN\CHGEN.EXE` | Borland C++ 1991, VROOMM overlays (3 overlay segments), EOB2-derived; writes `CHARGEN\CREATE.SAV`, which `EYE.RES` scripts read; re-executes `aesop.exe` |
| `CHARCOPY.EXE`, `SOUND.EXE` | both **LZEXE 0.91-packed** Borland C++ programs: EOB2 → EOB3 party transfer (`TRANSFER.SAV`), SSI sound installer (`SOUND.CFG`) |
| `SBLASTER.COM`, `XVA.DRV`, `*.ADV`, `STDPATCH.AD`, `A32*.DLL`, `MCGA.DLL` | DIGPAK SB driver, CINE video driver, Miles AIL 2.x real-mode drivers + AdLib timbres, AIL/32 drivers, VFX MCGA driver — details in `50-eob3.md` |
| `__support\save\…` | GOG-provided sample saves (SAVEGAME.DIR, LVLnn, ITEMS) |

`SOUND.CFG` is the only engine-side file that differs from runtime.zip (it is a per-install configuration).

**Retail floppies (added 2026-11-28).** `_references/eob3/dos/disk images/eye-of-the-beholder-3.zip` holds four
inner ZIPs, one per disk: `INSTALL.EXE`, `INSTALL.NFO`, `DEARJ.EXE` and the ARJ volumes `DATA1`–`DATA4.ARJ` (one
multi-volume archive for the game's folder), `DATA5.ARJ` (`SAVEGAME`) and `DATA6.ARJ` (`CHARGEN`), dated
1993-04-14. This is **release 1.0**, older than the 1.1/706 data in GOG's file:

| File | Retail 1.0 floppies |
|---|---|
| `AESOP.EXE` (142,704) | the **retail AESOP/16 interpreter** (16-bit; no DOS4GW, no `A32*.DLL`), 1993-04-14 |
| `EYE.RES` (4,405,066) | `AESOP/16 V1.00`, created 1993-04-13 19:08:00, modified 1993-04-14 17:22:14; MD5 `4bd198ae83032d6140fb6e43b0ead1bd` |
| `CINE.EXE`, the four `.GFF`, `XVA.DRV`, `*.ADV`, `STDPATCH.AD`, `SBLASTER.COM`, `SOUND.CFG`, `CHARCOPY.DAT`, `CHARGEN\` data files | byte-identical to GOG's |
| `CHARCOPY.EXE`, `SOUND.EXE`, `EYE.BAT` | different builds or sizes from GOG's |
| `CHARGEN\CHGEN.EXE`, `CHARGEN\CREATE.SAV`, `SAVEGAME\*.BIN/.TMP` | same sizes as GOG's, different contents (not yet looked at) |

7-Zip unpacks the ARJ volumes. A file that continues across volumes comes out of the later volume with zeros in
place of the earlier part, so `EYE.RES`, `DARK.GFF` and `LICH.GFF` are put together from both parts. What the
comparison with the reconstructed 1.1 file shows is in `10-aesop.md` §4.3.

## 6. Consequences for the project

1. Use **GOG EOB1 v1.7** with the pristine `EOB.EXE` from `EYE.PAK` as the byte-exact rebuild target (the cracked GOG EXE is
   a one-byte delta; the rebuild should be able to produce both).
2. Use **GOG EOB2 v1.1 (en‑US)** as the primary target; keep v1.0 (floppy) and the de/es builds as secondary targets
   (they share the engine; a "version table" approach like ScummVM's per-version offsets is advisable).
3. Use **GOG EOB3** (= runtime.zip AESOP/32 binaries + DAESOP-converted `EYE.RES`) as the EOB3 target. The engine source
   exists, so EOB3 is a *rebuild/port* problem rather than a *disassembly* problem — except for binary-only libraries (VFX,
   AIL) and the Borland helper programs (`CINE`, `CHGEN`, `CHARCOPY`, `SOUND`) — see `10-aesop.md`, `50-eob3.md`. Optionally
   reconstruct the retail 1993 `EYE.RES` from the superseded resources embedded in the GOG file (useful if a retail
   AESOP/16 interpreter is ever obtained as a second oracle).
4. The Unofficial Patch is a useful **catalogue of known bugs**; its changes should become optional "fix" switches, not the baseline.

## 7. The compilation CD (added 2026-11-28)

The owner's physical CD *Eye of the Beholder / Eye of the Beholder II / Eye of the Beholder III* (SSI, 1995; volume label
`EYE`, serial `BE27-7088`) was imaged to `_references/eob-trilogy-cd/EYE.iso` (32,280,576 bytes, 15,762 sectors; MD5
`b531c3c75f782e983d6731f730b24348`, SHA-1 `0e1ba1e9c98740222339ef4ee95e6819b782870b`). Root: `INSTALL.EXE` (1994-12-06),
`INSTALL.FIL` (installer script, "Version 1.0"), `INSTALL.TXT`, the archives `EYE.PAK`, `DARKMOON.PAK`, `EOB3.PAK`,
`SAVEGAME.PAK`, `CHARGEN.PAK` (the `EYE.PAK` format, `tools/gamedir.py` `eyepak_members`, CRCs pass) and the folders
`EYE`, `DARKMOON`, `EOB3` (with `SAVEGAME`, `CHARGEN`), which hold exactly the archives' members (plus a copy of the archive).
The installer unpacks them to `C:\EYE`, `C:\DARKMOON`, `C:\EOB3`. Files dated 1995-08-18.

| Game | On the CD | Compared |
|---|---|---|
| EOB1 | v1.7 CD, 17 files | **identical** to the pristine `eob1-1.7-cd` (GOG's `EYE.PAK` members; `EYE.PAK` MD5 `9a4933c3…`) |
| EOB2 | English **v1.1**, 233 files | 229 identical to GOG en; `START.EXE` pristine (one byte, §4); `CREDITS.TXT` line endings only; CD has `EOBDATA0.SAV`, `LEVELS.TMP`; GOG adds `MEZZ.DAT`, `READ.ME` |
| EOB3 | retail **1.1/706 on AESOP/16**: `AESOP.EXE` (142,704, = the 1.0 floppies' interpreter), `EYE.RES` 4,405,354 | `EYE.RES` **byte-identical to the reconstruction** (MD5 `cb92a414ebff1769e64e4e6b674d65fe`, `10-aesop.md` §4.3); `CINE.EXE`, `.GFF`, drivers, `CHARGEN\`, `SAVEGAME\`, `CHARCOPY.EXE`, `SOUND.EXE` identical to GOG's; `EYE.BAT` is `aesop eye start` |

So GOG's EOB1 and EOB2 English are this CD's games plus a one-byte crack each, and GOG's EOB3 is this CD's 1.1 with
DAESOP's conversion, the `camp` crack and the AESOP/32 runtime. **The port plays all three from the CD** (2026-11-28):
its detection knows the CD's EOB2 (`eob2-1.1-cd-en`, the same pictures as GOG's after 3,000 and 12,000 ticks) and
EOB3 (`eob3-1.1-cd`, read as GOG's by `src/aesop/res16.c`, `10-aesop.md` §4.3a); the EOB3 1.0 floppies are known
but not supported.
