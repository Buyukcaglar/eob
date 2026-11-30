# tools/

* `survey/` — survey scripts (Python 3, run with `python -I`)
* `re/` — analysis database tools (`docs/94-phase1.md`):
  * `image.py` — program model: MZ, relocations, FBOV segment table, overlays and their fixups, DGROUP, drivers
  * `cfg.py <program> [--hints file] [--gaps] [--unresolved] [--indirect] [--conflicts] [--functions]` —
    recursive-descent disassembly, C0 startup/exit tables, switch and jump tables, interrupt and mouse handlers, data
    in code, gap rules; `--indirect` lists every resolved indirect site with its targets; reads the hand-made hints
    `derived/re/<game>/<program>/hints.tsv` whose `sha1` row matches the program
  * `flow.py` — value flow of code pointers kept in memory: target sets of indirect calls and jumps (X2), used by
    `cfg.py`
  * `drivers.py` — graphics driver link tables: which game slot each driver exports or imports (cross-program edges)
  * `offsets.py <program>... [--tsv] [--list offset|constant|unsure]` — classify immediates, displacements and data
    words that could be offsets (X6); the rules are in its docstring. Words the rules leave unsure take the row of
    `derived/re/<game>/<program>/runtime.tsv`, if there is one
  * `worklist.py [--out file] [--build dir] [program...]` — the Phase 3 work list (WP11,
    `docs/data/phase3_worklist.tsv`): every game module with its size, functions, names, the modules calling it and
    called by it, the functions other programs share, and the X6 words still unsure in it (Y4's residue)
  * `unsure.py targets <targets.tsv> [program...]` / `unsure.py decide <targets.tsv> <trace.tsv>... [--write]` —
    run-time evidence for the unsure displacements (WP8): list them as targets for `oracle/optrace.py`, then class
    each executed one by the segment and registers it used (a table base or a field offset; a word only the field
    rule called a constant is listed too, and becomes an offset when it proves a table); `--write` merges the
    decisions into the `runtime.tsv` files
  * `propagate.py <program or dir>... [--write]` — names (WP8): library publics, hand-made `name` rows, ScummVM's
    INF opcode handlers and kyra.dat tables (`scummvm.py` reads the pinned ScummVM sources), ASE's party and map
    areas, and functions matched across the programs; `--write` writes `derived/re/<game>/<program>/names.tsv` and
    `derived/re/matches.tsv`
  * `ghidra/view.py import|export <program or dir>... [--project dir/name] [--analyse]` — the Ghidra view (WP9):
    `layout.py` places the database in one real-mode address space, `pyg.py` (run by the PyGhidra venv) builds the
    programs in `build/ghidra/eob/`; `export` writes names given in Ghidra back as `name` rows into `hints.tsv`
  * `coverage.py <program or dir>... [--gaps] [--data [N]] [--unresolved] [--tsv]` — coverage report (WP5): byte
    classes, data by evidence, provisional data runs, unresolved indirect sites (X2), unattributed segment words (X5)
  * `runcov.py <blocks.tsv>... <game dir> [--list N]` — check harness block traces against the database (exit
    criterion X3): every executed block must start on a decoded instruction and be covered by the decoded ones, and
    every executed indirect edge must be in its site's target set; several traces of one game report their union
  * `omf.py <file.LIB|.OBJ> [--publics]` — OMF object and library reader
  * `libmatch.py <program> [--compiler tcpp100|bcpp20|bcpp30|bcpp31] [--publics]` — find the Borland C0 and library
    modules in a program; the compiler is the one whose C0 matches at `0000:0000` (needs the original compilers'
    libraries in `external/`)
  * `dosapi_scan.py` (static DOS/BIOS/port survey → `docs/data/dosapi_*.tsv`)
* `build/` — the Phase 2 rebuild (`docs/96-phase2.md`):
  * `build.py [program...] [--check] [--no-emit] [--unsure const|offset] [--pad16] [--pad2] [--pad16r] [--twin16]
    [--variant ID] [--lib original] [--list]` — generate, assemble, link and compare with the original's SHA-1;
    `--check` also fails when the committed source in `derived/asm/` differs from what the database gives.
    `--pad16`/`--pad2` build the shiftable variants into `build/asm-pad16/` etc., `--pad16r` pads all but the
    overlays, `--twin16` is the timing twin of `--pad16` (each overlay 16 bytes longer, nothing moved);
    `--variant eob1-gog` builds GOG's `EOB.EXE` from the same
    source with its switch; `--lib original` links the committed source with the compiler's own library objects and
    C0 in place of the library modules (Y6). Every build writes `built.json` and `layout.json` beside its output
  * `emit.py <program>` — assembler source from the analysis database, one file per module, plus the link map;
    assembles every module and writes what UASM encodes otherwise as the original encoding (round trip). A
    `hints.tsv` row `object<TAB>addr<TAB>length<TAB>Type[count]<TAB>evidence` makes a table one datum: no label
    inside, a reference into it its label plus the distance (WP9). For readability (WP14), a row
    `comment<TAB>addr<TAB>text` writes `; text` before the line of that address (several rows in order; no `#` in
    the text), and `equ<TAB>addr<TAB>NAME<TAB>value<TAB>evidence` writes the immediate of the instruction at that
    address as `NAME`, defined `NAME equ value` at the module's top, when the immediate is that value (the I/O
    ports: `PIT_CH0`, `VGA_GC_INDEX` …)
  * `link.py <linkmap.json>` — OMF linker writing MZ programs as TLINK laid them out (segment order, alignment,
    groups, relocation order from the link map), and Borland's FBOV overlays: the overlays with their fixup lists,
    their stubs and the `_EXEINFO_` segment table
  * `dosrun.py <work dir> tcpp100|bcpp20|bcpp31 <command>...` — run commands of an original Borland toolchain
    (`external/`) in headless DOSBox-X, the work dir as C:, and print their output (the TLINK experiments)
  * `eob86.inc` — macros for encodings the assembler does not choose by itself
  * `build.py --dec [--pad16 ...]` — Phase 3: the program with its C modules (`derived/dec/<program>/modules.tsv`)
    compiled in place of their assembler, C0 and the library from the original objects, into `build/dec/`: the hash
    gate (Z1); with a pad, the shiftable build with a pad object before each C module, into `build/dec-pad16/` etc.
    A module's data file `<module>_d.asm` (WP8) stays linked until the module's C defines its data (state `c`).
    A module two programs share is one file in `derived/dec/<game>/common/`, listed in `common/uses.tsv` for each
    program module it is and compiled under that module's name (`dec_source`, `dec_job`)
