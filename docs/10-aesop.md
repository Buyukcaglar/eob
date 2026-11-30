# 10 — AESOP engine (Eye of the Beholder III): sources, formats, VM, port plan

Conventions: paths are relative to `C:\Projects\eob\_extracted\` unless noted (`aesop/runtime/RT.ASM:2194` = file:line).
File offsets are decimal unless written `0x…`. DOS file/resource timestamps are the original machines' local time (no zone).
"(inferred)" marks conclusions not directly proven by a file, line or offset. The archives come from
`_references/aesop/*.zip`; the game data from the GOG installer extracted to `eob3/gog/`.

## Executive summary

1. **AESOP** ("Extensible State-Object Processor", John Miles / Miles Design, 1992–93) = resource compiler **ARC** + bytecode **VM** (`RT.ASM`) + C "code resources". EOB3's whole game logic is **376 SOP classes (195 KB bytecode, 1,154 message handlers)** in `EYE.RES`; C provides only **133 native functions**.
2. We hold the **complete 1993 AESOP/32 runtime source**, and its objects are the real thing: **all 15 runtime `.OBJ` files are byte-identical (fixup-masked) to code in GOG `INTERP.EXE`**. Missing for a relink: `INTERP.OBJ`, `MOD32/MODSND32.OBJ` (sources exist), the 1993 386FX libs (VFX, AIL/32, DLL loader) and the Watcom C 9.x runtime. SSI apparently never shipped AESOP/32: retail EOB3 and Dungeon Hack ran on modified **AESOP/16** builds, whose interpreter we do not have, so **GOG EOB3 runs Miles' unreleased 1993 engine** (Vogons t=20601, §1).
3. We hold the **complete compiler toolchain source** (ARC V1.02: SOPCOMP, RSCOMP, MAPCOMP, PALCOMP, LEXAN, PREPROC…): its 11 `.OBJ` match `ARC.EXE` 100 %. `DOC/MANUAL.DOC` (WordPerfect 5.1, 1993) and `DOC/AESOP.doc` (identical text, Word 97 re-save 1998) are the full AESOP/32 Language Reference v2.00 (grammar, natives, RES, bytecode, thunks, build).
4. **GOG `EYE.RES` = EOB3 Release 1.1/706 (6-Jul-1993) AESOP/16 data, converted by DAESOP 0.85 (append-only)**: 312 bitmaps + 3 fonts GIL→VFX, `menu` bytecode patched (16-bit pointer test), native table (CRFD) swapped for the AESOP/32 one. The **317 superseded originals (2.4 MB) are still inside**: repointing them and cutting the tail gives a gap-free 4,405,354-byte AESOP/16 file (`eob3_res_parse.py --reconstruct`). The only other change found is a **one-byte copy-protection crack** in class `camp` (§4.3).
5. VM: **88 opcodes 0x00–0x57**, 4-byte stack cells with the top cell as accumulator, `THIS` at `fptr-2`, natives called cdecl `(argcnt, args…)`; objects = 2,048-slot list, classes with single inheritance (≤16), messages dispatched through per-class sorted "thunks"; 30 Hz `SYS_TIMER`, 128-event queue, 768 notification requests.
6. Native binding is by name: a SOP import `C:name` → CRFD offset → `code_resources[]` in `EYE.H`, one header compiled by both ARC and the C compiler. AESOP/16 and /32 tables differ only by `aprint` (index 83).
7. Saves = `0x1A` + per slot `{u16 slot, u32 class-ordinal, u16 size}` + raw statics. The GOG saves parse exactly. Byte-compatible saves need the original `EYE.RES` ordinals and instance layouts, so the port must run the original bytecode.
8. Main porting hazards: SOP values carry **raw 32-bit pointers/handles** (`LEAA/LESA/LEXA/LECA/RCRS/SOLE`, `load_string`, string-vs-resource tests: the DAESOP `menu` fix exists because of this), a **moving resource cache**, and DOS-only I/O (BIOS keyboard buffer, INT 33h, mode 13h, AIL/VFX DLL drivers, `launch` by exit code 127).
9. **License verdict:** Miles states that he owns the AESOP package (**compiler + documentation**) and that it can be considered **public domain**; he left the **runtime** out because it mixes in code owned by SSI's successors (Vogons t=20601, digest `11-aesop-vogons-thread.md` §4). `runtime.zip` was posted later "from John Miles" **without any licence statement**, so the runtime is of **unclear provenance**, the SSI-specific parts (`EYE.C/EYE.H`, `XFER`) most of all. Game data, SOP game code, the 386FX VFX/AIL libraries, DOS/4GW, the Watcom runtime and Ratcliff's mixer are **not** covered. Thirdeye (GPLv3) is prior art. Since the project is GPLv3 (decided 2026-11-03), it can also donate code, except parts derived from the SSI-specific runtime code.
10. **Recommendation:** port, don't disassemble. Write a C VM with a 32-bit virtual address arena and handle tables, plus SDL backends, and run the **unmodified `EYE.RES`** (retail or GOG). Specify it from the public-domain manual and use the runtime source as a reference, not as code to copy. A verified relink of `INTERP.EXE` is feasible only with Watcom 9.x and the 1993 386FX code carved from `INTERP.EXE`; build it as a test oracle, not the product.

---

## 1. The archives: purpose and provenance

| Archive → folder | Content (key files) | Dates | Purpose / author |
|---|---|---|---|
| `aesop32.zip` → `aesop/aesop32/DEV`, `DOC` | ARC sources `ARC.C RSCOMP.C SOPCOMP.C MAPCOMP.C PALCOMP.C LEXAN.C PREPROC.C DICT.C RESFILE.C RESOURCE.C SYSTEM.C` + `.OBJ` + `ARC.EXE` (86,202 B), `WMAKE.EXE`, `MSMAKE.EXE`, `COMPILER.MAK`, `LINK.DIR`, sample `AMAZE.SOP`; `DOC/MANUAL.DOC`, `DOC/AESOP.doc` | sources 1992-06…1993-09-13; MANUAL 1993-11-13; AESOP.doc 1998-06-05 | AESOP/32 development kit: compiler + manual (John Miles) |
| `runtime.zip` → `aesop/runtime` | VM `RT.ASM`; `INTERP.C RTRES.C RTLINK.C RTOBJECT.C RTCODE.C RTSYSTEM.C EVENT.C INTRFACE.C GRAPHICS.C GIL2VFX.C(+A.ASM) MOUSE.C SOUND32.C EYE.C`; headers incl. `NAMES.H SHARED.H EYE.H`; all `.OBJ`; `INTERP.EXE` (160,629 B), `AESOP.EXE` (+`AESOP.C`, 1996), `BSHAPE.*`, `DOS4GW.EXE`, `A32*.DLL`, `MCGA.DLL`, `*.ADV`, **`XFER.OBJ` (no source)**, `QUICK.SAV`=`TRANSFER.SAV`, `PROJECT.MAK`, `BUILD12/144.BAT`, `DELTAS.TXT` | 1993-09…10-19; launcher 1996-02-18 | the EOB3 "Release 2.0/1025" 32-bit engine tree (`D:\AESOP32\DEV\EYE`, per `XFER.OBJ` debug paths and `BUILD144.BAT:6`); posted on Vogons "from John Miles" after the compiler package, no licence text (thread post 1) |
| `sound.zip` → `aesop/sound` | `SOUND32.C`, `SOUND.H` (byte-identical to runtime copies), `MODSND32.C/H`, `MOD32.ASM/H` | 1993-09/10 | 4-channel digital mixer, John W. Ratcliff 1992, adapted to AIL/32 by Miles 14-Sep-93 (`MODSND32.C:1-10`) |
| `AESOP_INTERPRETER_BUILD_2a.zip` → `…/arun` | Open Watcom 1.5 project (`arun.wpj/.mk/.lk1/.map`), modified runtime sources, `asm/RT.ASM` (identical to 1993), binary `vfx/VFX.OBJ VFXA.OBJ DLLLOAD.OBJ` (VFX **1.15**, 1998-01-06, built from `P:\LIBS\PUBLIC\WINVFX\RELEASE.100\VFX_115`), `ail/AIL32.OBJ` (1993-11-18), `xfer/XFER.OBJ` (identical), `arun.exe` | 2007-01 | community rebuild, banner "experimental build by LUM: 070106" (`arun/src/RTMSG.H`) |
| `DAESOP_0_85.zip` | decompiler/converter source (`daesop.c dasm.c dvar.c damap.c convert.c dict.c …`), `daesop.exe`, `SAMPLE.RES` (AESOP/32 sample, 14,279 B) | 2007-01-22 | Mirek Luza, public domain (`readme.txt:1-3`) |
| `ADDITIONAL_DH_RUNTIME_FUNCTIONS5.ZIP` | text: 45 natives Dungeon Hack needs that the EOB3 runtime lacks | — | community notes (§17) |
| `readme.txt` | only the URL of the Vogons thread <https://www.vogons.org/viewtopic.php?t=20601> (27 posts, 2009-01-22 → 2011-02-10; digest: [`11-aesop-vogons-thread.md`](11-aesop-vogons-thread.md)) | 2017-05-13 (download) | — |

Release history inside the tree (`aesop/runtime/DELTAS.TXT`): **1.1/628** (28-Jun-1993), **1.1/706** (06-Jul-1993: title from
`menu11.bmp`), **2.0/1025** (25-Oct-1993: "AESOP interpreter converted to 32-bit protected mode"). It also says SSI's
`CHARCOPY.EXE` was updated and that **`WWLIB.LIB` was patched for `CHGEN.EXE`**, so the character generator is built on Westwood's library.
The 32-bit port was done with **John Lemberger** (`PROJECT.MAK:5` "1-Sep-93 John Lemberger"; `;jrl` edits in `RT.ASM:962,1228-1276`;
co-author of `GIL2VFXA.ASM`, `BSHAPE*`).

**Engine history** (Vogons t=20601, posts 0–2; details in [`11-aesop-vogons-thread.md`](11-aesop-vogons-thread.md), not repeated here):
retail EOB3 and Dungeon Hack both ran on **AESOP/16**, each a modified build (16-bit, Borland C++ 3.1 per the manual's 1.x build appendix,
SSI's XVA mode-X GIL per a manual footnote). **AESOP/32** (Watcom + DOS/4GW, 386FX VFX + AIL/32) is Miles' 32-bit rework, meant as an EOB3
patch against the slowdowns, which SSI apparently **never shipped**. That fits our sources: no 2.0/1025 `EYE.RES` exists in any of them (§4.1),
and GOG's data is 1.1/706. GOG ships the `runtime.zip` binaries
(byte-identical `INTERP.EXE`, §14), so GOG EOB3 runs this unreleased engine on DAESOP-converted 1.1/706 data. **The retail AESOP/16
interpreter is not in our references**; what we have of AESOP/16 is its data (§4.3), its native table (CRFD, §4.2) and the manual's 1.x build
appendix (`aesop_doc_AESOP.txt:6303-6356`).

### 1.1 License / provenance verdict

| Item | Owner (evidence) | Status for our use |
|---|---|---|
| ARC toolchain (`aesop32/DEV`: `ARC.C`, `SOPCOMP.C`, `RSCOMP.C` …) | headers: "Author: John Miles … Copyright (C) 1992/1993 Miles Design, Inc." | **Public domain by the author's statement**: Miles says he owns the copyright to the AESOP package (compiler and documentation) and that it "can be considered public-domain" (Vogons t=20601, post 5 quoting the deleted original thread; digest §4). Consistent with DAESOP's `readme.txt:23` and the Thirdeye page. **Usable; keep the attribution.** |
| Runtime (`RT.ASM`, `INTERP.C`, `RT*.C`, `EVENT/INTRFACE/GRAPHICS/GIL2VFX/MOUSE/SOUND32.C`, `BSHAPE`, `AESOP.C`) | same Miles Design headers (`RT.ASM:1-20`, `GRAPHICS.C`); `;jrl` = John Lemberger | **Unclear provenance.** Miles excluded the runtime interpreter from the public-domain package because separating his code from code owned by SSI's corporate heirs was too much work (same post). `runtime.zip` was posted later, credited to Miles, with **no licence statement** (digest §4). Use it as a reference; for anything distributed, re-implement from the public-domain manual (which documents the VM, natives, RES, thunks and saves) rather than copy (inferred, conservative). |
| Manual (`MANUAL.DOC`, `AESOP.doc`) | © 1992-93 John Miles & Miles Design; EOB3 excerpts © SSI & TSR (`aesop_doc_AESOP.txt` title page) | public domain as "documentation" of the AESOP package (same statement), which supersedes the 1993 licensee-only copying notice. The EOB3 excerpts inside it (`EYE.SCR`, `STARTUP.SOP`, `ENTITIES.SOP`) remain SSI material. |
| `EYE.H/NAMES.H/SHARED.H/EYE.C` (EOB3-specific runtime) | Miles Design headers, written for SSI's Eye III | the part Miles says is entangled with SSI-owned code; plausibly work-for-hire (inferred). **Re-implement, never copy.** |
| `XFER.OBJ` (EOB2→EOB3 transfer; `D:\AESOP32\DEV\EYE\xfer.c`) | game-specific, source withheld | treat as SSI-owned; re-implement (2.4 KB, trivial). |
| `MODSND32.C`, `MOD32.ASM` (mixer) | John W. Ratcliff; manual footnote says it may not be used outside AESOP apps without a licence (`aesop_doc_AESOP.txt`, footnotes after line 6372) | **do not ship**; write a new mixer. |
| 386FX VFX / AIL/32 / DLL loader (`vfxa/vfx3d/dllload/ail32.obj`, `A32*.DLL`, `MCGA.DLL`, `*.ADV`) | Miles Design commercial libraries (later RAD Game Tools); binary only | **not covered**; replace. |
| `DOS4GW.EXE`, Watcom C runtime | Rational Systems / Watcom | not covered; irrelevant to a port. |
| `EYE.RES`, `*.GFF`, `CINE.EXE`, `CHARGEN\*`, `CHARCOPY.EXE`, all SOP game code | SSI (rights now with Hasbro/WotC) | **never redistribute**; the port must load the user's own copy. DAESOP's readme stresses the games were *not* released. |
| DAESOP 0.85 | Mirek Luza, "Public domain" (`readme.txt:3`) | free to reuse. |
| `arun` modifications (2007) | community ("LUM"), no licence text | reference only. |
| Thirdeye (github.com/psi29a/thirdeye, mindwerks.net) | GPL-3.0 (per GitHub/Open Hub), C++20/SDL3, v0.89.0 2026-07-13, EOB3 "playable", saves byte-compatible with DOS (web, not checked in code) | prior art and test oracle. The project is GPLv3 (decided 2026-11-03), so **code reuse is allowed** with its notices kept, except parts derived from the SSI-specific runtime code (`EYE.C`, `XFER`), which inherit that code's unclear provenance. |

---

## 2. Architecture at a glance

```
AESOP.EXE (Borland 16-bit stub, AESOP.C)  --spawn-->  DOS4GW.EXE INTERP.EXE eye start
  | rtn==127: exec s.prg (CINE.EXE, CHARGEN\CHGEN.EXE…) whose name INTERP wrote via far ptr at 0000:04FA
INTERP.EXE (Watcom C 32-bit, DOS/4GW LE)
  INTERP.C   main: RES cache (600–800 KB), object list, events, RT_init, create_program(bootstrap=2000,"start")
  RTRES.C    resource cache: handles, LRU, discard/compaction, dictionaries (RTD_*)
  RTLINK.C   thunk construction (inheritance, message vectors, import resolution)
  RTOBJECT.C object list, create/destroy, save/restore (context files)
  RT.ASM     bytecode interpreter RT_execute(index,msg,vector), 88 opcodes
  RTCODE.C   generic natives (strings, rnd, peek/poke, launch…)    EVENT.C  queue/notify/dispatch
  INTRFACE.C timer (AIL 60 Hz), BIOS keyboard, mouse regions        GRAPHICS.C windows/text/bitmaps
  GIL2VFX.C/A.ASM  SSI-GIL API emulated on 386FX VFX (MCGA.DLL)     MOUSE.C  VFX interrupt-driven pointer
  SOUND32.C  AIL/32 XMIDI + MODSND32/MOD32 PCM mixer                EYE.C    EOB3 natives (+ XFER.OBJ)
EYE.RES  all code (SOP bytecode), strings, maps, palettes, bitmaps, fonts, sounds, XMIDI
```

Main loop: `INTERP.C:96-170` builds the cache (`MIN_RES_SIZE 600000`, `MAX_RES_SIZE 800000`, `INTERP.C:76-80`), then
`create_program(1,bootstrap,"start")` (`INTERP.C:164`) and destroys it again when that call returns. So the whole game runs inside the
`create` handler of the SOP `start` program, which polls `peek_event/dispatch_event` itself (inferred from `INTERP.C:164-166`).

---

## 3. RES resource files

### 3.1 Container (same for AESOP/16 and AESOP/32)
Source of truth: writer `aesop32/DEV/RESFILE.H/.C`, reader `aesop/runtime/RTRES.H:43-110`, manual appendix (`aesop_doc_AESOP.txt:6098-6121`).

| Structure | Layout (little-endian) |
|---|---|
| file header @0 (36 B) | `char signature[16]` = `"AESOP/16 V1.00"`; `u32 file_size, lost_space, FOB` (first directory block), `create_time, modify_time` (DOS `date<<16|time`). ARC checks the signature (`RESFILE.C:96`); the runtime does not (`RTRES.C:623`). |
| ordinal directory block (644 B) | `u32 next; u8 flags[128]` (1=unused, 2=deleted); `u32 entry_offset[128]`; ordinal = block#·128 + slot |
| entry | `u32 timestamp, u32 attributes, u32 size` + data. Attributes `RTRES.H:16-27`: FIXED 0x1, DISCARDABLE 0x10, PRECIOUS 0x20 (moveable/temporary = 0), PLACEHOLDER 0x10000000; runtime-only: EVANESCENT 0x40, DISCARDED 0x100, FREE 0x200 |
| dictionary (resources 0–4, `*.IMPT`, `*.EXPT`) | `u16 hash_size; u32 chain_off[hash_size]`; chains of `{u16 len, tag\0, u16 len, def\0}` ending in `len=0`; hash = byte sum mod size (`RTD_lookup`, `RT.ASM:131`) |

Updates **append** a new entry and repoint the directory slot. Dead bytes count in `lost_space`, and ARC compacts when they pass `/c` (default 25 %;
ship with `/c0`, manual `aesop_doc_AESOP.txt:722-726`). DAESOP's `/r`, `/rh` and `/eob3conv` append the same way but never compact.

### 3.2 Special resources and naming
| Ord | Name | Content |
|---|---|---|
| 0 | ROED | resource name → ordinal (2,444 names in EYE.RES) |
| 1 | RDES | name → declaration (`file:<path>`, `palette:<lbm>,first,last`, `map:<lbm>,32,32,58,43,23,17`; for `*.sop` the compile attribute, e.g. `16`) |
| 2 | RDEP | name → dependency list (source file, headers, `..\arc.exe`) |
| 3 | CRFD | native function name → byte offset into `code_resources[]`; `send_message`/`pass_message` without definition (they are opcodes) |
| 4 | MSGD | message name → number (`create`=0, `destroy`=1, `restore`=2, `DEFS.H:27-29`; 407 messages, max 406) |

For each class `X`: resource `X` (bytecode), `X.IMPT` (imports: `C:<native>`, `B:/W:/L:<var>` → `"index,class-ordinal"`), `X.EXPT`
(exports: `N:OBJECT` = name, `N:PARENT`, `M:<msg>` → handler offset, `B/W/L:<var>` → `"offset[,array-size]"`). Strings are resources whose data starts with `S:`.

### 3.3 Payload formats seen in EYE.RES
| Kind | Format | Evidence |
|---|---|---|
| SOP code | `PRG_HDR {u16 static_size; u32 imports; u32 exports; u32 parent}` (14 B, packed), then handlers `MHDR {u16 auto_size}` + bytecode; tables live in code | `DEFS.H:50-62`; parser check: `exports` field = ordinal of `X.EXPT` for all 376 classes |
| map | 1,024 B = 32×32 cell bytes; ARC samples a DPaint IIe `.LBM` at `org + cell·n` (`map "file.lbm" {xsize,ysize,org_x,org_y,cell_x,cell_y}`) | `aesop32/DEV/MAPCOMP.C:97-200`; 14 maps |
| palette | `PAL_HDR {u16 ncolors; u16 RGB; u16 fade[11]}` + 6-bit RGB + 11 fade tables (0 %…100 %) → 3,610 B for 256 colours | `DEFS.H:82-88`, `PALCOMP.C`, manual `:6273` |
| bitmap (GOG, converted) | VFX shape table: `"1.10"`, `u32 count`, per shape `{u32 shape_off, u32 colors_off}`, shape = bounds + RLE runs | `DAESOP_0_85/convert.h:29-50`; EYE.RES ord 19 |
| bitmap (original AESOP/16) | SSI GIL format (e.g. Portrait 0 = 927 B vs 824 B converted) | orphans list (§4.3) |
| font | VFX font (`"2."` header, 128 chars, height, offset table) after conversion; GIL font originally | `convert.h:52-75`; ords 183–185 |
| sound | raw unsigned 8-bit mono PCM, **8 kHz** (`AILbuf.sample_rate = 131`, `MODSND32.C:159`) | 117 `.SND` |
| music | XMIDI `FORM XDIR … CAT XMID`; `play_sequence` takes Roland, AdLib and PC-speaker variants | 66 `.XMI` |

---

## 4. EYE.RES (GOG) — index, conversion history, recoverable originals

Full index: `docs/data/eob3_eye_res_index.tsv`, produced by `docs/data/eob3_res_parse.py` (stdlib only;
`python -I eob3_res_parse.py EYE.RES out.tsv [--dump-dicts DIR] [--orphans out.tsv] [--reconstruct OUT.RES [--restore-cp]]`).

Header: signature `AESOP/16 V1.00`, `file_size` 6,845,522 (= actual), `lost_space` 0, FOB 36, created 1993-04-13 19:08:00,
modified **1993-07-06 15:11:52** (= Release 1.1/706). 20 directory blocks = 2,560 slots, **2,449 used**.

| Type | Count | Bytes | Type | Count | Bytes |
|---|---:|---:|---|---:|---:|
| string (`S:`) | 749 | 47,998 | sound (`.SND`) | 117 | 1,422,382 |
| SOP code | 376 | 195,469 | music (`.XMI`) | 66 | 39,316 |
| import dict | 376 | 35,959 | palette | 55 | 48,694 |
| export dict | 376 | 39,529 | map (32×32) | 14 | 14,336 |
| bitmap (`.BMP`→VFX) | 312 | 2,414,621 | font (`.FNT`) | 3 | 15,602 |
| special 0–4 | 5 | 129,436 | **unreferenced bytes** | 5 ranges | 2,399,876 |

29 SOP source files are recorded in RDES/RDEP: `camp dialog dungeon entities features frstrail ghqrtr graveyrd items kernel magelvl1-4 magic
mainmenu mauslvl1-2 npc pc startup tables templvl1-4 tmplqrtr utils xfer` (`.sop`). Their headers were `shared.h names.h sound.h`
(in `runtime/`) plus `magic.h dngpanel.h` (missing). Levels (ords 5–18): Mausoleum 1–2, Graveyard, Forest Trail, Guild Hall Quarter,
Mages' Guild 1–4, Temple Quarter, Temple of Lathander 1–4 (`NUM_LEVELS 14`, `SHARED.H:123`).

### 4.1 Which layout? — AESOP/16 container, mixed payloads
The container is the only RES layout that exists (both runtimes read it). The payloads are **AESOP/16 v1.1** (code, strings, maps, palettes,
SFX, XMIDI), except for the converted pieces below. The 2.0/1025 `EYE.RES` (ARC-built with BSHAPE shapes) is **not** in any of our sources.

### 4.2 The DAESOP conversion (proved)
* Recipe (`DAESOP_0_85/eobcnv.bat`): `daesop /eob3conv eye.res eye1.res`, then `daesop /xh sample.res 3 3h.bin` and
  `daesop /rh eye1.res 3 3h.bin eye2.res` (copy resource 3 of `SAMPLE.RES` with its entry header into the converted file); rename the result to `EYE.RES`.
  `/eob3conv` (`daesop.c:1666-1779`) copies the input verbatim (`copyFile`, `utils.c:127-158`), patches `menu` (`convert.c:1401-1477`),
  then converts every bitmap and font. Every change goes through `replaceResourceInOpenedFile` (`convert.c:258-355`): it appends an entry
  (the old entry header with only `data_size` changed, or the supplied header for `/rh`), rewrites the 36-byte file header with the new
  `file_size` (nothing else; `lost_space` stays 0) and rewrites the directory block holding the slot. Nothing is overwritten in place.
* The original file ended at **4,405,354**. Everything after it is 317 appended entries: `menu` (ord 1374) first, then bitmaps/fonts in
  ascending ordinal order (19…333), then CRFD (ord 3) last at 6,840,515. That matches the recipe above (`DAESOP_0_85/readme.txt:127-147`).
* The new CRFD (4,995 B, MD5 `0b4ae1a16279bd3f06e97f7b338f5b25`, timestamp 2006-09-27 16:03:52) is byte-identical to `SAMPLE.RES` ord 3,
  header included. The other 316 replacements keep their 1993 timestamps and attributes.
* **The `menu` patch** (handler `show` at code 0x200): at 0x344 the original `LNGC 0xFF000000; BAND; BRF 0x365` became
  `LNGC 0x0000FFFF; GT; BRF 0x365`. The test "is `titles[i]` a far pointer (non-zero selector byte) rather than a resource number?" became
  "is it > 0xFFFF?". This is the 16-bit pointer-shape dependency DAESOP describes (`readme.txt:8,86`). Original copy at file offset 4,143,300.
* **CRFD AESOP/16 vs /32:** the orphaned 1993 CRFD (offset 0x1BA43, 134 entries) equals the new one except that `aprint` is inserted at offset 332
  (index 83). Every later index moves by +1. So an AESOP/16 `EYE.RES` cannot run on the AESOP/32 interpreter without the swap.

### 4.3 Reconstructing the retail AESOP/16 `EYE.RES` (assessment: feasible, done, self-consistent)
`docs/data/eob3_eye_res_orphans.tsv` lists the 317 unreferenced records (2,396,072 data bytes). Each is paired with the ordinal
that replaced it: same timestamp, stored in the appended tail; the original CRFD at 0x1BA43 (a 134-entry dictionary whose header was replaced too)
is paired with ordinal 3 by elimination.

`python -I eob3_res_parse.py EYE.RES --reconstruct OUT.RES [--restore-cp]` undoes the conversion: it points the 317 slots back at the
orphans, cuts the file at the start of the tail and sets `file_size`. Result of the built-in check on GOG `EYE.RES`:

| Check | Result |
|---|---|
| appended tail = exactly the 317 repointed ordinals; all 20 directory blocks below the cut | yes |
| cut / `file_size` | 4,405,354 |
| coverage of the result by header + directory blocks + 2,449 entries | **0 gaps, 0 overlaps**, 0 unreferenced bytes |
| header | `AESOP/16 V1.00`, `lost_space` 0, created 1993-04-13 19:08:00, modified 1993-07-06 15:11:52 (unchanged by DAESOP) |
| payloads | CRFD 134 entries without `aprint`; 312 bitmaps without the VFX `"1.10"` header (2,375,138 B); 3 fonts without the `"2."` header (14,810 B); `menu` with the original `LNGC 0xFF000000; BAND` test |
| MD5 / SHA-1 of the result | `2199a89250f92c3b16321b971d50e01f` / `73c0b858ab89aefc3a1c31152880a20d54cb9d73` |

An ARC-built file shipped with `/c0` is contiguous, so a gap-free, overlap-free result is what an untouched 1993 file looks like. The
structure is therefore proved. What the orphans **cannot** reveal is an in-place edit made to a resource DAESOP did not replace. One such edit exists:

**Copy-protection crack (settles `50-eob3.md` §4 and its open question 2).** The game has a single check (thread post 8; our scan finds one sender of
message 313 and one use of the prompt string). In `init events` the Forest Trail level program `frstrail` registers
`notify(this, 374, EV_PARTY_ENTER_SQUARE, 3 YX 6)` (event 59, `NAMES.H:79`; square y=3, x=6). The handler of message 374 `copy protect trigger`
runs once (it sets the saved static `copy_protect`) and sends message 313 `copy protection dialog` to object 2002 (`camp`). The handler
(`camp` code 0x3C2E) gives three attempts. Each picks one of 24 `{page, line, word, answer-string}` rows (`rnd(0,23)`, table at `camp` code
offset 966, pages 5–73), prints string 597 `cp prompt` (asks for a word from the rule book by page, line and word number), reads the answer
through `outtake input` and calls `string_compare` (= `stricmp`, 0 when equal, `RTCODE.C:147-151`). After three failures it sends `shutdown`.
In GOG's file the test after the compare is **`SETB` (0x07) at `camp` code 0x3D23 = file offset 4,186,212 (0x3FE064)**. That inverts it:
**any wrong answer passes, and the correct word is rejected.** Evidence that this is a patch, not compiler output: SOPCOMP emits `SETB` only
at the join point of a `||`/`&&` short circuit, right where it fixes up the branches (`SOPCOMP.C:1793-1853`). Of the 423 `SETB`s in all
376 classes, 422 are such branch targets, and this is the only one that is not. The other equality test on
`string_compare` in `camp` (code 0x19E0) is followed by `NOT`. The original byte was therefore `NOT` (0x06) (inferred, strong). This fits
the thread: a 2010 player of a DAESOP conversion still met the check and needed a third-party fix (digest §2, post 8). DAESOP does not touch
`camp`, so GOG's file carries an extra one-byte patch of unknown origin. `--restore-cp` reverts it; MD5 / SHA-1 of the result:
`cb92a414ebff1769e64e4e6b674d65fe` / `ef1a8e882c07fe20edf1c279cfab64745506b16c`. That is **our best estimate of the retail 1.1/706 `EYE.RES`**;
compare it with a retail install when one turns up (§18).

**Checked against the retail 1.0 floppies (2026-11-28; `01-sources-and-versions.md` §5).** The floppies hold release 1.0
(`EYE.RES` modified 1993-04-14, 4,405,066 bytes), not 1.1/706, so a byte-equal match was not possible. Resource by resource,
against the reconstruction (`--restore-cp`): the same 20 directory blocks and 2,449 ordinals. **1,869 resources have the
same contents and attributes** and differ only in their timestamps (1.0 has 1993-04-13 for all; 1.1's ARC run re-stamped them).
**12 differ in content**, all explained by a 1.0→1.1 update: the dictionaries ROED, RDES, RDEP and CRFD; `Menu shapes`
(8 bytes); the string `new level`; the classes `PC` (and `PC.EXPT`), `wall of force` (with its `.IMPT`/`.EXPT`) and
`niches`; and one string new in 1.1, ordinal 2448 `no spell items in niches` (a fix that stops spell items being put in
niches). The 312 GIL bitmaps and 3 fonts taken back from the orphans are among the identical resources (except
`Menu shapes`). So the reconstruction holds up wherever 1.0 and 1.1 should agree.
**The copy-protection byte is now confirmed:** retail 1.0's `camp` (same contents as the reconstruction's) has `NOT`
(0x06) at code offset 0x3D23 (`21 02 06 01 2A 3D`), where GOG has `SETB` (0x07). The value `--restore-cp` writes is
correct. **Byte-exact (2026-11-28):** the compilation CD's retail 1.1 `EYE.RES` equals the reconstruction, MD5 `cb92a414…`, 0 bytes
different (`01-sources-and-versions.md` §7).

Uses: original GIL bitmaps and fonts plus the AESOP/16 native table, to support retail (non-GOG) installs and to test that the port accepts
both data generations. Never ship the output; it is SSI data.

### 4.3a The port reads the retail 1.1 file (2026-11-28)

The port plays the retail 1.1 install of the compilation CD (`01-sources-and-versions.md` §7) as it plays GOG's.
`src/aesop/res16.c` does at load time what DAESOP 0.85 did to make GOG's file, and `res_open` (`vm.c`) hands the
results to everything that reads resources:

| Step | Rule | Check |
|---|---|---|
| bitmaps | RDEP's entries ending `.BMP`/`.SHP` (312) whose bytes are GIL's (u32 size = the resource's, no `1.10`) become VFX shapes, token for token as DAESOP writes them (string and run tokens split into 63s above 127, skips into 127s above 255) | all 312 equal to GOG's file's |
| fonts | RDEP's `.FNT` entries (3) in GIL's form (u16 characters, u16 height, 4 zero bytes, offsets at 0x108) become VFX fonts (`2.`, u32 counts, u32 offsets) | all 3 equal |
| `menu` | DAESOP's four bytes at 0x345, 0x346, 0x348, 0x349 (`00 00 FF 0F` → `FF FF 00 1A`), when they are the originals | equal to GOG's |
| `camp` | GOG's crack, `NOT` → `SETB` at 0x3D23 (§4.3), so that both installs behave alike | equal to GOG's |
| natives | resolved by name (4 × the index in `native_names`), not by the CRFD's offsets: GOG's CRFD gives exactly those; the retail CRFD lacks `aprint` and numbers the 51 natives after it 4 lower | GOG unchanged |

A file already converted needs none of it (each step looks for the original bytes), so GOG's file is read as before.
The launcher's EOB3 cover converts its two bitmaps the same way (`src/frontend/covers.c`). Checked 2026-11-28: the
9 AESOP replays pass on the retail file (`EOB3_RES=<retail EYE.RES> python -I tools/aesop/check.py --suite`), with the
same traces as on GOG's; `tools/aesop/hostrun.py eob3-quickstart` gives the same three screens from both; the
launcher draws the same cover. Detection (`src/frontend/hashes.inc`) knows the CD's 1.1 as playable and the 1.0
floppies as not supported (12 resources differ from 1.1, §4.3; no replay covers them).

---

## 5. SOP language and toolchain

**Language** (manual §Language Notes, `aesop_doc_AESOP.txt:139-666`): C-like syntax. Classes are declared with `class`/`object "name"` and
inherit with `member`. Handlers are `message "name"[, params] {…}`, local subroutines are `procedure` (no parameters), and there are `case`
lists, `loop`, `break(n)`/`continue(n)` and `^^` (exponent). Types: `byte` (signed 8), `word` (signed 16), `long` (signed 32), multi-dimensional
arrays, `table` (constant arrays in code), `public`/`private` statics, `extern` access to another object's public
variables through a handle, `this`, `string "…"` (literal, not a resource name), and `trigger` (emits BRK → INT 3, `RT.ASM:2184-2188`). Only
`public` variables are saved to text context files. Preprocessor: `#define/#ifdef/#include` plus `#depend`, `#verbose/#brief`; shared
headers use `#ifdef __AESOP__`.

**Resource script** (`.SCR`, grammar `aesop_doc_AESOP.txt:246-291`): `string`, `source "x.sop"`, `file`, `map`, `palette` declarations,
`attrib <type> <attrs>`, and `code_resources { … }`. `EYE.H` is **both** the C prototype file and the AESOP `code_resources` list: under
`__AESOP__`, `PROCDEF` is empty; in C it builds `FARPROC code_resources[]` (`EYE.H:24-28,206-242`). One table therefore defines both the CRFD
offsets and the C array.

| Tool | Source | Role |
|---|---|---|
| ARC V1.02 (12-Sep-93) | `ARC.C:7-45` | driver: options `/c /d /kp /n /o /v /sb /sv /w0-2 /x` (manual `:718-762`) |
| PREPROC, LEXAN, DICT | `PREPROC.C LEXAN.C DICT.C` | preprocessor, lexer, dictionaries |
| RSCOMP | `RSCOMP.C` | script compiler, ROED/RDES/RDEP/MSGD/CRFD upkeep (`RSCOMP.C:152-330,566`) |
| SOPCOMP | `SOPCOMP.C` (96 KB) | SOP → bytecode, IMPT/EXPT, `/v` disassembly |
| MAPCOMP / PALCOMP | `MAPCOMP.C PALCOMP.C` | `.LBM` → 32×32 map / palette + fade tables |
| RESFILE / RESOURCE / SYSTEM | | RES writer, generic resource handling, file utilities |
| BSHAPE (runtime/) | `BSHAPE.C`, `BSHAPEA.ASM` (Lemberger/Miles, 1.10 of 1-Sep-93) | PCX/LBM → VFX shape (2.0 art pipeline) |
| BMAKE, FMAKE, MAKER | **missing** | 1.x bitmap/font compilers (manual `:6340-6346`) |

Build: `COMPILER.MAK` uses `wcc386p -w9 -4r -j -ot`, `system x32r` (FlashTek X-32) and `x32fix`; header "Requires Watcom C 9.5".
**Rebuildability:** all 11 DEV `.OBJ` match `ARC.EXE` (100 % of fixup-free runs ≥10 B, §14). The toolchain is complete; a modern C
rebuild of ARC needs X-32/DOS calls (`SYSTEM.C`) replaced, which is small (inferred). There is no game script (`EYE.SCR`), only an abridged
listing in the manual (`aesop_doc_AESOP.txt:3744-5574`), and no `.sop` game source except manual excerpts `STARTUP.SOP` and `ENTITIES.SOP`.

---

## 6. Bytecode and VM (`aesop/runtime/RT.ASM`, 2,294 lines)

Full opcode list with operand encodings and usage counts: `docs/data/eob3_aesop_opcodes.tsv` (dispatch table `op_dispatch`, `RT.ASM:2194`).
Families (operands little-endian, after the opcode byte):

| Opcodes (hex) | Operand | Semantics |
|---|---|---|
| 00 BRT, 01 BRF, 02 BRA, 24 JSR | u16 code offset | branch on top-cell ≠0 / =0 (32-bit test, `RT.ASM:568`); JSR calls a `procedure` (new frame, `RT.ASM:1142`) |
| 03 CASE | u16 n, n×{i32 value, u16 target}, u16 default | 32-bit compare (`RT.ASM:587`) |
| 04 PUSH, 05 DUP | — | PUSH opens a new zeroed top cell; DUP copies it |
| 06–1C NOT SETB NEG ADD SUB MUL DIV MOD EXP BAND BOR XOR BNOT SHL SHR LT LE EQ NE GE GT INC DEC | — | unary ops (NOT, SETB = "top ≠ 0 → 1", NEG, BNOT, INC, DEC) work on the top cell in place (`RT.ASM:647`); binary ops pop the top (right operand) and combine it into the cell below (`ADD`: `RT.ASM:669`). SOPCOMP emits SETB only as the join point of `||`/`&&` (`SOPCOMP.C:1816,1851`); EYE.RES has one patched exception (§4.3) |
| 1D SHTC u8, 1E INTC u16, 1F LNGC u32 | constant | load into top cell |
| 20 RCRS u16, 21 CALL u8 | extern index / argc | RCRS loads the **native function address** from the thunk's extern list into the top cell; CALL moves argc cells to the CPU stack, pushes argc and calls (`RT.ASM:949-1012`) |
| 22 SEND u8 argc, u16 msg; 23 PASS u8 argc | | SEND → `RT_execute(obj, msg, -1)`; PASS → next vector of the same message up the hierarchy (`RT.ASM:1025-1135`) |
| 25 RTS | — | return from procedure |
| 26 AIM u16, 27 AIS u8 | multiplier / shift | array indexing: pop the 16-bit index, scale it, add it to the cell below (indices < 64 K, `RT.ASM:1185-1210`) |
| 28–2B LTBA LTWA LTDA LETA | u16 table offset | read a table element / table address (tables are in code) |
| 2C–38 LAB…LEAA | u16 auto offset | autos at `fptr - n`; `*A` = indexed; `LEAA` = address |
| 39–45 LSB…LESA | u16 static offset | statics at `instance + static_offset + n` |
| 46–52 LXB…LEXA, 53 SXAS | u16 extern index | other object's variable: top-cell low word = object-list index, extern entry = offset in that instance; SXAS merges an array index into the high word (`RT.ASM:2138`) |
| 54 LECA u16, 55 SOLE, 56 END, 57 BRK | | LECA = **absolute address** of code+offset; SOLE = instance handle from `objlist[i]`; END returns the top cell; BRK = INT 3 |

Calling and frame conventions: each cell is 4 bytes and the stack grows down (`edi`). On entry `fptr = edi`, the object index (`THIS`) goes to
`[fptr-2]` (`OFF_THIS = 2`, `RT.ASM:326,536-539`), and autos are reserved from `MHDR.auto_size`. Natives receive `(argcnt, arg1…)` as 32-bit
cdecl values: bytes and words are promoted, and arrays are passed **by address** (manual `aesop_doc_AESOP.txt:1088-1160`). After every CALL/SEND the VM re-derives
code pointers from handles (`PS_DEREF`), because the cache may move resources.

Validation: a recursive-descent decoder over all 376 classes (entry = each `M:` export + 2, JSR targets) decodes 73,823 instructions with
**0 undecodable bytes**. Most frequent opcodes: PUSH 15,860, SHTC 14,015, END 4,758, LAW 4,506, INTC 3,360, BRA 2,444, CALL/RCRS 2,443,
SEND 2,296. **Unused in EOB3:** LADA, SADA, LEAA, LXDA, BRK (Dungeon Hack may use them).

---

## 7. Objects, classes, messages

* **Object list** `objlist[2048]` of HRES (`SHARED.H:102-118`): 0 = `kernel`; 1–14 = level programs (`mauslvl1`…); 15 = `hands`; 32–47 PCs;
  48–99 spells/temporaries; 0–999 = "items" range (saved in `ITEMS_xx.BIN`); 1000–1999 = current level's features and monsters
  (1990–1999 generated monsters); 2000 `startup`/`bootstrap`, 2001 `dungeon`, 2002 `camp`, 2003 `tables`, 2004 `utils`, 2005 `magic`
  (`NAMES.H:112-119`, `SHARED.H:125`).
* **Instance** = `IHDR {HRES thunk}` + statics, the instantiated class first and then each ancestor (manual `:6218-6226`).
  The `CDESC.size` field is u16, so instances are < 64 KB.
* **Thunk** per class hierarchy (`RTLINK.C:93 construct_thunk`; structs `DEFS.H:33-80`): `THDR {u16 MV_list, max_msg, SD_list, nprgs, isize, use_cnt}`;
  `MV_entry {u16 msg; u32 handler; u16 SD_offset}` (8 B), sorted by message and then derived-first, so lookup is a binary search and
  `PASS` takes the next entry; `SD_entry {HRES SOP; u32 exports; u16 static_base; u16 extern_base}` (12 B); extern list of u32 (variable
  offsets or native addresses). The manual's thunk appendix (`:6227-6272`) shows older 16-bit field widths. **Trust `DEFS.H`.**
* Inheritance depth in EYE.RES: 27 roots, 5/154/110/65/15 classes at depth 1–5 (`MAX_G 16`, `DEFS.H:31`). The busiest bases are `items` (71 direct
  subclasses), `features` 51, `weapons` 38, `NPC` 32, `armor` 23, `teleporters` 22.
* Key program statics (from `.EXPT`): `kernel` (269 B) holds `player[6]`@229, `party_x`@243, `party_y`@244, `party_fdir`@245,
  `party_lvl`@246, `tick`@251. `dungeon` holds `lvlmap[1024]`@0, `lvlobj[3072]` (words)@1024, `wallset`@7168, `view_X/Y[18]`, clip tables.
  This is the state an automap or a cross-game tool needs.

---

## 8. Events, timers, input

* Queue: 128 events (`EV_QSIZE`), 768 notification requests (`NR_LSIZE`, `EVENT.H:12-13`); `notify/cancel/post_event/send_event/dispatch_event`
  (`EVENT.C:516-690`). Dispatch re-queues system/input events while application events are pending (`EVENT.C:574-582`).
* Types (`SHARED.H:60-85`): `SYS_FREE` 0, `SYS_TIMER` 1, mouse move/region enter-leave/click/release 2–16, `SYS_KEYDOWN` 17, app events
  32–255; EOB3 uses 32–64 (`EV_ENTER_SQUARE` … `EV_TELEPORT_TRIGGERED`, `NAMES.H:52-84`). A position parameter packs `y<<16|x` (`#define YX`).
* Timer: AIL timer at **60 Hz** (`INTRFACE.C:339-340`); every 2nd tick posts or updates one `SYS_TIMER` with `heartbeat>>1` (30 Hz, coalesced,
  `INTRFACE.C:165-185`). Game cadence: kernel every 33⅓ ms, PCs/scripts every 200 ms, spells every 1 s, NPCs 33⅓ ms × SPEED (`NAMES.H:134-143`).
* Keyboard: in the IRQ0 callback the BIOS buffer (0x41A/0x41C/0x41E) is read directly and flushed. Extended keys post `scan<<8|ascii`, others ASCII
  (`INTRFACE.C:165-200`; codes `SHARED.H:1-60`).
* Mouse: `MOUSE.C` (386FX example code, 09-Jul-93) installs a real-mode INT 33h handler via DPMI. It is serviced from the AIL timer, and the
  pointer is drawn in software with region exclusion (`MOUSE.C:260-380`). `INTRFACE.C` turns it into region events.

---

## 9. Native ("code resource") binding

`docs/data/eob3_crfd_native_functions.tsv` lists all 135 CRFD entries: index, AESOP/32 and AESOP/16 vectors, `EYE.H` line, defining module:line,
and whether the manual documents it. Binding chain: SOP import `C:name` → `RTLINK.C:259-270` looks up CRFD → offset → `code_resources[offset/4]`
→ address stored in the thunk extern list → `RCRS`/`CALL`.

| Module | # | Examples |
|---|---:|---|
| GRAPHICS.C | 46 | windows, `draw_bitmap`, palette fades, text windows, `print/sprint/aprint`, `solid_bar_graph` |
| EYE.C | 27 | `step_X/Y/FDIR`, `seek_direction`, `distance`, `spell_request/list`, `magic_field/do_dots/do_ice` (from EOB2), save/restore/launch |
| RTCODE.C | 19 | `load_string`, `load_resource`, string helpers, `rnd/dice`, `peekmem/pokemem`, `envval`, `beep` |
| INTRFACE.C | 14 | mouse, pointer, `getkey` |
| EVENT.C | 9 | `notify`, `cancel`, `post_event`, `send_event`, `dispatch_event`, … |
| SOUND32.C | 8 | `init_sound`, `load_sound_block`, `sound_effect`, `play_sequence`, `load_music` … |
| RTOBJECT.C | 5 | `create_object/program`, `destroy_object`, `thrash/flush_cache` |
| XFER.OBJ | 5 | `open/close_transfer_file`, `player_attrib`, `item_attrib`, `arrow_count` (binary only) |
| RT.ASM | 2 | `send_message`, `pass_message` (opcodes) |

The manual documents 125 of them in full (`aesop_doc_AESOP.txt:1169-3322`); undocumented ones are `send_event get_x2 get_y1 get_y2 aprint` and the 5 XFER functions.
**32-bit bug:** `RTLINK.C:267` tests `(UWORD)offset == -1U`, which is never true under 32-bit `unsigned`, so a missing native is not detected
(arun fixed this by testing the lookup for NULL).

---

## 10. Memory and resource cache (`RTRES.C`)

`HRES` is a **pointer to an `HD_entry {void *seg; size; flags; history; locks; user}`** (`RTRES.H:43-53`; `save_range` casts it,
`RTOBJECT.C:600-612`). `user` is either the RES file offset or the class ordinal of an instance. The cache is a single block (600–800 KB) with FIXED
allocations at the top and moveable ones at the bottom. When space runs out it discards free, then TEMPORARY, then LRU DISCARDABLE entries and **slides the rest
down** (`RTR_make_room`, `RTRES.C:292-415`; manual `:678-716`). Locks pin entries. Any native that loads resources may therefore move the caller's instance,
which is why the manual tells natives to recompute array pointers (`:1104-1160`). A port can drop all this: 6.8 MB fits in memory and nothing needs
to move.

---

## 11. Save / restore

Files (`EYE.C` save functions, manual `:3106-3230`): `SAVEGAME\SAVEGAME.DIR` (text: 12 CRLF title lines of ≤`SAVE_LEN` 26 chars, empty = underscores, ends with 0x1A; 328 B in GOG), `ITEMS_ss.BIN` (objects 0–999),
`LVLll_ss.BIN` (1000–1999 per level), working copies `ITEMS.TMP` and `LVLll.TMP` (`suspend_game`/`resume_*`/`change_level`); slot 0 = master start
state, protected from `save_game`.

Binary format (`RTOBJECT.C:557-640`): byte `0x1A`, then per slot `CDESC {u16 slot; u32 name; u16 size}` (8 B packed; `name` = **class ordinal
from ROED** or 0xFFFFFFFF if empty) and `size` bytes of statics (no IHDR). The text format (`SF_TXT`, `dump_static_context`, `RTOBJECT.C:226-350`) lists only public
variables by name. Restore (`restore_range`, `RTOBJECT.C:672-815`) checks the class name, creates instances, copies statics and sends `restore` (msg 2) unless told not to.

Verified on `eob3/gog/__support/save/SAVEGAME/`: `ITEMS_00/01.BIN` parse to exactly 1,000 records (slot 0 = `kernel` size 269; 1–14 = level programs;
15 = `bare hands` (17 B); 32–41 = PC objects (619 B each); 478 / 471 slots used); `LVL01_01.BIN` = 1,000 records (231 used: `sword wraith` ×57, `solid wall` ×28, doors, levers…). The kernel statics give the party at
x=7, y=24, facing E(1), level 3, PCs = objects 32–35. **Consequence:** saves depend on ROED ordinals and the byte layout of every class's statics. Keep
`EYE.RES` and the instance layout unchanged and saves stay compatible.

---

## 12. Graphics, sound, launcher, EYE.C specifics

* **Graphics**: the game was written against SSI's GIL API (AESOP/16 used SSI's XVA mode-X library per the manual's footnote). AESOP/32 keeps that API
  through `GIL2VFX.C` on 386FX **VFX**. The driver `MCGA.DLL` is loaded by `DLL_load` (`GIL2VFX.C:84-114`), window 0 = `0xA0000` (mode 13h, 320×200×8),
  there are up to 50 windows plus panes, and shapes are drawn with `VFX_shape_draw` and fixed-point scaling (`GIL2VFX.C:262-300`). Palette ranges: fixed 00–AF,
  wallset B0–BF, monsters C0–DF/E0–FF (`SHARED.H:131-136`); "illumination" fades come from the 11 fade tables.
* **Sound**: `SOUND.CFG` (SSI MEL config) names AIL 2.x drivers (`adlib.adv`, `sbdig.adv`). `SOUND32.C` maps them to AIL/32 DLLs (`A32ADLIB/A32MT32/
  A32SBDG/A32SPKR.DLL`, `SOUND32.C:55-60`) and loads `STDPATCH.AD` timbres (GTL). PCM effects are packed into 64 KB blocks (`load_sound_block`) and
  mixed on 4 channels by `MODSND32/MOD32` into a double-buffered AIL DMA stream at 8 kHz (`MODSND32.C:150-182`).
* **Launcher protocol**: `AESOP.EXE` writes the linear address of its `{prg,arg1,arg2}[128]` block to `0000:04FA`, spawns `DOS4GW INTERP`, and on
  exit code **127** execs the named program (`AESOP.C:60-100`). `launch()` fills the block, destroys the bootstrap, chdirs and exits 127
  (`EYE.C:1169-1207`, with a typo: it tests `argn1` twice). This is how `CINE.EXE` (cut-scenes) and `CHARGEN\CHGEN.EXE` run. The game state survives
  through `suspend_game` → `*.TMP`.
* **EYE.C** adds movement maths, distance/direction, spell-list helpers, three effects ported from EOB2 (`magic_field`, `do_dots`, `do_ice`; manual
  `:3029-3060`), the save/transfer plumbing (`read_initial_items`, `write_initial_tempfiles`, `create_initial_binary_files`) and `launch`.
* **XFER** (`runtime/XFER.OBJ`, 2,383 B OMF compiled from `D:\AESOP32\DEV\EYE\xfer.c`; no source) reads the party from a transfer file in the
  **EOB2 save layout**. `QUICK.SAV` (byte-identical to `TRANSFER.SAV`) and GOG `CHARGEN\CREATE.SAV` are 46,891 B each, the size of EOB2's
  `EOBDATA0.SAV` (`eob2/floppy_1.0`), and use its character records (name at 0x16, stats from 0x21). Where EOB2 keeps the save name
  (`QUICK START PARTY`), their 20-byte header holds `CHARGEN\0..\0aesop.exe`. `XFER.OBJ`'s data contains the EOB2 NPC names *Calandra, Tanglor,
  Amber, Insal, Shorn, San-Raal* and a `slot_xlat` table (filtering NPCs and translating inventory slots: inferred). `xfer.sop` is the SOP side.

---

## 13. DAESOP 0.85 (Mirek Luza, 2007)

What it does (`readme.txt:44-125`): dumps RES information (`/i /ir /j /k /ioff`); extracts and replaces resources (`/e /eh /x /xh /r /rh`, append-only);
disassembles SOP bytecode with symbolic names for imports/exports and named autos/parameters (0.85), guessing resource names for constants.
It converts EOB3 to AESOP/32 (`/cob /cof /eob3menupatch`, combined as `/eob3conv`, plus a manual resource-3 swap from `SAMPLE.RES`: `eobcnv.bat`, §4.2) and creates DH `.TBL` files
(`/create_tbl`). Output is an assembly-style listing, **not** recompilable SOP; there is no decompiler to structured source.
Accuracy: our independent decoder matches its opcode model on all of EYE.RES. Its own readme admits the resource-name comments are guesses
and that the conversion was lightly tested. Lessons for us: (1) the GIL→VFX bitmap/font converters (`convert.c`) document the old formats; (2) the
pointer-shape bug class is real; (3) resource replacement by appending and repointing is the safe way to patch RES files, and it is reversible (§4.3).
Its author (VOGONS moderator mirekluza) is also the person who obtained the AESOP/32 sources from Miles and posted them (thread posts 0–2).

---

## 14. Binaries, compilers, and does `INTERP.EXE` match the sources?

Method (`scratchpad/agent-aesop/omfmatch2.py`): parse OMF LEDATA/FIXUPP, mask fixup bytes, and look up every remaining run ≥10 bytes in the executable.

| Object(s) | vs `INTERP.EXE` (1993) | vs `arun.exe` (2007) |
|---|---|---|
| `runtime/` EVENT EYE GIL2VFX GIL2VFXA GRAPHICS INTRFACE MOUSE RT RTCODE RTLINK RTOBJECT RTRES RTSYSTEM SOUND32 XFER (15) | **100 % each** | RT, XFER 100 %; EYE 3.6 % (recompiled) |
| `arun/ail/AIL32.OBJ` (1993-11-18) | 58.6 % (a different AIL/32 build) | 100 % |
| `arun/vfx/VFXA.OBJ` (VFX 1.15, 1998) | 25.7 % | 100 % |
| `arun/vfx/VFX.OBJ`, `DLLLOAD.OBJ` (1.15, C) | 0 % | 0 % / 40.9 % (`VFX.OBJ` is not in `arun.lk1`, so it is not linked) |
| `runtime/AESOP.OBJ` vs `AESOP.EXE`; `BSHAPE*.OBJ` vs `BSHAPE.EXE`; DEV `*.OBJ` vs `ARC.EXE` | 100 % | — |

* `INTERP.EXE` (160,629 B; == GOG copy) = DOS/4GW-bound **LE** (header 0x28B8; object 1 code 106,717 B, object 2 data/BSS 85,296 B, 4 KB pages).
  Its run-time banner reads WATCOM C/C++32 Run-Time 1988-1993 (string at 0x20151). With `PROJECT.MAK` (`wcc386p /w9 /4r /oeatx /zq /s`, `wlink system dos4g`,
  `op stack=16k`, MASM 6.00B; header "Requires Watcom C 9.0", DEV says 9.5) this points to **Watcom C 9.5** (inferred).
* The 15 matching objects supply 53,142 B of the image. **Not in our files:** `INTERP.OBJ` (source `INTERP.C`), `MODSND32.OBJ`, `MOD32.OBJ`
  (sources in `sound/`), 1993 `dllload.obj`, `ail32.obj`, `vfxa.obj`, `vfx3d.obj` (`PROJECT.MAK:58-80`), and the Watcom 9.x `clib3r`/`math387r`.
  Those are the **only parts that need disassembly** for a verified rebuild. Separate binaries without source: `A32*.DLL`, `MCGA.DLL`, `*.ADV`,
  `DOS4GW.EXE`, and the game's `CINE.EXE`, `CHGEN.EXE`, `CHARCOPY.EXE`, `SOUND.EXE` (see `01-sources-and-versions.md`).
* Source vs object dates: every `.C` is dated 1993-10-15 with its `.OBJ` built the same minute; `INTERP.EXE` is 1993-10-19. Sources and objects
  were committed together, so they very probably compile to the shipped code (inferred; proving it needs Watcom 9.5).

**arun (2007) vs runtime (1993)** — diffs in `scratchpad/agent-aesop/diffs/`:

| Area | Change |
|---|---|
| all C | `(char *)` casts and signedness for Open Watcom 1.5 |
| `RTLINK.C:259-320` | bug fix: test `RTD_lookup()==NULL` instead of `offset==-1U` |
| `RTSYSTEM.C abend` | writes `aesop_e.dbg` with message, msg/object/event |
| `EYE.C spell_request/spell_list` | loop variables `BYTE`→`int` |
| `GIL2VFX.C`, `GIL2VFXA.ASM` | VFX 1.15 API: `WINDOW` lost x0/y0 (origin forced to 0), `VFX_pixel_fade` +1 arg, new `MOUSE_pane_refresh` |
| `INTRFACE.C` + `vfx/MOUSE.C` | VFX 1.15 mouse; `MOUSE_set_pointer` **drops the hot-spot arguments** (regression, inferred) |
| `RTMSG.H` | banner "(experimental build by LUM: 070106)" |

So arun is a functional, not a faithful, rebuild. The thread shows this in practice (digest §2). arun needs Miles' AIL and VFX libraries from
thegleam.com/ke5fx (post 2). On a real P200 (posts 10–12) a player got a crash after the level-1 ghost fight with EMS, and with XMS only a
single sample at a time, popping and a mouse offset. The correction (post 15) was to use `INTERP.EXE` + `MCGA.DLL` from `runtime.zip`, which
is what GOG ships, instead of `ARUN.EXE` with the website's `MCGA.DLL` (broken cursor, popping). With those files there was no crash and the
mouse was fine (posts 16–22). The broken cursor fits the dropped hot-spot arguments above (inferred).

Field reports on the 1993 binaries: one player finished EOB3 on AESOP/32, much faster than on AESOP/16 and without its slowdowns and audio
glitches (post 6). The remaining defect is sound popping on a real SB16 and in DOSBox 0.74/SVN, but not in 0.73 (posts 16–22, 25). That points
at the MODSND32/AIL DMA streaming (inferred). None of this needs reproducing in a port.

---

## 15. The two documents

`docs/data/aesop_doc_MANUAL.txt` (from `MANUAL.DOC`: **WordPerfect 5.1** — magic `FF 57 50 43`, document area 0x10841, not a Word file) and
`docs/data/aesop_doc_AESOP.txt` (from `AESOP.doc`: Word 97, nFib 193, summary info "John Miles", created/saved 1998-06-05 06:14 UTC). Both were
extracted by stdlib heuristics (`scratchpad/agent-aesop/wp51.py`, `doc97.py`+`cfb.py`). **The texts are identical** (30,291 vs 30,292 words, a single
split token). Content: *AESOP/32 Language Reference Manual, Version 2.00 of 12 November 1993*, about 148 pages:

| Part | Lines in `aesop_doc_AESOP.txt` | Useful for |
|---|---|---|
| Introduction / specs | 96-138 | target HW: 386SX, VGA 320×200×256, MT-32/AdLib/SB/SB Pro/PAS/speaker |
| Language notes (grammar, keywords, preprocessing) | 139-666 | SOP semantics |
| Resource maintenance (attributes, ARC options, ~250 ARC messages) | 667-1087 | cache semantics, toolchain |
| Code resources: all natives with prototypes | 1088-3322 | native re-implementation spec |
| Examples: `EYE.H`, abridged `EYE.SCR`, `STARTUP.SOP`, `ENTITIES.SOP` | 3323-5968 | only surviving SOP source excerpts |
| Appendices: interpreter messages, RES format, bytecode tokens, instance & thunk format, palette format, building EOB3 1.x and 2.0 | 5969-6372 | formats; 1.x built with Borland C++ 3.1 + ARC/BMAKE/FMAKE/MAKER/MSMAKE; 2.0 with Watcom 9.5 (+BC 3.1 for `AESOP.EXE`) and 386FX `\SOUND`, `\LIGHT`, onto four 1.44 MB disks |

The manual's RES format is the same as the runtime's.

---

## 16. Recommendations

### 16.1 (a) Verified rebuild of `INTERP.EXE`
1. Toolchain: Watcom C/C++ 9.5 (`wcc386p`, `wlink`, `clib3r`), MASM 6.00B (JWasm/UASM may do for `RT.ASM`, `GIL2VFXA.ASM`, `MOD32.ASM` if byte-identical output is checked).
2. **Relink first:** use the 15 shipped `.OBJ`s, then compile `INTERP.C`, `MODSND32.C` and assemble `MOD32.ASM`.
3. Carve the 1993 386FX code (VFX `vfxa/vfx3d`, `dllload`, AIL/32) and the clib out of `INTERP.EXE` into reassemblable objects. Name functions with the help of
   the VFX 1.15 objects (26 % identical runs) and `arun.map`.
4. Compare the LE images after normalising fixups (not raw files: stub and bind differ). The oracle is `runtime.zip`'s `INTERP.EXE` (= GOG), never
   `ARUN.EXE`, which players found worse (§14).
5. The rebuilt binary runs only converted data (VFX bitmaps/fonts, patched `menu`, AESOP/32 CRFD; §4.2): GOG's file, or `eobcnv.bat` applied to
   the reconstructed retail file. There is no AESOP/16 oracle, because the retail interpreter is not in our references (§1).
* Effort: 2–4 person-weeks with Watcom 9.5 available. Without it, an Open Watcom build like arun is "functionally equivalent" and gets there faster, but it needs regression
  tests (arun dropped the mouse hot-spot). **Value: a reference oracle for differential testing of the port, nothing more.**

### 16.2 (b) Portable C port of the AESOP runtime (recommended product path)
| Replace | With | Notes |
|---|---|---|
| `RT.ASM` | C interpreter (switch or computed goto), ≈1.5 kLoC (inferred) | Spec = `RT.ASM` + `eob3_aesop_opcodes.tsv`; differential-test against the 1993 VM under an emulator (DOSBox/unicorn tracing) |
| raw pointers in VM cells | **32-bit VM address space**: one arena that holds instances, code, strings and tables, with SOP-visible addresses = arena offsets + base | pick a base ≥ `0x01000000` so **both** the DAESOP-patched (`> 0xFFFF`) and the original AESOP/16 (`& 0xFF000000`) `menu` tests treat addresses as pointers; natives translate addresses to host pointers |
| HRES = `HD_entry*`; `SOLE`, `RCRS`, `LECA` values | indices into handle / native / code tables | the native "address" in a cell becomes an index; `objlist` holds handle indices |
| moving cache | load all of `EYE.RES` and never move | removes the manual's re-dereference rules; keep LRU only for budget emulation if wanted |
| packed structs (`PRG_HDR` 14, `THDR` 12, `MV_entry` 8, `SD_entry` 12, `CDESC` 8) | explicit little-endian (de)serialisers | instance memory stays a byte array so EXPT offsets and saves stay valid |
| VFX/GIL2VFX | software 320×200 8-bit framebuffer + VFX 1.10 shape and font decoders (+ GIL decoders from DAESOP `convert.c` for AESOP/16 data) | SDL texture + palette upload |
| AIL/32 + MODSND32 | SDL audio: own 4-voice 8 kHz mixer; XMIDI→MIDI with OPL emulation (STDPATCH.AD timbres) or MT-32 emulation | |
| INTRFACE/MOUSE/EVENT polling | SDL events → BIOS scan codes (`SHARED.H`), 60 Hz tick → 30 Hz `SYS_TIMER` | keep the coalescing semantics |
| DOS file I/O, `launch` | host paths (case-insensitive 8.3), in-process "launch" | `CINE.EXE` (GFF) and `CHGEN.EXE` must be re-implemented natively; CHGEN shares EOB2 code |
| XFER.OBJ | new C reading the EOB2 save layout | 5 functions |

Effort (inferred): core VM + RES + thunks + events + saves 4–6 weeks; graphics/text/windows 3–4; input 1; audio 2–3; EYE.C + XFER 1–2;
CINE + CHGEN replacements 4–8. Total **≈ 4–6 person-months** to playable with save compatibility. Thirdeye shows it can be done.

**Risks:** (1) more pointer-shape assumptions hidden in bytecode, e.g. pointers stored in saved statics (inferred). Mitigation: keep pointers 32-bit in a fixed arena and
log any `peekmem/pokemem` outside it. (2) Timing: logic is tied to 30 Hz ticks and per-NPC SPEED. (3) Two data generations (AESOP/16 retail vs DAESOP-converted GOG):
detect by CRFD (`aprint` present?) and bitmap header (`"1.10"`), and support both. The copy-protection byte (§4.3) also differs between them;
the port should skip the dialog by policy rather than rely on either value. (4) Legal: ship no data and no Ratcliff, VFX or AIL code. (5) The 32-bit
porting bugs we found (`RTLINK.C:267`) suggest that faithfully re-implementing the 1993 C may also reproduce its bugs. Decide case by case and document.

**As built (Phase 5, `99-phase5.md`):** the VM is `src/aesop/` (C, GPL): the interpreter, the resource file kept
whole in memory, thunks, events, persistence (`persist.c`), VFX primitives, text, the mouse pointer, the sound
natives' state, and the XMIDI player on OPL. EOB3's own natives (`EYE.C`, `XFER`), the cut-scene player and CHGEN
are in `derived/port/eob3/` (outside the GPL). The check is by the VM's inputs: `tools/aesop/check.py` runs the native
VM on the schedule the 32-bit oracle records from GOG's `INTERP.EXE`, and compares every dispatch, every native call,
the statics after each event, the frames at marks, and the files written.

### 16.3 Notes for unification with EOB1/EOB2 (Westwood)
* **Grid:** EOB3 levels are 32×32 like EOB1/2 (`LVL_X/LVL_Y 32`, `SHARED.H:176-177`) but store **one byte per cell** (a DPaint colour code sampled by MAPCOMP)
  plus objects. Doors, buttons, niches, illusory or `solid wall` pieces are level objects (1000–1999) with positions. EOB1/2 `.MAZ` has 4 wall bytes per cell
  (`20-eob1-eob2-westwood-engine.md` §format table). A common model: cell + 4 faces + object lists, with EOB3 faces derived from
  `lvlmap` + feature objects (inferred).
* **Directions** N,E,S,W = 0–3 in both games (EOB3 `SHARED.H:179-182`); movement types `MTYP_*` include maze passages unique to EOB3.
* **Party/characters:** EOB3 PCs are objects 32–47 with SOP statics. Character import uses the **EOB2 save format** (§12), and `CHGEN.EXE` is built on
  Westwood's WWLIB (`DELTAS.TXT`). The unified engine can share EOB2's character record code for both EOB2 saves and EOB3 creation/transfer.
* **Items/monsters:** class-based in EOB3 (items→weapons/armor/…; NPC→monster classes; behaviour in bytecode) versus table-driven in EOB1/2.
  Unify at the UI and asset layer, not at the rules layer. Run EOB3 rules in the VM.
* **Automap:** EOB3 has none. Dungeon Hack's AESOP had an `automap` class plus natives (`draw_auto_square`, …; §17). For EOB3 implement it natively, reading
  `dungeon.lvlmap/lvlobj` and `kernel.party_*` via EXPT names (robust to layout) and keeping "visited" bits outside the save files (or as Thirdeye does, per slot).
  The cell-code semantics need the `dungeon` class bytecode or ASE3's tables (other analysts).
* **Architecture:** one platform layer (video, audio, input, files, automap overlay, save manager) with two "game cores": the Westwood C core and the AESOP VM core.

---

## 17. Dungeon Hack relation

Dungeon Hack (SSI/DreamForge 1993) ran, like retail EOB3, on its own modified **AESOP/16** build (Vogons t=20601 post 0; DAESOP `readme.txt:22,125`;
DH files: `HACK.RES` = game, `OPEN.RES` = intro). AESOP/32 lacks DH's extra natives (below). DH also
needs `.TBL` files (DAESOP `/create_tbl`) and `MAZE.EXE`, a dungeon generator (Thirdeye notes). `ADDITIONAL_DH_RUNTIME_FUNCTIONS.TXT` lists **45 natives DH needs beyond the EOB3 table**,
with call sites and argument counts but only *guessed* semantics. They include automap (`draw_auto_square`, used by DH's `automap` class), view/visibility
(`init_viewspace`, `build_clipping`, `draw_walls`, `load/save_visibility`, `load_level_map`), file I/O (`open/create/close_file`, `seek_in_file`, `read/write_*`),
`lock/unlock_resource`, XMS queries, `page_flip`, `Transition`, `printer_on_line`. Conversely, DH lacks EOB3's `create_initial_binary_files`, which is why
an EOB3 RES dies on the DH runtime (`readme.txt:125`). For us DH matters as (a) proof that the VM is reusable, and (b) a source of Miles' own automap design.
No DH files are in our reference set.

---

## 18. Open questions

1. Exact Watcom version and switches for `INTERP.EXE` (9.0 per `PROJECT.MAK` vs 9.5 per DEV); is `clib3r` 9.5 obtainable to close a byte-exact relink?
2. Which AIL/32 and VFX builds are inside `INTERP.EXE` (AIL32.OBJ of 1993-11-18 matches only 58.6 %)? Is there a 1993 386FX SDK anywhere?
3. ~~Was Release 2.0/1025 ever shipped?~~ The thread believes SSI never shipped AESOP/32 (post 0), and GOG ships DAESOP-converted 1.1/706 data.
   Still open: does any 2.0 data set exist (ARC-built `EYE.RES` with native VFX shapes)? And why does `runtime.zip` (hence GOG) carry a launcher
   `AESOP.EXE` dated 1996-02-18 in an otherwise 1993 tree?
4. Semantics of `dungeon.lvlobj` (3 words per cell?) and of the map cell codes. Needs disassembly of the `dungeon` and `features` classes (DAESOP `/j` listing) or ASE3.
5. Do other classes store raw pointers in saved statics or compare pointer values (beyond `menu`)? Needs a scan for `LEAA/LESA/LEXA/LECA` results flowing into stores.
6. `XFER.OBJ` details (`slot_xlat`, NPC filtering), and how `CHARCOPY.EXE` converts EOB2 saves to `TRANSFER.SAV`.
7. ~~Vogons thread t=20601 (primary licence wording)~~: read via the Internet Archive, see [`11-aesop-vogons-thread.md`](11-aesop-vogons-thread.md).
   Still open: the MHT archive of the deleted original thread, and an explicit licence statement for `runtime.zip` (ask Miles or the poster).
8. Meaning of the numeric RDES value for `.sop` entries is the compile attribute (`SOPCOMP.C:3607-3628`), but RDEP for code resources is empty. Confirm that ARC's
   dependency checks don't need anything we lack if we ever recompile SOP (no SOP game source exists).
9. `INTERP.C` is the only interpreter source without a shipped object. Confirm that its `main` matches the binary (entry `obj1:0x16D50`).
10. Check the reconstructed `EYE.RES` against a retail EOB3 1.1 install. Expected MD5: `cb92a414ebff1769e64e4e6b674d65fe` (copy-protection byte
    restored); `2199a89250f92c3b16321b971d50e01f` is the structural reconstruction with GOG's crack byte left in. A mismatch would mean more
    in-place edits than the one in §4.3. *Partly answered 2026-11-28:* the retail **1.0** floppies agree with it except
    for 12 resources changed in 1.1, and they confirm the copy-protection byte (§4.3). *Answered 2026-11-28:* the compilation CD's
    retail 1.1 `EYE.RES` is byte-identical to the reconstruction (MD5 `cb92a414…`, `01-sources-and-versions.md` §7).
11. The retail AESOP/16 interpreter is needed only for an AESOP/16 test oracle. *Answered 2026-11-28:* the retail 1.0
    floppies contain it (`AESOP.EXE`, 142,704 bytes, `01-sources-and-versions.md` §5). Its data is release 1.0, so an
    oracle built on it checks 1.0 behaviour. (Dungeon Hack is out of scope, `90-roadmap.md` decision 3.)

## Files written by this analysis
`docs/10-aesop.md`; `docs/data/eob3_res_parse.py` (RES parser/indexer, orphan pairing, `--reconstruct`); `docs/data/eob3_eye_res_index.tsv` (2,449 resources);
`docs/data/eob3_eye_res_orphans.tsv` (317 superseded records); `docs/data/eob3_crfd_native_functions.tsv` (135 natives);
`docs/data/eob3_aesop_opcodes.tsv` (88 opcodes); `docs/data/aesop_doc_AESOP.txt`, `docs/data/aesop_doc_MANUAL.txt` (manual text).
