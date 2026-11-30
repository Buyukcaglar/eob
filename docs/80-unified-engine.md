# 80 — Towards a unified engine for EOB1, EOB2 and EOB3

Inputs: `20-eob1-eob2-westwood-engine.md` (Westwood EOB1/EOB2), `10-aesop.md` (AESOP / EOB3 VM),
`50-eob3.md` (EOB3 program set), `40-ase.md` / `60-ase3.md` (automaps), `70-amiga.md`, `95-prior-art.md`.

## 1. What the three games actually share

| Layer | EOB1 | EOB2 | EOB3 | Shareable? |
|---|---|---|---|---|
| CPU / OS model | 16-bit real mode, Borland TC++ 1.0, VROOMM overlays | 16-bit real mode, BC++ 2.0, VROOMM | 32-bit protected mode (Watcom + DOS/4GW) **plus** 16-bit Borland helpers | no — disappears in a port |
| Program structure | START → INTRO → EOB (3 EXEs) | one EXE (+ SETUP) | stub → VM → helper EXEs (CINE, CHGEN) via exit code 127 | no — becomes one process |
| Game logic | C code + per-level INF bytecode | C code + extended INF bytecode | **AESOP bytecode in `EYE.RES`** (object-oriented scripts) on a generic C runtime | Westwood core: EOB1+EOB2 (+ EOB3 chargen); AESOP core: EOB3 |
| Video | mode 13h 320×200×8 via driver `MCGA.OVL` (also CGA/EGA/Tandy) | mode 13h via `MGA.OVL` (also 256K EGA) | 320×200×8 via VFX `MCGA.DLL` | **yes**: one indexed 320×200 framebuffer + palette |
| Music / SFX | Westwood AdLib driver inside the EXE (OPL2), PC speaker, Tandy | same driver family (`*.ADL`, `*.SND`) | Miles AIL XMIDI (OPL2 via `STDPATCH.AD`, MT-32, SB digital PCM) | **yes**: OPL emulator + mixer; two music front-ends (Westwood ADL, Miles XMIDI) |
| Input | INT 9 keyboard handler, INT 33h mouse | same | AESOP event system on Miles mouse/keyboard code | **yes**: one event source, per-core translation |
| Timing | reprogrammed PIT, tick-driven | same | AIL timer services / VM event loop | **yes**: one deterministic tick scheduler |
| Assets | PAK, CPS/LCW, VCN/VMP, MAZ, INF, FNT, PAL | loose files, same formats (+ DCR, EGA remaps) | RES resources; GFF cut-scenes; chargen uses EOB2 formats | Westwood decoders shared by EOB1/EOB2/CHGEN; AESOP decoders separate |
| Maze model | 32×32 cells × 4 wall bytes (in memory: 9-byte cells per ASE) | identical MAZ layout (in memory: 10-byte cells) | 32×32-byte map per level (`dungeon.lvlmap[1024]` = `EYE.RES` resources 5–18, `0xFF` = open) plus level objects (`dungeon.lvlobj`, `entities`) — `60-ase3.md` | common *view* (inspector) over different storage |
| Saves | raw structure dumps (`EOBDATA.SAV`, 33,101 B) | raw dumps (`EOBDATA0-5.SAV`, 46,891 B); imports EOB1 party | AESOP context files (`ITEMS_nn.BIN` = objects 0–999, `LVLxx_nn.BIN` = 1000–1999); imports an EOB2 save as `TRANSFER.SAV` via `XFER` | per-core formats, common import/export pipeline |
| Character generation | inside EOB.EXE | inside START.EXE | separate EOB2-lineage `CHGEN.EXE` | Westwood chargen module reused for EOB3 |

Two conclusions follow:

1. **EOB1 and EOB2 can converge into one "Westwood core"** — they share design, formats and roughly half of their
   code (55 % of EOB1 instructions sit in functions with a fuzzy counterpart in EOB2, see `20-…md` §7), and
   ScummVM's single EoB implementation shows that one code base with per-game subclasses works. The convergence
   should happen **after** each game has its own faithful decompilation, never instead of it — otherwise there is no
   oracle for "behaves like the original".
2. **EOB3 cannot be merged into the Westwood core.** Its gameplay lives in AESOP bytecode; the engine is a generic
   object/message VM. The only Westwood code in EOB3 is the character generator. EOB3 therefore gets its own
   **AESOP core** (the ported runtime running the original `EYE.RES`), and unification for EOB3 happens below
   (platform, audio, video) and beside (inspector, automap, launcher, party transfer) the game logic.
