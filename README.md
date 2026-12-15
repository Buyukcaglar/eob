# Eye of the Beholder Trilogy 64bit

*Eye of the Beholder* I, II and III (SSI / Westwood, 1991-1993, DOS) as one native 64-bit program: the original
engines rebuilt from their binaries and run without an emulator, with a launcher, an automap, a party-transfer
wizard and remappable keys.

**You need your own copy of the games** (for example the GOG releases). This repository and its releases contain no
game files and never will.

## Screenshots

Each game in its own window (Windows 11), with the party, the dungeon and a fight:

| Eye of the Beholder | Eye of the Beholder II | Eye of the Beholder III |
|---|---|---|
| ![Eye of the Beholder](docs/images/eob1.png) | ![Eye of the Beholder II: The Legend of Darkmoon](docs/images/eob2.png) | ![Eye of the Beholder III: Assault on Myth Drannor](docs/images/eob3.png) |

The launcher: the games it found, each game's settings, the saved games and the party transfer between the games.

| Games | Settings |
|---|---|
| ![The launcher's Games page](docs/images/launcher-games.png) | ![The launcher's Settings page](docs/images/launcher-settings.png) |
| **Saves** | **Transfer** |
| ![The launcher's Saves page](docs/images/launcher-saves.png) | ![The launcher's Transfer page](docs/images/launcher-transfer.png) |

The automap's oblique view (Tab, then T), drawn with the art of your own game files:

| Eye of the Beholder | Eye of the Beholder II |
|---|---|
| ![The oblique automap of a level of Eye of the Beholder](docs/images/automap-eob1.png) | ![The oblique automap of the forest in Eye of the Beholder II](docs/images/automap-eob2.png) |

## Download

The builds are under [Releases](../../releases), one file per system:

| System | File | Start |
|---|---|---|
| Windows 10 or 11, 64-bit | `EOB64-v<version>-Windows-x64.zip` | unpack anywhere, `eob.exe` |
| macOS 12 or later, Apple silicon and Intel | `EOB64-v<version>-macOS-universal.zip` (signed and notarised) | unpack, `EOB64.app` |
| Linux x86-64 | `EOB64-v<version>-Linux-x64.tar.gz` (carries its own SDL3) | unpack, `./eob` (its `README.txt` adds a menu entry) |

The launcher asks for the folder of each game you own ("Find games in a folder...") and names what it found.

| Game | Supported version |
|---|---|
| Eye of the Beholder | 1.7 (the CD release; the GOG release holds the same files) |
| Eye of the Beholder II: The Legend of Darkmoon | 1.1, English (the CD release and the GOG release) |
| Eye of the Beholder III: Assault on Myth Drannor | 1.1 (the CD release, on its 16-bit AESOP, and the GOG release, AESOP/32) |

The CD releases are those of SSI's 1995 compilation CD of the three games. Other versions are recognised and named,
but not played. Settings and saved games are kept beside the program (`eob.ini`, `save/`), or in your own folder when
the program's folder cannot be written (on macOS always: `~/Library/Application Support/EOB64`); your game folders
are only read.

Keys the port adds: Alt+Enter for full screen, Tab for the automap, F12 for a quick-save; the others are listed, and
can be changed, on the launcher's Settings page under Keys. There each game chooses a key scheme: **Original** (the
games' own keys: the arrows and the keypad) or **WASD** (W and S forward and back, A and D step aside, Q and E turn),
or one of your own: a change to a template makes your copy of it, which you can rename; the three games share your
schemes. The letters of WASD move the party only in the dungeon, so names and save titles are still typed with
them. A Linux ARM64 build is in preparation.

**The automap** (Tab) has two views, and T switches between them: the plain map, and an oblique one that shows the
level from above at an angle, drawn with the wall and floor art of your own game files. Q and E turn the oblique view by
90 degrees, the mouse wheel or PgUp and PgDn zoom, the arrow keys move the map, Home returns to the party, and F1 lists
all the keys. The panel beside the game shows the view you chose last.

During play the games ask for a word from their manual, as the originals did. If you do not have the manual at hand, turn on
**Disable Copy Protection** for the game on the Settings page (off by default): the question is then left out.

### Game launchers

The release suits the launchers that install ports from GitHub releases: each package's name carries the system
and the processor, and `recomplauncher.json` inside it describes the three games for
[RecompLauncher](https://recomplauncher.com/) (start a game directly with its own folder:
`eob.exe --play eob1|eob2|eob3 --game=DIR`). [Quiver](https://quiverlauncher.com/) and
[Decomp Buddy](https://decompbuddy.com/) install it from the release; `launcher/launcher.json` and
`launcher/setup.ps1` are for [sp00nznet's recomp-launcher](https://github.com/sp00nznet/recomp-launcher); the
`.recomp.json` lists the trilogy on [recomp.board](https://recomp.fyi/).

## What is in this repository

| Path | Content | Licence |
|---|---|---|
| `docs/` | survey, design notes and the plan of each phase (start at [`docs/00-README.md`](docs/00-README.md)) | GPL-3.0-or-later |
| `tools/` | analysis, build and test tools | GPL-3.0-or-later |
| `src/` | the project's own engine code: platform layer, launcher, automap, inspector, AESOP VM | GPL-3.0-or-later |
| `tests/` | replay scripts, golden hashes, unit tests (no game data) | GPL-3.0-or-later |

The code derived from the games' own executables (the reassembly and the decompiled C the programs are built from)
is not part of this repository: it is a derivative of the rights holders' work, which the project cannot license. The
tools here produce it from your own copy of the games; the documents call it `derived/`. This tree is published from
the private development repository by `tools/public_tree.py`.

## Licence

The project's own work is licensed under the GNU General Public License v3.0 or later ([`LICENSE`](LICENSE)).
Third-party code keeps its own notices. *Eye of the Beholder* and all game data are the property of their rights
holders.