* `dec/` — the Phase 3 matching decompilation (`docs/97-phase3.md`):
  * `cc.py <toolchain> <file.c>... [--flags "..."] [-I dir]... [--out dir]` — compile with TC++ 1.00, BC++ 2.0 or
    BC++ 3.1 in headless DOSBox-X, batched and cached by the hashes of compiler, flags, name, source and headers; as a
    library, a job may name the module it compiles for (the file's name in the work folder, which the compiler
    writes into the object: `SEG13_TEXT` for seg13)
  * `objdiff.py <program> <module> <file.c> <file.obj> [--func NAME] [--listing]` — compare a compiled module with
    the original's, function by function and data segment by segment, fixups by what they name; a module with a
    data file (WP8) is compared with both objects, the data with `<module>_d.obj`
  * `match.py <program> [module...] [--func NAME] [--listing]` — compile and compare in one step, with the
    toolchain and flags of `modules.tsv`; a common file is compared with the module its tags name
  * `scaffold.py <program> <module> [--out file.c] [--no-asm]` — the starting C file of a module (never overwrites
    one): externs with address tags, the data sized label by label with its assembler and the functions naming it
    (an `object` row's table declared with its type from `derived/dec/<game>/include/types.h`),
    each function with its tag, the Ghidra draft (`build/dec-draft/`) and the original's instructions; the dead
    cleanup after `exit` and fall-through labels stay in the function before them. Needs `build.py <program>` first
    (`labels.tsv`)
  * `classify.py [program...] [--functions] [--lib] [--write]` — WP3: compiled C or assembler for every function
    and game module, from the compilers' frames, register use and idioms, with each module's compiler signature
    (call cleanup, jumps to the next instruction, far returns) and its identity in the other programs →
    `docs/data/phase3_classes.tsv`; `--write` adds an `asm-origin` row for each assembler module to `modules.tsv`
  * `datapart.py <program> [--list] [--write]` — WP8: the owner of each data label (the modules naming it, in link
    order, data-only modules and word alignment; hand-made `dataowner` rows in `hints.tsv` override), and the
    overlays' place in the link order; `--write` puts the `module` rows that cut the data modules into
    `<module>_d.asm` data files into `hints.tsv`, between generated markers
  * `fields.py <program> [--stride N]... [--source TEXT] [--min K] [--tsv file]` / `fields.py <program> --check
    [--list]` — WP9: the base-plus-displacement accesses of the game's code per pointer source (a scaled index, a
    table address, a pointer in a global, a parameter or a local), the field tables that records come from;
    `--check` holds `derived/dec/<game>/include/types.h` and the `object` rows to the code: every access of a
    C-origin module into a table on a field, with the record's stride
  * `bssorder.py [--tc ...] names... | --check names... | --fit ...` — the order the compilers give uninitialised
    globals (TC++ 1.00 and BC++ 2.0: a hash of the name; BC++ 3.1: reverse definition order)
  * `lint.py [--host]` — Z4 (no address-generated names), the dual-target rules of `src/dualtarget/dt.h`
    (Borland keywords, `DT_PLATFORM` marks, `match:` comments) and, with `--host`, the clang check in host mode (Z5)
  * `status.py [--check]` — every game module with its state → `docs/data/phase3_status.tsv` (Z2); `--check` also
    holds `docs/data/phase3_residue.tsv` (WP10) to the `c+residue` modules
  * `handoff.py [--no-host]` — Phase 4's input (WP16) → `docs/data/phase4_handoff.tsv`: per game module its
    platform-bound functions (`DT_PLATFORM`; in assembler, the interrupt handlers), the interrupts it calls, its
    ports by name, its clang warnings in host mode per kind (the 16-bit assumptions) and its residue
  * `names.py check|sync [program...]` — the C's tagged names against the database's `name` rows in `hints.tsv`;
    `sync` writes them there (then `tools/re/propagate.py`). A common file's tags are its first program's; for the
    other program they are moved to its addresses through the two modules' generated assembler (`twin_map`)