3. **The AESOP core targets AESOP/32**, the engine GOG actually ships (with the DAESOP-converted `EYE.RES`,
   `11-aesop-vogons-thread.md`). Supporting the reconstructed retail AESOP/16 `EYE.RES` (GIL bitmaps/fonts, 16-bit
   pointer shape in `menu`) was an optional extra; done 2026-11-28 for the retail 1.1 file (`10-aesop.md` §4.3a). Dungeon Hack, the other AESOP/16 game, would need about 45 extra
   natives (`ADDITIONAL_DH_RUNTIME_FUNCTIONS`); it is out of scope but cheap to keep possible.

## 2. Target architecture

```
┌───────────────────────────────────────────────────────────────────────────────────────┐
│ Front-end: game detection (file hashes, docs/data/file_hashes.tsv), version/language,     │
│ settings (replaces START/SETUP/SOUND.EXE), save manager, party-transfer wizard            │
├─────────────────────────────┬──────────────────────────────┬───────────────────────────┤
│ Westwood core               │ AESOP core                    │ Shared services            │
│  eob1/  game modules        │  vm/   interpreter (RT*.C)    │  inspector API (read-only  │
│  eob2/  game modules        │  rt/   runtime functions      │   game-state view)         │
│  ww/    shared Westwood     │        (EYE.C, graphics,      │  automap + notes UI        │
│         library (files,     │         intrface, event…)     │   (ASE/ASE3 features)      │
│         LCW, CPS, fonts,    │  cine/ GFF cut-scene player   │  debugger / state viewer   │
│         shapes, INF VM,     │  chgen ← Westwood chargen     │  enhancement switches      │
│         renderer, chargen)  │  xfer/ EOB2→EOB3 import       │  (Unofficial-Patch fixes…) │
├─────────────────────────────┴──────────────────────────────┴───────────────────────────┤
│ Platform layer (portable C + SDL3): 320×200×8 framebuffer + palette → scaled output;      │
│ event queue (keys as PC scan codes, mouse); deterministic tick scheduler (PIT-rate);       │
│ audio mixer + OPL2/OPL3 emulation (+ optional MT-32 / General MIDI); virtual file system  │
│ (case-insensitive, read-only game data + writable save dir)                                │
└───────────────────────────────────────────────────────────────────────────────────────┘
```

Key design rules:

* **Original data, original semantics.** The engine reads the user's own GOG installation; nothing copyrighted is
  redistributed. Fixes and enhancements are switches layered on top of a faithful default.
* **Determinism.** Keep Borland's `rand()` LCG, tick rates and update order per game, so input replays reproduce
  the original's state bit-for-bit (the basis of every regression test).
* **Saves stay byte-compatible** with the DOS versions (and therefore with the EOB1→EOB2→EOB3 transfer chain and
  with tools like ASE that read the same structures).
* **Framebuffer first.** All three games render into a 320×200 indexed buffer; overlays (automap, notes, debugger)
  are composited by the platform layer at output resolution and never touch game memory.

## 3. The inspector interface (what the automap needs)

ASE and ASE3 know nothing about the engines' symbols; they scan DOSBox's process memory for a known pattern and then
read at fixed distances from it (`40-ase.md`, `60-ase3.md`):

* **ASE (EOB1/EOB2)** anchors on the six party names read from the save file. From there it reads, at per-game fixed
  offsets, the position block (level, `y*32+x`, facing), the map (EOB1 9-byte cells, EOB2 10-byte cells), 30
  monsters, the item array (500 / 600 × 14 B) and the item types (57 / 64 × 16 B, matching `ITEMTYPE.DAT`).
* **ASE3 (EOB3)** anchors on the level's 1,024-byte map and the 4-byte party location copied from the save. The class
  export dictionaries in `EYE.RES` name these: `dungeon.lvlmap[1024]` and `kernel.party_x/party_y/party_fdir/party_lvl`.
  The same dictionaries name every PC/NPC/item/entity field. A native inspector therefore needs no scanning at all.

Natively, the same data comes from an in-process, read-only interface implemented once per core:

