# Eye of the Beholder 64bit

*Eye of the Beholder* I, II and III (SSI / Westwood, 1991-1993, DOS) as one native 64-bit program: the original
engines rebuilt from their binaries and run without an emulator, with a launcher, an automap, a party-transfer
wizard and remappable keys.

**You need your own copy of the games** (for example the GOG releases). This repository and its releases contain no
game files and never will.

## Download

The Windows build is under [Releases](../../releases). Unpack it anywhere and start `eob.exe`. The launcher asks for
the folder of each game you own ("Find games in a folder...") and names what it found.

| Game | Supported version |
|---|---|
| Eye of the Beholder | 1.7 (the CD release; the GOG release holds the same files) |
| Eye of the Beholder II: The Legend of Darkmoon | 1.1 (GOG, English) |
| Eye of the Beholder III: Assault on Myth Drannor | GOG (AESOP/32) |

Other versions are recognised and named, but not played. Settings and saved games are kept beside `eob.exe`
(`eob.ini`, `save/`); your game folders are only read.

Keys the port adds: Alt+Enter for full screen, Tab for the automap; the others are listed, and can be changed, on the
launcher's Settings page. macOS and Linux builds are planned.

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
