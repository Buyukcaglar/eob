# tests/ — replays, golden hashes, unit tests (GPL-3.0-or-later)

* `run.py` — the test runner: unit tests, the hygiene check, then every replay against the target (`--update`
  rewrites the golden files; `--rebuilt <build>` runs the programs `tools/build/build.py` built there, and
  `--expect <build>` compares with an earlier `--rebuilt` run of another build instead of the golden files, a
  padded build against its timing twin; see its docstring)
* `replays/` — tick-stamped input recordings (`docs/92-replay-format.md`; no game data)
* `golden/` — expected hash streams of the replays (`<replay>.hashes`) and the version catalogue (`versions.tsv`)
* `unit/` — unit tests that need no game files except where noted (`test_gamedir.py` uses the configured installs)
* `local.cfg` — where your installations are (copy `local.cfg.example`; ignored by git); `EOB_<KEY>` environment
  variables override it

Tests read the game files from the user's own installation; nothing copyrighted is stored here.

```
python -I tests/run.py
```
