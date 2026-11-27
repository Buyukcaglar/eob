# 11 — VOGONS "AESOP_16, AESOP_32 engine thread" (t=20601): digest and consequences

Source: <https://www.vogons.org/viewtopic.php?t=20601> (the link in `_references/aesop/readme.txt`).
On 2026-11-03 vogons.org did not answer from this machine (connection timed out / refused), so the thread was read
in full from the Internet Archive: page 1 captured 2026-01-14 00:55:39 UTC, page 2 captured 2026-06-15 06:07:57 UTC.
**27 posts on 2 pages, 2009-01-22 → 2011-02-10**; the June 2026 capture still ends with the 27th post. Forum
attachments are not retrievable from the archived copy. Dates below are as displayed by the forum. Everything is
paraphrased; short quotes only.

## 1. Background

* The thread is a re-creation (2009-01-22) by DOSBox moderator **mirekluza** of an older thread that a vandal deleted
  in January 2009. His first post attached an MHT archive of the old thread as cached on 2009-01-12 (not retrieved).
* Part of the old thread survives as a quote in post 5 (DosFreak, from Google's cache): mirekluza's report of what he
  received from John Miles, and Miles' own statements (§4).

## 2. Chronological digest

| # | Date | Author | Content |
|---|---|---|---|
| 0 | 2009-01-22 07:22 | mirekluza | Explains AESOP: **EOB3 and Dungeon Hack both use AESOP/16**, modified for each game, an object-oriented script engine by John Miles. He persuaded Miles to release the source of **AESOP/32**, an improved engine meant as an **EOB3 patch that probably never shipped**. He compiled it and ran EOB3 (playable, little tested). He also wrote **DAESOP** (bytecode disassembler, resource extract/replace, EOB3 → AESOP/32 conversion). Darke of the Exult team was experimenting. He hoped for native ports, e.g. to mobile platforms |
| 1 | 2009-01-22 07:23 | mirekluza | "Original code" posts: `aesop32.zip` (AESOP/32 compiler + documentation, John Miles), `runtime.zip` (AESOP/32 runtime, John Miles; uses MOD32SND), `sound.zip` (MOD32SND mixer, **John Ratcliff**) |
| 2 | 2009-01-22 07:24 | mirekluza | "Newly done" posts: `AESOP_INTERPRETER_BUILD_2a.zip` (Open Watcom project; builds `ARUN.EXE`, to be renamed `INTERP.EXE`; needs Miles' **AIL** and **VFX** libraries from thegleam.com/ke5fx; usage: convert `EYE.RES` with DAESOP, copy runtime.zip files, the new `INTERP.EXE`, `MCGA.DLL` from VFX and the sound DLLs from AIL). `DAESOP_0_85.zip`: EOB3 converted to AESOP/32 "fully playable as far as I know". A list of Dungeon Hack runtime functions missing from AESOP/32 |
| 3 | 2009-01-22 10:53 | mirekluza | The old thread will probably not be restored; he has local backups |
| 4 | 2009-01-22 15:34 | keropi | Doubts the release; EOB3 was never enjoyable on his 386SX |
| 5 | 2009-01-22 16:14 | DosFreak | Google-cache link plus a quote of the old thread (provenance, §4) |
| 6 | 2010-03-22 09:29 | JemyM | **Finished EOB3 on AESOP/32** and posted a YouTube playthrough. AESOP/16 had problems even in DOSBox; AESOP/32 feels almost as fast as EOB1/2, without the choppiness, slowdowns or audio problems (including sound going quiet when the cursor moves). Lists the needed files (`AESOP.EXE`, `DOS4GW.EXE`, `INTERP.EXE`, `A32*.DLL`, `MCGA.DLL` from runtime.zip) plus the DAESOP-converted `EYE2.RES` (~6.5 MB) renamed to `EYE.RES` |
| 7 | 2010-03-22 10:16 | keropi | Asks about copy protection, sound setup, LAPC-I |
| 8 | 2010-03-22 14:48 | JemyM | Copy protection is still present, **a single check in the whole game**; he used a fix from "stanislav's site". `SOUND` configures audio; MT-32 works |
| 9 | 2010-03-22 16:27 | Jorpho | Asks about Dungeon Hack (never answered) |
| 10–12 | 2010-03-22 | keropi / JemyM | keropi (real P200MMX, SB16, LAPC-I): crash after fighting the ghosts on level 1; with XMS only, no crash, but only one sample plays at a time, with popping and a mouse offset; suspects the sound code. JemyM: no crash in DOSBox at 15000 cycles. keropi wishes for a PC EOB trilogy with the features of CFou!'s Amiga ports, **especially the automap** |
| 13–14 | 2010-03-23 | JemyM / keropi | EOB1/EOB2 share one engine (Lands of Lore uses a more advanced version); EOB3 has its own |
| 15 | 2010-03-23 09:22 | JemyM | **Correction:** use `INTERP.EXE` and `MCGA.DLL` **from runtime.zip**. The prebuilt `ARUN.EXE` from the build zip with the website `MCGA.DLL` gives a broken mouse cursor and popping sound |
| 16–22 | 2010-03-23/24 | keropi / JemyM | With the right files no crash and the mouse is fine, but real SB16 hardware still pops; the same setup sounds fine in DOSBox 0.73 |
| 23 | 2010-06-12 | DragonsLover | Asks whether Dungeon Hack bugs could be fixed through the engine (unanswered) |
| 24 | 2010-11-12 | keropi | Spam complaint |
| 25 | 2011-02-09 | rcblanke | DOSBox 0.74 and SVN show the EOB3 sound popping; 0.73 does not |
| 26 | 2011-02-10 | Qbix | Asks for a report in the beta forum. **Last post** |

## 3. Files named in the thread vs. the local reference set

| Thread file | Post | Local file | Remark |
|---|---|---|---|
| `aesop32.zip` | 1 | `_references/aesop/aesop32.zip` | compiler, tools, `AESOP.doc`, `MANUAL.DOC` |
| `runtime.zip` | 1 | `_references/aesop/runtime.zip` | AESOP/32 runtime source + binaries (= GOG EOB3 binaries) |
| `sound.zip` | 1 | `_references/aesop/sound.zip` | MOD32SND by John Ratcliff |
| `AESOP_INTERPRETER_BUILD_2a.zip` | 2 | same name | Open Watcom project, `ARUN.EXE` |
| `DAESOP_0_85.zip` | 2 | same name | decompiler / converter |
| `ADDITIONAL_DH_RUNTIME_FUNCTIONS.TXT` | 2 | `ADDITIONAL_DH_RUNTIME_FUNCTIONS5.ZIP` | Dungeon Hack-only functions |
| MHT archive of the deleted thread | 0 | **missing** | the only remaining record of the original discussion |
| AIL and VFX libraries (thegleam.com/ke5fx) | 2 | **missing** | needed to build `ARUN.EXE`; see `10-aesop.md` / `95-prior-art.md` |

## 4. Provenance and licensing, as stated in the thread

* In the quoted old thread, John Miles says he owns the copyright to **the AESOP package** (the compiler and
  documentation). As far as he is concerned it "can be considered public-domain".
* In the same message he says he had **left out the runtime interpreter**, because separating his own code from
  the parts owned by SSI's corporate heirs would be too much work. mirekluza adds that the first delivery had no
  interpreter for that reason.
* `runtime.zip` was posted later, credited to John Miles, but **no statement in the thread covers the runtime's
  licence**. The SSI-specific parts (`EYE.C`, party transfer, game-specific runtime functions) therefore have
  unclear rights. Treat them as reference material until that is cleared (see also `95-prior-art.md`).

## 5. What this changes in our analysis (verified locally)

1. **GOG EOB3 is not the retail engine.** Retail EOB3 ran on **AESOP/16**. GOG ships the **AESOP/32 binaries from
   `runtime.zip`**, an engine SSI apparently never released, together with a **DAESOP 0.85-converted `EYE.RES`**.
   Verified: resource 3 of GOG `EYE.RES` (the C-function vector dictionary "CRFD", 4,995 bytes, MD5
   `0b4ae1a16279bd3f06e97f7b338f5b25`) is byte-identical to resource 3 of `DAESOP_0_85/SAMPLE.RES` (dated 2006-09-27).
   It is stored at the very end of the file, where DAESOP's `/rh` replacement appends. The file header still says
   created 1993-04-13 and modified 1993-07-06. The conversion recipe is `eobcnv.bat`: `/eob3conv` converts the old
   bitmaps and fonts and patches the `menu` resource's `show` handler, which relied on the shape of 16-bit pointers;
   then `/rh` replaces resource 3.
   → The suspicion that the GOG version is newer is right: it is a 2006–2009 community conversion running Miles'
   unreleased 1993 32-bit engine. **The retail AESOP/16 interpreter is not in the references.**
2. **Retail `EYE.RES` is probably recoverable.** DAESOP never deletes data: superseded resources stay in the file as
   unreferenced records, so re-pointing the directory at them and truncating the appended tail should give back the
   1993 file. The AESOP analysis (`10-aesop.md`) lists those orphan records.
3. **The rebuild needs a better oracle than `ARUN.EXE`.** The community build from the 2a project behaved worse
   (mouse, sound) than `runtime.zip`'s `INTERP.EXE`. A rebuild from source has to be compared against
   `runtime.zip`/GOG `INTERP.EXE`, not against `ARUN.EXE`.
4. **Known engine defects to fix natively.** These are audio popping and sample cut-off with real SB16 hardware and
   DOSBox ≥ 0.74 (sound mixer/driver timing), a mouse offset in some configurations, and crashes with some memory
   managers. The port's SDL3 mixer and input layer replace all of these paths.
5. **Copy protection is one script-side check.** GOG's DOSBox notice says any answer is accepted. The reason is a
   one-byte patch in GOG's `EYE.RES`: `NOT` → `SETB` after the answer comparison, at file offset 0x3FE064, which
   inverts the test (`10-aesop.md` §4.3, `50-eob3.md` §4).
6. **Dungeon Hack** is a separate AESOP/16 variant. It is out of scope, but `ADDITIONAL_DH_RUNTIME_FUNCTIONS` marks
   what a shared AESOP core would need to run it.
7. In 2010, players already asked for a PC EOB trilogy with an automap. This project targets exactly that.

## 6. Not retrieved / open

* The MHT archive of the deleted original thread (post 0 attachment). It is worth asking the VOGONS staff or the
  author for it.
* Details of the copy-protection fix from "stanislav's site".
* The exact AIL/VFX versions behind `runtime.zip`'s `INTERP.EXE` (needed for a faithful rebuild).