* `oracle/` — the oracle harness (GPL-2.0-or-later: it imports Unicorn), see `docs/93-hle.md`:
  * `oracle.py run|view|record` — play a replay (`docs/92-replay-format.md`) and write its hashes; watch it in an
    SDL3 window; play live and record a replay. `run --trace-blocks` also writes `blocks.tsv`, every distinct basic
    block executed and every program image loaded (`blocktrace.py`; about 10 times slower). `run --rebuilt <build>`
    puts the programs `build/build.py` built there in place of the originals
  * `lockstep.py <replay> <build B> [--a <build A>] [--until TICK] [--from TICK] [--access TICK] [--values]
    [--resync N] [--tail]` — plays a replay against two builds and reports the first basic block where they part,
    keyed by program, module and offset (FBOV overlay buffers included), with the call chain; `--from` compares
    from a tick on, `--access` compares memory writes too, `--values` adds the values written to video memory, every
    byte written (with `--access`) and the registers of the BIOS and DOS calls (use it with `--from` near the
    failure: segment values differ legitimately), `--resync` goes on past harmless divergences, `--tail` shows how
    build B ends. Each process works in its own `build/lockstep/<pid>/`, so several can run at once
  * `optrace.py <targets.tsv> <out.tsv> <replay>...` — plays replays with the original programs and records, at
    each target instruction run (`re/unsure.py targets`), the segment and the base and index registers of its
    memory operand, FBOV overlay buffers included
  * `machine.py`, `hw.py`, `bios.py`, `dos.py` — CPU, virtual time, hardware, BIOS and DOS HLE; `replay.py` — the
    replay and hash formats; `viewer.py` — the SDL3 window and recorder
  * `autoplay.py <scenario> [--verify]` — generates a replay by playing a scripted scenario in the harness: input
    goes in as a replay delivers it, waits follow the screen (a region changes, then stays still) and the game's
    memory (party position, map, monsters), and `--verify` replays the result from power-on for the same hashes. A
    wait that the program cannot reach because it returned to DOS stops the run with an error.
    Scenarios are `scenarios/<name>.py` (→ `tests/replays/<name>.txt`); `scenarios/eoblib.py` holds the shared EOB1
    and EOB2 steps (character generation, camp, walking by the map, fights, save and load). Screenshots of each
    step go to `build/autoplay/<name>/`
  * `dosbox_ref.py` — headless DOSBox-X reference run with typed keys, reduced to distinct frames (`zmbv.py` decodes
    the capture); `compare_frames.py` — harness against DOSBox-X (exit criterion E3)
