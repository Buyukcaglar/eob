# SPDX-License-Identifier: GPL-3.0-or-later
"""The check of the native AESOP VM against the oracle (docs/99-phase5.md §4.2, WP9).

    python tools/aesop/check.py ORACLE_OUT [--stub] [--context N] [--keep FILE]
    python tools/aesop/check.py --suite [NAME...] [--reuse] [-j N]

ORACLE_OUT is the output directory of `tools/oracle/oracle.py run <eob3 replay> --vm-trace` (vmtrace.txt and
vmsched.txt). The native VM (tools/aesop/vm.py's vmrun) runs the same program with the oracle's inputs delivered
at the same sync points, on a scratch copy of the game's SAVEGAME directory (ORACLE_OUT/native-root); the two VM traces
must agree line by line, and the files the native run writes must equal the oracle's (its overlay), apart from:
* time (the oracle's instruction count) and the results of natives the runtime declares void (whatever EAX held),
  also where a message hands such a value on: destroy_object returns the destroy handler's value, which is a void
  native's when that was the handler's last call (the line before);
* addresses, which differ by construction: values inside the oracle's DOS/4GW memory (1 MB .. 32 MB) and inside
  the native VM's arena are both written `P`.
Q3's other records are compared the same way: statics (`S index bytes`, an object's instance data after a
dispatch_event) byte for byte, where a differing byte may lie in a 4-byte window that is an address on both sides,
or be one the original's program never wrote (the oracle's `u` mask: the heap's old contents) and zero natively;
frames at the replay's marks (`K n sha1`, screen and DAC) exactly.
Prints the first difference with context; exit status 0 when the traces agree up to the end of the shorter one
and the native run used the whole schedule.
--suite (suite 'port', Q3): every AESOP replay in tests/replays (`run AESOP.EXE`; or the named ones) runs on the
oracle with the VM trace into build/tests/port-aesop/<name>/ (--reuse keeps an existing one), its hashes must equal
tests/golden/<name>.hashes, and then the check above; -j N replays at a time (default 1).
"""
import glob, os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import vm  # noqa: E402

VOID = set('''load_string load_resource copy_string string_force_lower string_force_upper beep pokemem diagnose notify
cancel drain_event_queue post_event send_event dispatch_event flush_event_queue flush_input_events init_interface
shutdown_interface set_mouse_pointer set_wait_pointer standby_cursor resume_cursor show_mouse hide_mouse lock_mouse
unlock_mouse getkey init_graphics draw_dot draw_line line_to draw_rectangle fill_rectangle hash_rectangle draw_bitmap
set_palette refresh_window wipe_window shutdown_graphics wait_vertical_retrace write_palette pixel_fade color_fade
light_fade release_window set_x1 set_x2 set_y1 set_y2 text_window text_style text_xy text_color text_refresh_window
home print sprint dprint aprint crout solid_bar_graph init_sound shutdown_sound load_sound_block sound_effect
play_sequence load_music unload_music set_sound_status thrash_cache magic_field do_dots do_ice read_save_directory
write_save_directory suspend_game resume_items resume_level change_level restore_items restore_level_objects
read_initial_items write_initial_tempfiles create_initial_binary_files launch close_transfer_file'''.split())
LINE = re.compile(r'^(\d+) (E|N|S|K) (.*)$')
CALL = re.compile(r'^(\w+)\((.*)\) = (-?\d+)$')


def is_ptr(v, native):
    u = v & 0xFFFFFFFF
    return (0x40000000 <= u < 0x44000000) if native else (0x00100000 <= u < 0x02000000)


def s32(v):
    v &= 0xFFFFFFFF
    return v - (1 << 32) if v & 0x80000000 else v


def parse(line, native):
    """One trace line as a tuple of fields, time dropped. Each value is (raw signed value, is address-like)."""
    if line.startswith('  dispatch_event'):
        return ('D', line.strip())
    m = LINE.match(line)
    if not m:
        return ('?', line)
    kind, rest = m.group(2), m.group(3)
    if kind == 'S':
        i, data, *u = rest.split()
        return ('S', int(i), None if data == '-' else bytes.fromhex('' if data == '.' else data),
                bytes.fromhex(u[0][1:]) if u else b'')
    if kind == 'K':
        return ('K',) + tuple(rest.split())
    if kind == 'E':
        i, msg, vec = rest.split()
        return ('E', i, msg, vec == '-1')
    c = CALL.match(rest)
    if not c:
        return ('N?', rest)
    name, args, res = c.groups()
    val = lambda x: (s32(int(x)), is_ptr(int(x), native))
    vals = tuple(val(x) for x in args.split(',')) if args else ()
    return ('N', name, vals, None if name in VOID else val(res))


