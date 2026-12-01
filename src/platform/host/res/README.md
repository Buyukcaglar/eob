# src/platform/host/res/ — the native executables' icons

`eob1.ico`, `eob2.ico` and `eob3.ico` are the games' icons in the one executable `eob.exe` (Phase 7: resources
11, 12 and 13, the window's and the About box's icon of the game being played, `../win_chrome.c`). `eob.ico` is
resource 1, the executable's own icon and the launcher's (its window, About box and top bar), and the source of the
Linux package's `eob64.png` and the macOS bundle's `eob.icns` (`tools/port/package.py`): the owner's "Eye of the
Beholder Trilogy Icon" (2026-12-01), written by `tools/port/make_icon.py` (until then the three icons as one picture,
2026-11-27, and before that `eob1.ico`). `eob1.ico` and `eob2.ico` were cut from the owner's artwork "Classic Dungeon
Fantasy Icon Duo" (2026-11-13: the left medallion for EOB1, the right one for EOB2); `eob3.ico` is the owner's "Eye
of the Beholder III Icon" (2026-11-13). Each holds PNG images of 256, 128, 64,
48, 32, 24 and 16 pixels.
The artwork is the owner's; the GPL in `../../../../LICENSE` does not cover it, and the names and logos it shows
belong to their owners. `tools/port/build.py` (`build_resources`, `CAPTION`) compiles them into the executables on Windows.
The launcher also draws them (its top bar, the games at the left of Settings and Saves, a game's card when its title
picture cannot be read): `build_assets` puts each file's 256-pixel PNG into the executable on every system
(`src/frontend/ui.h`, `asset_icon`).