* `port/` — the Phase 4 native build of EOB1 and EOB2 (`docs/98-phase4.md`):
  * `build.py` — the native programs (one shared library per DOS program) and the hosts `eob1`/`eob2` into
    `build/port/bin/` (`--headless`: without SDL3); `native.py` the host compiler (clang; Apple's cc on macOS;
    `EOB_TARGET=<triple>` a cross build), SDL3 and MIDI flags per system
  * `hostcheck.py [--bundle FILE] [--steps A,B] [--skip A,B] [-j N]` — every check a machine without the oracle's
    tool chain can make, one result line a step (build, status, unit, port, aesop, cine, inspect, levels, automap,
    launcher, rules, package): what the VM and a Mac run (`docs/9d-phase10.md`); `bundle.py` writes the records
    bundle it needs (holds game files: never committed or published)
  * `sdl_build.py` — SDL3 from the pinned source release for a Linux whose own is older than 3.4
  * `package.py [--check]` — the system's package into `build/package/` (Windows zip, Linux `.tar.gz`, macOS
    `EOB64.app` zipped); `--check` unpacks it and runs it
  * `lower16.py` — the lowering pass: Borland's 16-bit integer semantics for the game's C; `probe16.py` its
    differential test against the original compilers in DOSBox-X (N3)
  * `check.py REPLAY... | --suite [-j N] [--reuse]` — the check against the oracle: the oracle's schedule replayed
    natively, every state digest, the OPL stream, the marks' frames and the written files compared (N4)
  * `run.py REPLAY [--window]` — a replay in free mode (its input at its ticks), compared loosely with the golden
    hashes; `--window` through the SDL3 front end
  * `status.py [--check]` — the residue table `docs/data/phase4_port.tsv` (N2)
* `vm/e2_vm.py` — runs the replay tests in a headless Debian VM under QEMU (second-machine check, exit criterion E2);
  `vm/port_vm.py [--arch arm64] [--dev] [--steps A,B]` runs `port/hostcheck.py` in the VM on the working tree
  (Phase 10; `--arch arm64`: a cross build run by qemu-user; `--dev`: the VM stays up, reached by ssh)
* `dosbox/` — pinned DOSBox-X configurations per variant (`<variant>.conf`, optional `.seed` and `.run`)
* `gamedir.py` — identify an installation against `tests/golden/versions.tsv`, materialise a pristine working copy
* `check_tree.py` + `hooks/pre-commit` — repository hygiene (enable with `git config core.hooksPath tools/hooks`)
* `external/` — the downloaded toolchain (ignored by git), pinned in `toolchain.lock`; check it with
  `python -I tools/check_toolchain.py --hash`