```c
typedef struct game_inspector {
    int      (*game)(void);                                  /* EOB1 / EOB2 / EOB3 + version id      */
    int      (*level)(void);                                 /* current level / sub-level            */
    void     (*party_pos)(int *x, int *y, int *facing);
    void     (*map_size)(int lvl, int *w, int *h);
    uint32_t (*cell)(int lvl, int x, int y);                 /* 4 wall types + cell flags            */
    int      (*explored)(int lvl, int x, int y);             /* engine's own visited flag, if any    */
    int      (*items_at)(int lvl, int x, int y, item_view *out, int max);
    int      (*monsters)(int lvl, monster_view *out, int max);
    int      (*party)(member_view *out, int max);
} game_inspector;
```

Wall-type numbers map to automap symbols through per-level wall-set tables (Westwood: the wall-set mapping
loaded from INF; AESOP: level objects). ASE does this with a hand-made table (`Blocks.dat`, wall number × level → 34
symbol types) plus per-level fixes, which is where its admitted door/button errors come from. The engine-side tables
make exact per-face symbols possible. **No engine seems to keep "visited" flags**: ASE, ASE3 and CFou!'s Amiga AGA
ports all record exploration themselves (party cell plus neighbours; the AGA ports in a `.MSK` file next to the save)
*(inferred from all three needing it)*. The shared service therefore records visits itself and stores them in a
side file next to the save, never inside the original save format.
The ASE/ASE3 memory maps are also the first verified symbols for the decompilation database (party array, current
level, position, map buffer, monster and item arrays): the automap work and the decompilation feed each other.

## 4. Convergence plan for the Westwood core

| Step | Result |
|---|---|
| 1 | Separate decompilations `eob1/`, `eob2/`, `chgen/` (each validated against its own binary) |
| 2 | Extract identical functions (instruction-identical after naming: Westwood library, LCW, CPS, fonts, file manager) into `ww/` |
| 3 | Merge near-identical subsystems (renderer, INF interpreter, item/monster logic, chargen) behind per-game tables and hooks; keep both variants where behaviour differs and record each difference |
| 4 | EOB3 chargen = `ww/` chargen with the EOB3 rule set and `CREATE.SAV` writer |

Behavioural differences must be preserved per game (e.g. EOB2's extended INF opcodes, NPC dialogue system, EOB1
party import); a test replay of each original guards every merge step.

## 5. Enhancement surface (optional, all off by default)

* Native automap and notes for all three games (ASE/ASE3 feature set, `40-ase.md`, `60-ase3.md`). UI references:
  ASE/ASE3 (docked live map, tooltips, notes, peek, layers), CFou!'s AGA automap (parchment map, legend, special
  places; `70-amiga.md`), ScummVM's EOB automap (2026.4.0) and Thirdeye (`95-prior-art.md`). The clue-book hint texts
  in ASE are SSI's and must not be shipped; ASE's curated tables need the author's permission or our own versions.
* Bug fixes catalogued from the EOB1 Unofficial Patch 1.9.2 (`01-sources-and-versions.md` §3) and from the AESOP
  sources (e.g. the `launch()` argument check, `50-eob3.md` §3), each as a switch.
* EOB3 performance: the original runs a 32-bit VM under an extender and spawns DOS processes for cut-scenes and
  character creation; natively these become function calls, removing the load pauses.
* Presentation: integer/aspect-correct scaling, filters, windowed/fullscreen, key remapping, save slots and
  quick-save — implemented in the front-end/platform layer only.
* Amiga assets (later phases): see `70-amiga.md` for what exists and how it could plug into the asset layer.

## 6. Risks specific to unification

1. Merging too early hides behavioural differences → only merge with replay tests per game.
2. EOB3's bytecode expects 32-bit flat-memory pointers inside its object heap → the AESOP port must either keep a
   32-bit address space (arena + offsets) or audit every pointer-sized field (details in `10-aesop.md`).
3. Licences: the project is **GPLv3** (decided 2026-11-03), so ScummVM (GPLv3+) and Thirdeye (GPL-3.0) code may be
   reused for shared services and back ends. Game data stays the user's. GPLv3 covers only original work. The
   decompiled cores derive from the rights holders' code, so they live in a separate tree whose publication is
   decided on its own (`90-roadmap.md` Phase 0). `nixheb/eob2-sources` (claimed byte-exact EOB2 reconstruction) has no
   licence. The AESOP compiler/docs are public domain by John Miles' statement, but the runtime's SSI-specific parts
   (`EYE.C`, `XFER`) are not covered and are re-implemented (`10-aesop.md`, `11-aesop-vogons-thread.md`, `95-prior-art.md`).