def same_value(x, y):
    """Equal values, or both addresses (each in its own address space)."""
    return x == y or x is None or y is None or (x[0] == y[0]) or (x[1] and y[1])


def same_statics(x, y, untouched=b''):
    """x the oracle's bytes, y the native's: equal but for 4-byte windows that are addresses on both sides and
    bytes the original never wrote (untouched: the oracle's bit mask) that are zero natively"""
    if x is None or y is None or len(x) != len(y):
        return x == y
    i, n = 0, len(x)
    while i < n:
        if x[i] == y[i] or (y[i] == 0 and i >> 3 < len(untouched) and untouched[i >> 3] >> (i & 7) & 1):
            i += 1
            continue
        for j in range(max(0, i - 3), min(i, n - 4) + 1):
            if (is_ptr(int.from_bytes(x[j:j + 4], 'little'), False) and
                    is_ptr(int.from_bytes(y[j:j + 4], 'little'), True)):
                i = j + 4
                break
        else:
            return False
    return True


def same_line(x, y):
    if x[0] == y[0] == 'S':
        return x[1] == y[1] and same_statics(x[2], y[2], x[3])
    if x[0] != y[0] or x[0] != 'N':
        return x == y
    return (x[1] == y[1] and len(x[2]) == len(y[2]) and all(same_value(p, q) for p, q in zip(x[2], y[2])) and
            (x[3] is None or y[3] is None or same_value(x[3], y[3])))


def fresh_root(oracle_out):
    """The game's files as the oracle found them: a scratch copy of the SAVEGAME directory. The files the oracle
    wrote must come from the native run: those that existed before (SAVEGAME.DIR, a slot's files) keep their
    contents, since the game reads them first, and compare_files requires the run to have written them (by their
    modification times, set back here)."""
    root = os.path.join(oracle_out, 'native-root')
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(os.path.join(os.path.dirname(vm.RES), 'SAVEGAME'), os.path.join(root, 'SAVEGAME'))
    seeds = os.path.join(oracle_out, 'seeds')                 # the replay's seed files (TRANSFER.SAV, ...)
    if os.path.isdir(seeds):
        shutil.copytree(seeds, root, dirs_exist_ok=True)
    for d, _, files in os.walk(root):
        for f in files:
            os.utime(os.path.join(d, f), ns=(STALE_NS, STALE_NS))
    return root


STALE_NS = 315532800 * 10 ** 9                  # 1980-01-01: older than any write of the run


def compare_files(oracle_out, root):
    """The files the oracle wrote (its overlay) against the native run's."""
    out = []
    overlay = os.path.join(oracle_out, 'overlay')
    for d, _, files in os.walk(overlay):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), overlay)
            mine = os.path.join(root, rel)
            seed = os.path.join(oracle_out, 'seeds', rel)
            if (os.path.exists(seed) and open(seed, 'rb').read() == open(os.path.join(d, f), 'rb').read() ==
                    open(mine, 'rb').read()):
                continue                                      # a seed neither run changed
            if not os.path.exists(mine) or os.stat(mine).st_mtime_ns == STALE_NS:
                out.append('file %s: not written by the native run' % rel)
            elif open(os.path.join(d, f), 'rb').read() != open(mine, 'rb').read():
                out.append('file %s: differs' % rel)
    return out


def run_native(oracle_out, trace, stub=False, root=None, inspect=None):
    exe = vm.build()
    cmd = [exe, vm.RES, 'start', '--sched', os.path.join(oracle_out, 'vmsched.txt'), '--trace', trace]
    if inspect:
        cmd += ['--inspect-out', inspect]
    if os.path.exists(os.path.join(oracle_out, 'helpers.txt')):
        cmd += ['--helpers', os.path.join(oracle_out, 'helpers.txt')]
    if root:
        cmd += ['--root', root]
    if stub:
        cmd.append('--stub')
    if os.environ.get('EOB_AUTOMAP_TEST'):     # the automap exercised (docs/9a-phase6.md A6; tests/run.py --automap)
        cmd += ['--automap-test', os.environ['EOB_AUTOMAP_TEST']]
    r = subprocess.run(cmd, capture_output=True, text=True)
    return r.returncode, r.stderr


def compare(oracle_lines, native_lines, context=8):
    a = [parse(x, False) for x in oracle_lines]
    b = [parse(x, True) for x in native_lines]
    n = min(len(a), len(b))

    def same(i):
        if i == len(a) - 1 and a[i][0] == b[i][0] == 'D':     # the oracle's last run of dispatches is cut short
            return int(a[i][1].split('x')[-1]) <= int(b[i][1].split('x')[-1])
        if (a[i][0] == b[i][0] == 'N' and a[i][1] == 'destroy_object' and i and a[i - 1][0] == 'N' and
                a[i - 1][3] is None):                         # the handler's value: a void native's EAX
            return same_line(a[i][:3] + (None,), b[i])
        return same_line(a[i], b[i])

    for i in range(n):
        if not same(i):
            lo = max(0, i - context)
            out = ['first difference at line %d:' % (i + 1)]
            for j in range(lo, min(n, i + 3)):
                mark = '>' if j == i else ' '
                out.append('%s oracle %s' % (mark, oracle_lines[j][:300]))
                if not same(j):
                    out.append('%s native %s' % (mark, native_lines[j][:300]))
            return i, out
    return n, ['traces agree on %d lines (oracle %d, native %d)' % (n, len(a), len(b))]


