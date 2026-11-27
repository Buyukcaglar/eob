# 40 — The All-Seeing Eye (ASE) for EOB1/EOB2: how it works and how to build it into the engine

Survey date: 2026-11-03. Scope: ASE 1.10 for *Eye of the Beholder I* and *II* (DOS, run in DOSBox), its two companion
"Explorer" level editors, every data file in the package, and the website `ase.zorbus.net`. ASE3 (the EOB3 tool in
`_extracted/ase/ase3/`) is out of scope here. Method: **static analysis only**. No executable was run. The tools were
custom Python parsers for PE, Delphi DFM and RTTI, plus capstone disassembly. Raw listings are in
`docs/data/ase_tables.txt`. Addresses are virtual addresses in `ASE.exe` (image base 0x400000).

## Executive summary

* **What:** ASE 1.10 (12 May 2020), a free Delphi tool by **Joonas Hirvonen**: a live map next to DOSBox, revealed as you explore.
* **Extras:** tooltips (monsters with HP, items, clue-book hints, your notes), cheats (teleport, identify, editor) and save backups.
* **Reading:** it finds DOSBox by window title and opens it with full access. It scans **0x01000000–0x20000000** in 4 KB steps.
* **Anchor:** the scan looks for the **party names read from the save file** and checks all six. Everything else is at fixed per-game offsets from there.
* **Loop:** every 200 ms it re-checks the names and reads position, map, monsters and items. It writes memory only for cheats.
* **Exploration:** ASE tracks it itself (party cell + four neighbours), saved per level and per save slot.
* **Map symbols** come from a hand-made table (`Blocks.dat`: wall number × level → 34 types) plus fixes per level.
* **For us:** every input is native engine state, so the automap becomes an in-engine module. Reuse the UX, not the code.
* **Licence:** none found. Hint texts (from SSI's clue book) and curated tables need permission (section 9).

## 1. Sources and method

| Input | What was used | Notes |
|---|---|---|
| `_extracted/ase/ase/ASE/ASE.exe` (556,544 B, 5 May 2020) | Full disassembly of the app region 0x460900–0x472f40. DFM forms (`TSEARCH_FORM`, `TMAIN_FORM`, `TEDITOR_FORM`, `TLEGEND_FORM`). RTTI method tables, Delphi string literals, data tables. | Units (PACKAGEINFO): `ASE`, `ASE_Main`, `ASE_Wizard`, `ASE_Editor`, `ASE_Legend`. Runtime string "Portions Copyright (c) 1983,99 Borland" at 0x403b67 → Delphi 5-era RTL *(inferred)*. |
| `EOB1_Explorer.exe`, `EOB2_Explorer.exe` | Imports, DFM `TFORM1`, strings | File-based editors (section 5) |
| `ASE.txt`, `EOB1/2_Explorer.txt`, `EOB1/2_Explorer_Notes.txt`, `Tutorial/` | Read in full | Paraphrased below |
| `EOB1/`, `EOB2/` data, `EOB1_MAZ/`, `EOB1_Scripts/` | Parsed; cross-checked against the game data | Section 6 |
| Game files (GOG en-US) | `EOBDATA6.PAK` (EOB1 `ITEM.DAT`/`ITEMTYPE.DAT`), EOB2 loose `ITEM.DAT`/`ITEMTYPE.DAT` | Verification of ASE's tables |
| `https://ase.zorbus.net/` and every sub-page and file on that host | Read and paraphrased (section 7) | Zip downloads not fetched: they contain executables |

## 2. Feature inventory

### 2.1 Search wizard (`TSearch_Form`, caption "The All-Seeing Eye 1.10")

| Control | Behaviour | Evidence |
|---|---|---|
| Game radio EOB1/EOB2 | Selects the offset tables, file names and level count | `Game_RadioGroupClick` 0x46ec38 |
| DOSBox window title | Substring searched in the titles of all top-level windows. Default **"DOSBox 0.74"**. | String at 0x46e860 in the settings loader 0x46e40c |
| Game folder: *Set folder*, *Open*, *Setup GOG*, "Use GOG cloud saves folder" | Folder of `EOBDATA*.SAV`. *Setup GOG* tries `C:\GOG Games\…` and `C:\Program Files (x86)\GOG Galaxy\Games\…`. With cloud saves on, saves are read from `cloud_saves\`. | `SetupGOG_ButtonClick` 0x472868, `UseCloudSaves_CheckBoxClick` 0x472a64 |
| Save slot 1–6 | Which save's party names to search for (EOB1 has only `EOBDATA.SAV`; EOB2 has `EOBDATA0–5.SAV`) | Table 0x474368 |
| Search address range | Defaults $1000000–$20000000, stored per game | ASE.dat, section 3.2 |
| GOG buttons | Open `DOSBOX\GOGDOSConfig.exe` for `dosbox_eob1.conf`/`dosbox_eob2.conf`. *Start GOG game* runs the GOG `.lnk` (including a misspelt "Dakrmoon" variant). | 0x46cff0, `StartGame_ButtonClick` 0x471de8 |
| PDF buttons | *Rules* opens `Manual.pdf`, *Clues* opens `Cluebook.pdf` (from the GOG install) | 0x46cff0 |
| Backups: list, "Restore to slot", slot combo | Restores a backup made from the map window (section 2.6) | `Restore_ButtonClick` 0x472208 |
| Clear explored maps / Homepage / Tutorial / Help / Quit / log memo | — | RTTI method table of `TSearch_Form` |

### 2.2 Map window (`TMain_Form`): popup menu and hotkeys

Timers: `Main_Timer` 200 ms, `SavePeek_Timer` 2000 ms, `Legend_Timer` 5000 ms. The last one auto-hides the tooltip
panel, a borderless stay-on-top `TLegend_Form` that uses Consolas text.

| Menu item (hotkey) | Function | Handler |
|---|---|---|
| Add a note (A) | Prompt "Enter a note for this location", stored in `ASE\Notes.txt` under the key `#level,xx,yy` | 0x469ec0 → 0x469aa8 |
| Peek level (Z) | Adds 10 timer ticks (≈2 s) during which the whole level is drawn. Presses add up. | 0x46b4d4 (`add [0x475c7c],10`); countdown in 0x46566c |
| Explore level (X) / Unexplore level | Sets the whole level explored / unexplored, after confirmation | 0x469320 / 0x4693a0 |
| Teleport here (T) | Writes the party position word | 0x469420 |
| Copy explored from Slot 1–6 | Copies that slot's `ASE_<n>\` snapshot into the working set, then reloads the explored maps and notes | 0x46b7d0 → 0x46d860, 0x465c70, 0x46df74 |
| Map window ▸ Decrease/Increase size (PgUp/PgDn), Toggle docking (D), Hide title bar | Cell size in pixels. Docking cycles through dock right → dock left → free, using `GetWindowRect` of DOSBox every tick. | 0x469498/0x469454/0x4694dc/0x469574 |
| Show ▸ Buttons (B), Illusionary walls (W), Monsters (M), Items (I), Hints (H), Notes (N) | Layer toggles. With "Illusionary walls" off, illusionary walls stay hidden until discovered. | 0x46aacc, 0x46ab10, 0x4694fc, 0x469538, 0x4695d8, 0x469e84 |
| Identify all items | Sets the "identified" bit in every item | 0x4695d0 → 0x467270 |
| Item usability tweaks | Every item type becomes usable by all classes and one-handed | 0x46ac78 → 0x46ab54 |
| Rule book (R) / Clue book (C) | Opens the PDFs | 0x46ad78 / 0x46ae4c |
| Character editor (Ctrl+E) | Section 2.4 | 0x469f0c |
| Backup save game (Ctrl+S) | Section 2.6 | 0x469614 |
| Export map (Ctrl+M) | Saves the level as `Level_%2.2d.bmp` | 0x46acb8 |
| Debug ▸ Debug-mode (Ctrl+D), Dump monsters, Dump items, Weaken monsters to 1 HP, Petrify monsters | Debug mode appends raw cell bytes in hex to the title (0x465190, `%2.2x`) and shows extra data elsewhere *(inferred)*. The dumps write `Monsters.txt`/`Items.txt` with host address and hex bytes per entry. | 0x469ef4, 0x469f1c, 0x46a2f8, 0x46b334, 0x46b410 |
| Quit (Ctrl+Q) | — | 0x469300 |

**Window title** (0x465190): `%2.2d,%2.2d at level %d: "%s"   (%2.2d,%2.2d)%s`. The fields are party x,y (1-based),
level number, level name, x,y of the cell under the mouse, and a debug suffix. Example from the site:
`15,19 at level 8: "Drow outcasts" (16,15)`.

**Tooltip** (0x4689f0): cell coordinates, then `Monsters:` with `- %s (%d / %d hit points)`, then `Items:` with
`- %s`, then the hint text and the user note. Monsters and items appear only on explored cells.

### 2.3 Map drawing

* Background brush colour $3F84A2 (Delphi BGR). Tiles are generated in code (0x470278) at the current cell size, and
  rotated in 90° steps with `GetPixel`/`SetPixel` (0x47005c): 4 rotations per element type.
* The party is a green triangle pointing in the facing direction. Monsters are red circles, floor items cyan squares,
  hints green numbered squares, and teleporters a "T" on cyan. Stairs are grey triangles and doors are bars
  (screenshots on the site; colour constants such as $00AA00 and $AAAA00 in 0x470278).
* The element vocabulary has 34 types, listed in `docs/data/ase_tables.txt` §3: floor, wall, button door
  closed/open, door closed/open, pressure plate, button, rubble, wall niche, up/down stairs, switch, keyhole,
  illusionary wall, floor hole, teleporter, stone portal, eye niche, chain, mounting device, jewel box, pedestal, light
  pad off/on, bed, wall of force, bashable wall, plus internal types (party, monster, item, debug marker, "wall corner
  fix").

### 2.4 Character editor (`TEditor_Form`)

* Six character buttons. Str, Str 18/xx, Int, Wis, Dex, Con and Cha are shown as current/normal pairs.
* Race and sex (12 entries), alignment (9), class (15), AC, HP current/max, food, and three level/XP pairs.
* Spell list with columns Lvl/Spell/M and +/− buttons. The value is 0 for "known" and n for "memorised n times".
  Spells in parentheses are not found in the normal game, for example "(7: Finger of Death)".
* Inventory has 27 slots (helmet, armour, necklace, bracers, 2 rings, boots, quiver, 3 belt, 2 hands, 14 backpack).
  An item list with a filter sits next to it, with a *Set item* button that writes an item index into a slot.
  Stats are committed with "Save changes to character". Spell and inventory edits are written immediately.
* Field offsets come from per-game tables at 0x473d0c–0x473ec8 (read 0x462294, write 0x463b1c/0x4640d8). The resulting
  **party record layout** is listed in full in `ase_tables.txt` §2. Key points, as record offsets for EOB1 / EOB2:
  * name +0x02 (11 B). Stats +0x0D–0x1A as current/max pairs.
  * HP +0x1B/+0x1C as **bytes** in EOB1, but +0x1B/+0x1D as **u16** in EOB2. AC 0x1D / 0x1F *(inferred)*.
  * race 0x1F/0x21, class 0x20/0x22, alignment 0x21/0x23, food 0x23/0x25, levels 0x24/0x26, XP (3×u32) 0x27/0x29.
  * Mage spell slots 0x37 (30 B) / 0x39 (80 B) and cleric slots 0x55 (30 B) / 0x89 (80 B). A mage spellbook bitmask
    (u32) follows at 0x73/0xD9.
  * Inventory is 27×u16 at 0x77–0xAB / 0xDD–0x111. Record size 243 / 345 bytes.

### 2.5 Debug and cheat writes

Covered in section 3.7.

### 2.6 Save-game management (a strong UX idea)

* **Exploration follows the save game.** The working set is `ASE\Explored_NN.dat` + `ASE\Notes.txt` in the game folder.
  Every 2 s, `SavePeek_Timer` (0x46b4e4 → 0x46d70c) checks the age of each `EOBDATA*.SAV` (or the `cloud_saves\`
  copy) and finds the newest. When a newer save appears, ASE writes the current level's explored data and copies the
  working set into `ASE_<slot>\`. At search time the chosen slot's `ASE_<slot>\` is copied back (0x46d860). Loading an
  old save therefore restores the matching map knowledge.
* **Backup save game** (0x469614): asks for a comment and copies the save, `LEVELS.TMP` and the slot's explored/notes
  files to `(game folder)\Save backups\yyyy-mm-dd - hh.nn - <comment>\` (one folder per backup *(inferred)*).
  **Restore** (0x472208) copies them back after the warning
  "Current slot will be overwritten!".
* **Clear explored maps** removes a slot's maps after confirmation (0x471c24).

### 2.7 Supported versions, languages, limitations

| Item | Statement | Source |
|---|---|---|
| Host | Windows XP or newer, DOSBox (tested 0.74) | ASE.txt, website |
| EOB1 | v1.7 (also v1.9 per the website), **English only** | ASE.txt "tested with 1.7"; website requirements |
| EOB2 | v1.1, **English only** | same |
| Prerequisite | A saved game must be loaded, because names are searched from it | ASE.txt |
| 64-bit DOSBox forks (DOSBox-X, Staging, ECE) | Probably not supported without changing the range: ASE is a 32-bit process and the default range assumes a 32-bit DOSBox *(inferred)* | Section 3.8 |

Known bugs (ASE.txt and the website, paraphrased):

* After adding or removing a party member, save and restart ASE.
* On stairs the game updates the coordinates before the level number. Cells on the wrong level get marked explored.
* Some map elements are wrong. Door types are tricky, and only one door type per cell can be drawn.
* Some item names can be wrong for generated items.
* After teleporting or editing, the game screen must be refreshed manually (for example by turning around).

## 3. How ASE gets the game state (exact method)

### 3.1 Finding DOSBox

1. **Find the window** (0x46e028): walk the top-level windows with `GetWindow(GW_HWNDFIRST/GW_HWNDNEXT)` and
   `GetWindowTextA`. Accept the first whose title contains the configured string (Delphi `Pos(title, text) > 0`).
2. **Attach** (0x46f378): `GetWindowThreadProcessId` → `OpenProcess(0x1F0FFF = PROCESS_ALL_ACCESS)`.
3. Log lines: `- Trying to find dosbox-window with title "%s"...`, `  - DOSBox-window and process found, process-id: %d,
   pid-handle: %d`.

### 3.2 Finding the party (anchor search)

```
names[1..6] := 11-byte strings read from the selected save file
               (EOB1: EOBDATA.SAV at offsets 2,245,488,731,974,1217  → stride 243)
               (EOB2: EOBDATA<n-1>.SAV at 22,367,712,1057,1402,1747 → stride 345)      ; 0x46efd8, tables 0x474368/0x474398
try LastFound[game] first (stored in ASE.dat, "$%x"; $1000000 = none)
addr := SearchStart (default $1000000)
while addr < SearchEnd (default $20000000):
    ReadProcessMemory(h, addr, buf, 0x1000)                ; no VirtualQueryEx: unreadable pages just fail
    for each i: if buf[i..i+10] == names[1] and buf[i+11] == 0:
        if VerifyParty(addr+i): anchor := addr+i; done   ; 0x46f3f8: read 0x800 bytes at anchor-nameOfs[1],
                                                          ;   compare all six names at the save-file offsets
    addr += 0x1000 - 0x20                                  ; 32-byte overlap
```

* Log lines: `- Searching memory for character names.`, `  - First character "%s" found at $%x, verifying
  others...`, `    - "%s" found.` / `    - Character "%s" not found!`, `- All characters found! Opening map window.`.
* On success (0x46fc28 onward), ASE runs these steps in order:
  * writes `Log.txt` (0x4714ac, lines `%-15s $%x`) with the host addresses of the characters, map, monsters and items;
  * saves `ASE.dat` (0x46e888);
  * loads `Blocks.dat` (0x46db34, called just before at 0x46fbd6), the item tables `Item_List.txt`, `Item_Name.txt`,
    `Item_Type.dat` and `Item_Subtype.dat` (0x46dc40), and the notes (0x46df74);
  * re-applies the item tweak if it is enabled;
  * finds the newest save (0x46d70c);
  * copies the selected slot's `ASE_<slot>\` into the working set (0x46d860);
  * reads the position (0x465ed8), hides the wizard and opens the map window.
* **Why one anchor is enough:** DOSBox keeps guest RAM in one contiguous host allocation. All ASE's targets lie within
  about 0x7800 bytes of the party array, so they are almost certainly statics in the game's data segment (DGROUP), at
  fixed distances for a given EXE build *(inferred)*. The party array in memory has the same layout as in the save file,
  apart from the save header.

### 3.3 Offset tables (relative to character 1's *name*, i.e. party record + 2)

| Table | Meaning | EOB1 | EOB2 |
|---|---|---|---|
| 0x4743c8 | position block | +0x646 | −0x783C |
| 0x4743d0 | map, 32×32 cells | −0x3CEE | −0x42AA |
| 0x4743d8 | bytes per cell | 9 | 10 |
| 0x4743e0 | monster array (30 entries) | −0x6B00 | −0x77E0 |
| 0x4743e8 | item array | −0x67B2 | −0x7440 |
| 0x4743f0 | item count | 500 | 600 |
| 0x4743f8 | item-type array | −0x4B92 | −0x519C |
| 0x474400 | item-type count | 57 | 64 |

Item-type counts match the game files: EOB1 `ITEMTYPE.DAT` (in `EOBDATA6.PAK`) holds 57×16 bytes and EOB2 holds 64×16.
The item arrays are larger than `ITEM.DAT`'s initial 448 / 434 records, leaving room for items created during play.

### 3.4 Structures and fields ASE actually reads

| Structure | Size | Fields used (offset) | Function |
|---|---|---|---|
| Position block | EOB1 5 B, EOB2 7 B | level = b0. Position word = b2–3 (EOB1) or b4–5 (EOB2), encoded **y·32 + x**. Direction = b4 (EOB1) or b6 (EOB2), 0–3. Other bytes are ignored. | 0x465ed8 |
| Map cell | 9 / 10 B × 1024 | bytes 0–3 = wall number of the N/E/S/W faces *(face order inferred)*. Remaining bytes unused. | 0x46737c |
| Monster | 28 / 30 B × 30 | +0 type, +2 block (u16), +0x0C HP max, +0x0E HP current (low bytes), +0x16 flags | 0x4664a4, 0x46b334/0x46b410 |
| Item | 14 B × 500/600 | +0 unidentified-name index, +1 identified-name index, +2 flags ($80 magical, $40 identified), +3 picture, +4 type, +5 sub-position, +6 block (u16), +8/+10 next/prev links *(inferred)*, +12 level, +13 value (plus or subtype). Same layout as `ITEM.DAT` records (column legend in ASE.txt). | 0x466e18, name builder 0x4667dc |
| Item type | 16 B × 57/64 | Allowed classes and hands-required bytes (written by the tweak) | 0x46ab54 |
| Party record | 243 / 345 B × 6 | names (verification), editor fields (§2.4) | 0x46f3f8, 0x462294 |

Validation in 0x465ed8: level must be 1–12 (EOB1) or 1–16 (EOB2), position ≤ 0x400 and direction < 4. Otherwise the
previous state is kept.

### 3.5 Refresh loop (`Main_TimerTimer` 0x46566c, every 200 ms)

1. Count down the Peek ticks. When they reach 0, request a redraw.
2. Re-attach (0x46f378) and re-verify the six names at the anchor (0x46f3f8). If either fails, show "Characters not
   found in memory! Closing ASE..." and quit (0x4655cc).
3. Find the DOSBox window again, call `GetWindowRect` and place the map window according to the docking mode.
4. Copy the previous buffers for change detection. Read the position block, validate it and mark cells explored
   (0x465ed8).
5. While the map window is visible: re-read and classify the map (0x46737c), apply fixes (0x467a80), then read
   monsters (0x4664a4) and items (0x466e18). Render the off-screen bitmap (0x468128), paint it, clear the redraw flag
   and update the title (0x465190).

Memory helpers: `ReadMem(addr,size)` 0x46e0e0/0x46e154 and `WriteMem` 0x46e1c8. Each read is a fresh
`ReadProcessMemory` into a dynamic array. Nothing is cached across ticks except ASE's own state.

### 3.6 Exploration model

* **Reveal rule** (0x46619c–0x4663ff): mark the party cell. For each of the four neighbours (offset table 0x474320,
  face table 0x47432c), mark the neighbour's **face toward the party**. Mark its **floor** only if the cell is walkable
  (walkable set at 0x46760c). There is no line-of-sight beyond one cell. Any change sets the dirty flag at 0x475c78.
* **Storage:** `Explored_NN.dat` per level is 5120 bytes = 32×32×5 bytes, indexed x-major: `(x−1)·160 + (y−1)·5 + k`.
  k = 0 means cell/floor seen and k = 1..4 means face seen *(face numbering inferred)*. It is saved at three points:
  on a level change (0x465e60, called from the state reader: save old level, load new), on Quit, and before each
  save-slot snapshot (§2.6). Load 0x465c70, save 0x465ad0. Only the visible level is held in memory.

### 3.7 Writes into game memory (all via `WriteProcessMemory`)

| Feature | Write | Evidence |
|---|---|---|
| Teleport (T) | The party position word in the position block becomes the cell under the mouse | 0x469420 |
| Identify all | Item flags byte (+2) gets bit $40 set, for every item | 0x467270 (`or byte [..],0x40`, stride 0xE) |
| Item usability tweak | For every item type, allowed-classes byte := $3F and required-hands byte := 0. Re-applied automatically after each successful search while the option is on. | 0x46ab54 (`mov byte [..],0x3f` / `0`, stride 0x10); call at 0x46fc5b |
| Weaken monsters | **EOB2 only.** For each live monster, HP (+0x0E) := 1 | 0x46b334 (returns early for EOB1) |
| Petrify monsters | For each live monster, flags (+0x16) gets bit $20 | 0x46b410 |
| Character editor | Stats, HP, AC, race, class, alignment, food, levels, XP, spell slots, inventory indexes | 0x463b1c, 0x4640d8 |

The monster writes rewrite the whole 30-entry array. They can race with the running game, a minor issue *(inferred)*.

### 3.8 Fragility, which matters only for the external tool

* It depends on exact data-segment distances, so it supports one build per game and English only.
* It brute-forces the address range instead of using `VirtualQueryEx`. A 32-bit host cannot read a 64-bit DOSBox
  above 4 GB *(inferred)*.
* Identical names in the save and elsewhere in memory could give false hits. The six-name check makes this unlikely.
* None of this applies to a native engine (section 8).

## 4. From wall bytes to map symbols

1. For each cell face, wall number w ≤ 100 maps to **element type = Blocks.dat[w × L + level − 1]**, where L = 12
   (EOB1) or 16 (EOB2). The table is hand-made per level. Doors 3–12 are mostly uniform. Mid-range numbers differ per
   level: w=36 is a stone portal on some levels and a chain or mounting device on others. Full decode in
   `ase_tables.txt` §4.
2. Post-processing (0x467a80 with neighbour helpers 0x467614/0x467694/0x467838):
   * orient doors and buttons by checking which neighbour is walkable;
   * floor objects (pressure plates, holes, teleporters) become cell symbols;
   * "wall corner fix";
   * hard-coded per-game, per-level cell overrides, from 0x467be7 on (not enumerated).
3. Illusionary walls are drawn as walls until explored, unless *Show ▸ Illusionary walls* is on. Bashable walls are
   handled the same way *(inferred from the shared toggle)*. The *Buttons* toggle hides wall buttons.
4. Monsters (EOB1 names from table 0x474518, e.g. Kobold, Leech, … Xanathar; EOB2 shows a generic "Monster"
   *(inferred)*) and items (name builder 0x4667dc composes "Potion of …", "Wand of …", "Ring of …", "+n", and
   "Mage/Cleric Scroll of …" from the subtype tables at 0x4745ec) are drawn only on explored cells.

**Consequence for us:** ASE's classification is a curated approximation. The engine itself knows each face's real wall
type and flags, the level's wall-mapping and decoration entries, and the script triggers. A native automap can
therefore be exact (section 8).

## 5. EOB1_Explorer and EOB2_Explorer

These are **offline level viewers and editors working on the game files**. They import no
`ReadProcessMemory`/`OpenProcess`, only `FindWindowA`, `GetWindowThreadProcessId` and `ShellExecuteA`, to start ASE (F11)
and the game (F12). Package text dated 16 Nov 2019.

| Area | Function |
|---|---|
| Map pane | Shows the MAZ grid with wall numbers. *Walls* group shows the 4 faces of the selected cell. In *Draw walls*, Ctrl+LMB paints and Ctrl+RMB picks. Position panel. View toggles: Monsters, Items, Events, Hints. Level combo. |
| Buttons | Load/Save MAZ, **Update MAZ**/Restore MAZ, **Update INF**/Restore INF, Load/Save script, *Restore all*. EOB1 writes back into `EOBDATA%d.PAK` and backs up to `EOB1_Backups\`. EOB2 writes loose files and backs up to `EOB2_Backups\`. |
| F1 Monsters & Items | Lists the level's monsters (index, name, position, type, …) and items |
| F2 Events / F3 Script | **INF decompiler/recompiler.** F9 parses the script; Ctrl+F9 parses and updates the INF. Error "Can not find label "%s" for trigger point %d!". INF files are written uncompressed (CPS method 0). |
| F4 Items | Item record editor (`ITEM.DAT`): names, flags (bits 0–5, Identified, Magical), type, picture, subtype, level, x/y. Item-type editor (`ITEMTYPE.DAT`): inventory slots (Quiver, Armor, Bracers, Backpack, Boots, Helmet, Necklace, Belt, Ring), usable by (Fighter, Mage, Cleric, Thief), AC bonus, damage vs small/large (dice), hands, action type, hand usability. |
| F5 Commands / F6 Help | Opcode reference and help |

**Script format** (`EOB1_Scripts/level1_example.txt`, 1,177 lines):

* A header block: `maze_name`, `vmp_vcn_name`, `palette_name`, `unknown_bytes_1`, `monster_1/2_compr`,
  `monster_1/2_name`, `unknown_bytes_2`.
* `M:` rows, `## | LT | XX,YY | S | D | TY | PI | PH | PA | WPN | DRP`: monster number, which of the level's two monster
  types, position, sub-position, direction, type, picture, phase, pause, weapon item, drop item.
* `D:` rows: decoration sets (`$EC` graphics file + rectangle file) and wall mappings (`$FB` wall-mapping index, wall
  type, decoration id, flag 1, flag 2).
* `T:` rows, `XX,YY | $MSK | label`. Mask bits: $08 on enter, $10 on leave, $20 put item, $40 get item, $80 throw item.
  EOB2 uses 16-bit masks.
* Events as labelled hex bytecode with inline string literals and `label_NNN` targets.
* The opcode names in `Commands.txt` run from E6 ENCOUNTER to FF SET_WALL. The IF operand names run from DA to FF:
  PARTY_VISIBLE, ROLL_DICE, HAS_CLASS, … comparison operators. Coordinates in the scripts are **0-based**, y·32 + x.
  ASE displays 1-based coordinates.

The readme examples remove the copy-protection event (event 1, `ENCOUNTER E6 0A`) and add a GIVE_XP event. The
website example adds a level 1 area with stairs to levels 3, 5, 7, 10 and 12, via `level1_example.maz` and `.txt`.

Engine-relevant notes from the Explorer readmes (paraphrased):

* **Saves hold the maps.** EOB1 keeps the maps and items in the save game, so edited MAZ or item data only shows in a
  new game. Edited event scripts take effect at once. This fits ASE backing up `LEVELS.TMP` together with the save.
* **PAK end offsets.** In about half of EOB1's version-1 PAK files the trailing end offset is garbage (seen in
  `EOBDATA2.PAK` and `EOBDATA4.PAK`, quoting the shikadi.net wiki). The game ignores it and uses file sizes hard-coded
  in the EXE, matching the `FileData[]` table described in `20-eob1-eob2-westwood-engine.md`. `EOBDATA4.PAK` holds the
  files for levels 4–6.
* Credits and references: shikadi.net modding-wiki pages for the PAK, maze and CPS formats; JackAsser and CFOU for
  format work; Unkillable Cat for the flag notes.

## 6. Data files in the package

| File | Format (verified) | Used by |
|---|---|---|
| `EOBn/Blocks.dat` | 101 × L bytes: wall number × level → element type (0–33). EOB1 1212 B, EOB2 1616 B. | ASE map builder |
| `EOBn/Hints_NN.txt` | ASCII, CRLF. Records of `#XX,YY` (1-based) / label (e.g. `10A`) / paragraph / blank line. 906 entries for EOB1 and 1,097 for EOB2. Derived from the SSI clue book. | Hints layer and tooltip |
| `EOBn/Item_Type.dat`, `Item_Subtype.dat` | Byte i = `ITEM.DAT` record i, byte +4 (type) and byte +13 (value). **Verified 448/448 (EOB1) and 434/434 (EOB2).** | Item naming *(purpose inferred)* |
| `EOBn/Item_Name.txt` | The `ITEM.DAT` name table (35-byte names; 95 for EOB1, 123 for EOB2), with lightly edited capitalisation | Item names |
| `EOBn/Item_List.txt` | One display name per item-array slot (500 / 434 lines) | Editor item list |
| `EOBn/Item_Type.txt` | Item-type index → name (256 lines) | Debug and dumps |
| `EOBn/Commands.txt` | Opcode → mnemonic list | Explorer F5 |
| `EOB1_MAZ/level1_example.maz` | Standard MAZ: `u16 32, u16 32, u16 4` + 4096 wall bytes | Explorer example |
| `EOB1_Scripts/level1_example.txt` | Explorer script (section 5) | Explorer example |
| `ASE.dat` (created at run time) | TStringList: game, two folders, DOSBox title, per-game search ranges and last-found address, cell size, docking, hide-title and show flags | `ase_tables.txt` §6 |
| `ASE\Explored_NN.dat`, `ASE\Notes.txt`, `ASE_<slot>\` (created) | §3.6; notes keyed `#%d,%2.2d,%2.2d` | §2.6 |
| `Log.txt`, `Monsters.txt`, `Items.txt`, `Level_NN.bmp` (created) | Debug outputs and export | §2.2 |
| `EOBn_Explorer_Notes.txt` | Unkillable Cat's notes: meaning of level flags, lock-pick percentages, class/race/sound indexes | Reference |
| `Tutorial/index.html` + 8 PNG | GOG setup: Setup GOG → GOG button → uncheck full screen → `normal3x` → start game → Start search | — |

## 7. Website `ase.zorbus.net` (all pages, paraphrased)

* **Main page:**
  * Describes ASE as an automapper for the DOS EOB1/EOB2 running in DOSBox. Current version 1.10 (12 May 2020).
    Contact `joonas@zorbus.net`.
  * Requirements: Windows XP+, DOSBox, EOB1 v1.7 or v1.9 and EOB2 v1.1, English only.
  * Changelog highlights:
    * 16 Nov 2019: the Explorer/editor tools and GOG cloud-save support.
    * 3 Mar 2020: hints proofread by Unkillable Cat, flag notes.
    * 12 May 2020: hint and map fixes reported by Lokadamus.
  * The page says ASE is included with Steam's *Forgotten Realms: The Archives – Collection One* (not verified).
  * Downloads, not fetched: `ase.zip`, `ase050.zip` (v0.5 from 2012), `saves1.zip`, `saves2.zip`, and
    `eobwikispaces.zip` (a ~40 MB mirror of the old EOB wiki).
  * Known bugs as in §2.7. Gallery captions: tooltips, usability tweak, search wizard, map with right-click menu,
    character editor, explorers.
  * Lists of game oddities:
    * EOB1: shortened ending, Burning Hands, an XP spot at L1 11,14, unreachable areas on several levels, the
      unofficial v1.9, a rust monster stuck in a wall on L9, an empty area on L12, the bonus-party code.
    * EOB2: some level-7 spells memorisable as 6th level, and the "Ressurection" typo.
  * Links: the author's other tools (ase3, gbc, u5 on `zorbus.net`), his roguelike *Zorbus*, HxD, JackAsser's file-format
    notes on Bitbucket, wikis, walkthroughs, ScummVM.
* **`/editor/`:** preview page for the EOB1 Explorer with three screenshots (events tab, monsters and items, item
  editor) and the level-1 stairs example.
* **`special.txt`:** a third-party compilation of the games' special quests (credited to *Otto von Chaos Ultra* and
  others).
* **`hex1.txt`, `hex2.txt`:** 1996 hex-editing guides by Marc Rene Delhalle. Their character offsets, class codes and
  race codes agree with ASE's editor tables.
* **`oystein_eob1.pdf`:** 31 pages with 113 images, PDF metadata author "fciop", created 2013-09-23. A player's annotated
  EOB1 map set:
  * a symbol legend (floor, door kinds, illusionary wall, pits, pressure pads, buttons, alcoves, portals, stairs,
    keyholes);
  * the party used;
  * per-level numbered notes and special quests.
  Text was recovered with a minimal ToUnicode decoder.

## 8. Integration into the rebuilt engine

### 8.1 Feature → data → availability

| ASE feature | Engine data needed | Natively available? | Implementation notes |
|---|---|---|---|
| Party marker, title coordinates | current level, block (y·32+x), direction | **Yes** (engine globals) | Exact, no polling. Fixes the stair-transition bug by updating on the atomic level-change event. |
| Wall/floor map | live maze (32×32×4 face bytes) | **Yes** | Use the runtime maze, not the MAZ file, so opened doors, moved walls and SET/CHANGE_WALL effects show. |
| Element classes (doors, buttons, levers, keyholes, stairs, portals, niches…) | wall-type flags per wall number; level wall mapping from INF `$FB` (wall type, decoration id, flags); script triggers | **Mostly.** Flags and mapping are native. "Teleporter", "pressure plate" and "stairs" need INF-script inspection or a small curated table. | Build our own per-face classifier plus an override table (the Blocks.dat idea, re-derived by us). Draw doors and buttons **per face**, which removes ASE's one-door-per-cell limit. |
| Illusionary / bashable walls | passable-but-solid-looking wall type; party crossing | **Yes** | Hide until the party crosses or bashes them. Option to show. |
| Exploration memory | per level 32×32 × (floor + 4 faces) bits | **No**: not in the original game *(inferred)* | Store in a save-game extension chunk, which removes ASE's slot-snapshot heuristics. 640 bytes per level as a bitfield. Keep ASE's reveal rule and optionally add a "seen in the 3-D view" rule. |
| Monsters on map / tooltip HP | monster array (type, block, sub-position, HP, flags) | **Yes** | EOB1 has no monster name text in game data. Use INF monster-shape names (e.g. `kobold`) or our own table. |
| Floor items | item array + name tables + identified flag | **Yes** | Respect the identified flag (unidentified names) to avoid spoilers. Exact names, which fixes ASE's naming bug. |
| Hints | hint text per cell | **No** (third-party content) | Optional loader for a user-supplied hint pack. Do **not** ship ASE's hint files without permission (section 9). |
| Notes | user text per cell | New feature | Same storage as exploration. Key (level, x, y). |
| Level names | a name per level | **No** (not in game data *(inferred)*) | Write our own names, or ask permission for ASE's. |
| Teleport, identify, usability tweak, character editor, weaken/petrify, reveal level | engine state | **Yes** | Debug/cheat console behind a developer or "cheats" option. The usability tweak can be a documented house rule. |
| Save backup/restore, maps per save | save system | **Yes** | Engine-level save slots with metadata (timestamp, comment, level, screenshot). |
| Export map | renderer | **Yes** | PNG per level; optional full-atlas export. |
| Rule book / clue book | GOG PDFs (if present) | External | Link only if the files exist next to the game. |
| Docking next to DOSBox | — | Not needed | In-engine automap screen or overlay, or a second SDL window in "classic ASE" mode. |

### 8.2 Suggested shape *(recommendation)*

* An `automap` module that subscribes to engine events: party moved, level changed, wall changed, item or monster
  changed, save and load.
* The module draws from a read-only engine API, never from raw memory.
* Element classification lives in data: our own per-game override table, versioned with the engine.
* The renderer supports two styles: the ASE look (procedural tiles, rotations) and an optional console-style automap,
  modelled on the Sega CD release's built-in map *(inferred; that version was not analysed here)*.

### 8.3 UX worth keeping

* **Reveal rule:** current cell plus neighbour faces. Cheap, intuitive and spoiler-safe.
* **Exploration bound to save slots**, so loading an old save also restores the matching map.
* **Hover tooltips** that combine monsters (with HP), items, hint text and the player's note for a cell.
* **Layer toggles** with single-key shortcuts, and **Peek** (Z): temporary, cumulative reveal without changing
  exploration.
* **Notes on cells** (A), shown as markers.
* **Title line** with party and cursor coordinates and the level name. It helps when following walkthroughs.
* **Map window controls:** zoom (PgUp/PgDn), docking modes, hide title.
* **Backups** with a timestamp and a free-text comment.
* **One-click export** of the level map.
* The confirmation prompts on destructive actions (explore/unexplore, restore, clear).

### 8.4 ASE problems to avoid

* The stair-transition mis-marking.
* One door type per cell.
* Wrong item names for generated items.
* Re-attaching and re-verifying names every tick.
* The need to "refresh" the game screen after edits. Natively, edits should trigger a redraw.

### 8.5 As built (Phase 6, 2026-11-14)

Phase 6 ([`9a-phase6.md`](9a-phase6.md)) built this plan natively; none of ASE's code, `Blocks.dat` or hint files are
used. The per-face classification comes from the executable's wall presets and the level's INF (wall mapping, doors,
the trigger scripts scanned for stairs, pits, teleporters, plates, spinners), so doors and buttons are drawn per face
(§8.4). Exploration is the reveal rule of §8.3 widened to the 3D view's cone (`9a` §4.3), kept per save slot in a
sidecar beside the saves (`<save>/automap/slot_NN.map`), not inside the game's save, which stays byte-identical. Item
names respect the identified flag; monsters show their hit points. The title names the level by number (no written
names of our own); hints are not shown. The cheats of §8.1 are debug tools behind `automap_debug=1`: character values,
heal, spells, identify, reveal, teleport on the level; a save made after them is marked. No textured style (built, then withdrawn by the owner on
2026-11-14). No ASE import.

## 9. Authorship, licence and permissions

| Item | Owner / origin | Licence found | Action |
|---|---|---|---|
| ASE program, Explorers, UX design | Joonas Hirvonen (ASE.txt; website) | **None.** No licence or permission text in the package (only Borland's RTL copyright string) or on the site. | We re-implement behaviour only; no code exists to reuse. Courtesy contact recommended. Ask before using the name "All-Seeing Eye" or copying its visual style closely. |
| `Blocks.dat`, per-level fixes, level names, `Item_List.txt`, EOB1 monster-name list | Joonas Hirvonen (curated data) | None | Re-derive our own from game data, or ask permission to reuse. |
| `Hints_NN.txt` (906 + 1,097 entries) | Text derived from **SSI's official clue book**, proofread by Unkillable Cat | None; underlying copyright belongs to the clue book's rights holder *(inferred)* | **Do not redistribute.** Offer an optional user-supplied hint pack, or write original hints. |
| `EOBn_Explorer_Notes.txt` | Unkillable Cat | None | Credit, and permission if quoted. |
| Website extras: `special.txt`, `hex1/2.txt`, `oystein_eob1.pdf` | Third parties (Otto von Chaos Ultra et al.; Marc Rene Delhalle, 1996; "fciop", 2013) | None | Reference only. |
| Contacts | `joonas.hirvonen@pp.inet.fi` (ASE.txt, 2020) and `joonas@zorbus.net` (website, likely current *(inferred)*) | — | Use the zorbus.net address first. |

Credits named by ASE: Unkillable Cat (hint proofreading, script flag notes) and Lokadamus (hint bug reports). The
Explorer readmes also credit JackAsser and CFOU (file-format work) and Unkillable Cat.

## Open questions

1. **Map anchor targets to engine symbols:** which variables in the `EOB.EXE` v1.7 / `START.EXE` v1.1 data segment
   (DGROUP) do the anchor-relative targets correspond to? This needs the DGROUP map from the engine analysis. It would
   confirm the 9/10-byte cell layout beyond the four wall bytes, and the unused position-block bytes (b1 in EOB1, b1–b3
   in EOB2).
2. **Face numbering:** the face order in map cells (N/E/S/W assumed) and the meaning of k = 1..4 in `Explored_NN.dat`
   (tables 0x474320/0x47432c) were not fully traced.
3. **Per-level fixes:** the hard-coded per-level corrections in 0x467a80 and the walkable set at 0x46760c were not
   enumerated. They are only needed to reproduce ASE's output exactly, not for a native automap.
4. **EOB2 monster names:** whether EOB2 tooltips show only a generic "Monster" (no EOB2 name table was found).
5. **Other builds:** whether the offsets hold for EOB1 v1.9 (unofficial), floppy builds, and EOB2 v1.0, German or
   Spanish. ASE claims English only; the DGROUP comparison in `20-eob1-eob2-westwood-engine.md` could answer this.
6. **Unread sources:** `ase050.zip` (v0.5) and the save packs were not downloaded, so earlier formats are unknown.
7. **Permissions:** the author's position on reusing the curated tables and the ASE name is unknown. No licence was
   found, so permission is needed before any reuse beyond ideas.
