# src/ — original engine code (GPL-3.0-or-later)

Modules (`docs/90-roadmap.md`, `docs/80-unified-engine.md`; the ones not yet written are planned):

* `platform/` — the platform layer of the native EOB1/EOB2 (`docs/98-phase4.md` §4.3, §4.5, §4.6): `pc/` the PC
  the programs run on (real-mode memory arena, PIT, PIC, VGA mode 13h, OPL2, keyboard, mouse, BIOS and DOS
  services, the sync events and the replay of the oracle's schedule), `rtl/` Borland's run-time library for the
  native programs (far heap, files, strings, `printf`, `exit`, the save records' codec), `include/` the DOS headers
  the game's C includes, `host/main.c` the Westwood host `ww_main` of EOB1/EOB2 (SDL3 window and Nuked-OPL3, or headless; `host/eob3_main.c` EOB3's `aesop_main`), `host/win_chrome.c`
  their Windows chrome after the owner's Civ64 port (the OS theme, the system menu's About box), `host/sdl_chrome.c`
  the other systems' (window icon, About box on Ctrl+F1, through SDL3), `host/res/` their icons
* `inspector/` — read-only game-state interface used by the automap and debug tools
* `automap/` — native plain/rotatable oblique automap and notes; original game materials decoded in memory
* `frontend/` — the one executable `eob` (`eob.c`: the launcher, `--play <game>`, `--detect`), the launcher
  (`launcher.c`; its drawing `ui.c`: round shapes, Source Sans 3 through stb_truetype, pictures; the games' title
  pictures from the player's own files `covers.c`), version detection by hashes (`detect.c`, `hashes.inc` from
  `tools/frontend/gen_hashes.py`), `eob.ini`
  (`settings.c`), the save manager and party transfer (`saves.c`), the games' names and icons (`games.c`)
  (`docs/9b-phase7.md`)
* `aesop/` — AESOP VM for EOB3, written from the public-domain AESOP manual; `res16.c` reads the retail AESOP/16
  `EYE.RES` (1.1, the 1995 CD) as GOG's converted one (`docs/10-aesop.md` §4.3a)
* `dualtarget/` — `dt.h`, the layer that lets the matching C of `../derived/dec/` compile both with the original
  Borland compilers (where it changes no byte) and with modern ones (host mode); `host/` declares Borland's
  run-time library for host mode, `check/` a minimal ISO C for the syntax check (`docs/97-phase3.md` WP15)

Code derived from the original game binaries belongs in `../derived/`, not here.