ROOT = os.path.dirname(os.path.dirname(HERE))
SUITE_OUT = os.path.join(ROOT, 'build', 'tests', 'port-aesop')


def aesop_replays(names):
    out = []
    for path in sorted(glob.glob(os.path.join(ROOT, 'tests', 'replays', '*.txt'))):
        name = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8') as f:
            if not any(x.split()[:2] == ['run', 'AESOP.EXE'] for x in f):
                continue
        if not names or name in names:
            out.append((name, path))
    return out


def suite_one(name, path, reuse):
    out = os.path.join(SUITE_OUT, name)
    hashes = os.path.join(out, name + '.hashes')
    if not (reuse and os.path.exists(os.path.join(out, 'vmtrace.txt')) and os.path.exists(hashes)):
        r = subprocess.run([sys.executable, '-I', os.path.join(ROOT, 'tools', 'oracle', 'oracle.py'), 'run', path,
                            '--vm-trace', '--out', out], capture_output=True, text=True)
        if r.returncode or not os.path.exists(hashes):
            return name, False, 'oracle run failed: ' + (r.stderr or r.stdout).strip()[-300:]
    with open(hashes, 'rb') as f, open(os.path.join(ROOT, 'tests', 'golden', name + '.hashes'), 'rb') as g:
        if f.read() != g.read():
            return name, False, 'the oracle run differs from tests/golden/%s.hashes' % name
    r = subprocess.run([sys.executable, '-I', os.path.abspath(__file__), out], capture_output=True, text=True)
    lines = r.stdout.strip().splitlines()
    return name, r.returncode == 0, lines[0] if r.returncode == 0 and lines else '\n'.join(lines[-16:])


def suite(argv):
    reuse = '--reuse' in argv
    jobs = int(argv[argv.index('-j') + 1]) if '-j' in argv else 1
    names = [a for i, a in enumerate(argv) if not a.startswith('-') and (i == 0 or argv[i - 1] != '-j')]
    replays = aesop_replays(names)
    vm.build()                                      # once, before the parallel runs
    with ThreadPoolExecutor(jobs) as ex:
        results = list(ex.map(lambda r: suite_one(r[0], r[1], reuse), replays))
    for name, ok, detail in results:
        print('%-5s %-20s %s' % ('PASS' if ok else 'FAIL', name, detail))
    bad = sum(1 for r in results if not r[1])
    print('%d AESOP replays: %d pass, %d fail' % (len(results), len(results) - bad, bad))
    return 1 if bad or not results else 0


def main(argv):
    if not argv:
        raise SystemExit(__doc__)
    if argv[0] == '--suite':
        return suite(argv[1:])
    out = argv[0]
    context = int(argv[argv.index('--context') + 1]) if '--context' in argv else 8
    keep = argv[argv.index('--keep') + 1] if '--keep' in argv else os.path.join(out, 'vmtrace-native.txt')
    root = fresh_root(out)
    # --inspect: the inspector's views at each mark too, against the oracle's (its run with EOB_INSPECT set:
    # inspect.txt; tools/inspect/check.py, docs/9a-phase6.md exit criterion A1)
    ins = os.path.join(out, 'native.inspect') if '--inspect' in argv else None
    rc, err = run_native(out, keep, '--stub' in argv, root, ins)
    with open(os.path.join(out, 'vmtrace.txt'), encoding='utf-8') as f:
        ol = f.read().splitlines()
    with open(keep, encoding='utf-8') as f:
        nl = f.read().splitlines()
    i, report = compare(ol, nl, context)
    sys.stderr.write(''.join(x for x in err.splitlines(True) if 'stub ' not in x))
    print('\n'.join(report))
    files = compare_files(out, root)
    print('\n'.join(files) if files else 'files: the native run wrote what the oracle wrote')
    ok = i == min(len(ol), len(nl)) and 'schedule exhausted' in err and not files
    if ins:
        import importlib.util
        spec = importlib.util.spec_from_file_location('port_check', os.path.join(ROOT, 'tools', 'port', 'check.py'))
        port_check = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(port_check)
        vok, vlines = port_check.compare_views(ins, os.path.join(out, 'inspect.txt'))
        print('\n'.join(vlines))
        ok = ok and vok
    print('PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
