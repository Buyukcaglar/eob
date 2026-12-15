# SPDX-License-Identifier: GPL-3.0-or-later
"""The native build of EOB1 and EOB2 (docs/98-phase4.md WP1).

Usage: python -I tools/port/build.py [program ...] [--jobs N] [--clean] [--compile-only] [--list]

Programs: eob1/start, eob1/intro, eob1/eob, eob2/start, eob3/chgen (default: all) and the host eob, the one
executable of all three games (docs/9b-phase7.md: the Westwood host, the AESOP VM with EOB3's natives, the
launcher; eob1, eob2, eob3 and eob3pc name it too).

For each program module (derived/asm/<program>/linkmap.json's game modules), the C is:
  * derived/dec/<program>/<module>.c, derived/dec/<game>/common/ or derived/dec/ww/ (uses.tsv) when modules.tsv
    says c, c-code or c+residue (tools/build/build.py dec_source);
  * otherwise derived/port/<program>/<module>.c, derived/port/<game>/common/ or derived/port/ww/ (uses.tsv): the
    assembler's C (section 4.4);
  * the library's objects and C0 are replaced by the platform's run-time library (src/platform/rtl/).
Each game file goes through tools/port/lower16.py (types, preprocessing, Borland's integer semantics) into
build/port/<program>/src/, then the host compiler; the program becomes the shared library
build/port/bin/<game>_<program>.dll (.so) with the run-time library linked in. The executable build/port/bin/eob.exe
holds the platform (src/platform/pc/, src/platform/host/), the VM (src/aesop/) and the front end (src/frontend/).
Objects are cached by
the SHA-1 of their inputs.
"""
import concurrent.futures, glob, hashlib, json, os, re, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'build')]
import lower16  # noqa: E402
import native  # noqa: E402

DEC = os.path.join(ROOT, 'derived', 'dec')
PORT = os.path.join(ROOT, 'derived', 'port')
ASM = os.path.join(ROOT, 'derived', 'asm')
OUT = os.path.join(ROOT, 'build', 'port')
PLAT = os.path.join(ROOT, 'src', 'platform')
DT = os.path.join(ROOT, 'src', 'dualtarget')
PROGRAMS = ['eob1/start', 'eob1/intro', 'eob1/eob', 'eob2/start', 'eob3/chgen']
DEC_STATES = ('c', 'c-code', 'c+residue')
VERSION = 'p1'


def read_tsv(path):
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            line = line.rstrip('\r\n')
            if line and not line.startswith('#'):
                out.append(line.split('\t'))
    return out


def modules(pid):
    """the program's game modules in link order (no library objects, no C0, no data files)."""
    with open(os.path.join(ASM, *pid.split('/'), 'linkmap.json'), encoding='utf-8') as fh:
        lm = json.load(fh)
    out = []
    for o in lm['objects']:
        name = os.path.splitext(os.path.basename(o))[0]
        if name.startswith('lib_') or name == 'c0' or name.endswith('_d') or name in out:
            continue
        out.append(name)
    return out


def common_file(base, game, pid, module):
    """the shared file of a program module: <base>/<game>/common/ (uses.tsv: file, program, module), else
    <base>/ww/ (uses.tsv: file, game/program, module; the modules EOB1 and EOB2 share, docs/9b-phase7.md
    section 4.6)"""
    for f, prog, mod in read_tsv(os.path.join(base, game, 'common', 'uses.tsv')):
        if '%s/%s' % (game, prog) == pid and mod == module:
            return os.path.join(base, game, 'common', f)
    for f, prog, mod in read_tsv(os.path.join(base, 'ww', 'uses.tsv')):
        if prog == pid and mod == module:
            return os.path.join(base, 'ww', f)
    return None


# modules replaced by the platform (docs/98 section 4.4): Borland's overlay manager and its data, OVRHP's one retf
# (EOB1's code2, CHGEN's code4), CHGEN's READU and WRITEU (code2, code3: a jump to the library's ___read, ___write)
REPLACED = {'ovrdata', 'ovrcode', 'code2', 'code3', 'code4'}
# the graphics drivers each program links (Phase 4 section 2: the VGA path; Phase 8 section 4.3, docs/9c-phase8.md:
# the EGA, CGA and Tandy drivers too; loadDriver binds the one the game's choice names)
DRIVERS = {'eob1/intro': ['eob1/mcga', 'eob1/ega', 'eob1/cga', 'eob1/tga'],
           'eob1/eob': ['eob1/mcga', 'eob1/ega', 'eob1/cga', 'eob1/tga'],
           'eob2/start': ['eob2/mga', 'eob2/xga'],
           'eob3/chgen': ['eob2/mga']}  # CHGEN's MGA.OVL is EOB2's, byte for byte


def empty_module(pid, module):
    """a module whose segments hold no bytes (EOB.EXE seg19): nothing to write in C."""
    path = os.path.join(ASM, *pid.split('/'), module + '.asm')
    if not os.path.exists(path):
        return False
    with open(path, encoding='utf-8') as fh:
        sizes = re.findall(r'^; [0-9a-f]{4}:[0-9a-f]{4}-[0-9a-f]{4}, (\d+) bytes', fh.read(), re.M)
    return bool(sizes) and all(x == '0' for x in sizes)


def sources(pid):
    """[(module, path, kind)] kind 'dec' (the matching C) or 'port' (the assembler's C); missing ones path None."""
    game = pid.split('/')[0]
    states = {r[0]: r[1] for r in read_tsv(os.path.join(DEC, *pid.split('/'), 'modules.tsv'))}
    out = []
    for m in modules(pid):
        st = states.get(m, 'asm')
        if m in REPLACED or (st not in DEC_STATES and empty_module(pid, m)):
            continue
        if st in DEC_STATES:
            own = os.path.join(DEC, *pid.split('/'), m + '.c')
            p = own if os.path.exists(own) else common_file(DEC, game, pid, m)
            out.append((m, p, 'dec'))
        own = os.path.join(PORT, *pid.split('/'), m + '.c')
        p = own if os.path.exists(own) else common_file(PORT, game, pid, m)
        if p or st not in DEC_STATES:
            # a residue's C beside the module's matching C (CHGEN's far tables) is an object of its own
            out.append((m + '_res' if st in DEC_STATES else m, p, 'port'))
    for d in DRIVERS.get(pid, ()):
        p = os.path.join(PORT, *d.split('/'), 'driver.c')
        out.append(('driver_' + d.split('/')[1], p if os.path.exists(p) else None, 'port'))
    return out


def include_dir(game):
    """build/port/inc/<game>/: the game's headers, dt.h and the port's Borland headers, types rewritten."""
    d = os.path.join(OUT, 'inc', game)
    lower16.rewrite_headers(os.path.join(DEC, game, 'include'), d)
    lower16.rewrite_headers(DT, d)
    pinc = os.path.join(PLAT, 'include')
    lower16.rewrite_headers(pinc, d)
    lower16.rewrite_headers(os.path.join(pinc, 'sys'), os.path.join(d, 'sys'))
    for g in [game] + sorted({v.split('/')[0] for k, vs in DRIVERS.items() if k.startswith(game + '/') for v in vs} -
                             {game}):
        pg = os.path.join(PORT, g, 'include')        # the port's headers, and those of the drivers it links
        if os.path.isdir(pg):
            lower16.rewrite_headers(pg, d)
    return d


def digest(paths, extra=''):
    h = hashlib.sha1((VERSION + extra).encode())
    for p in paths:
        with open(p, 'rb') as fh:
            h.update(fh.read())
    return h.hexdigest()


def sync_names(game):
    p = os.path.join(PORT, game, 'sync.txt')
    if not os.path.exists(p):
        return []
    with open(p) as fh:
        return [l.strip() for l in fh if l.strip() and not l.startswith('#')]


def program_hooks(pid):
    """[(function, id[, 'skip'])]: the safe points of a program (derived/port/<game>/hooks.tsv, rows program<TAB>function<TAB>id
    [<TAB>skip]; docs/9c-phase8.md section 4.6), where lower16 puts rtl_hook(id) at the function's start."""
    game, prog = pid.split('/')
    return [(r[1], int(r[2])) + tuple(r[3:]) for r in read_tsv(os.path.join(PORT, game, 'hooks.tsv')) if r[0] == prog]


def build_game_file(pid, module, src, inc, sync):
    """lower and compile one game file; returns (obj, warnings) or raises."""
    tag = pid.replace('/', '_')
    with open(src, encoding='utf-8') as fh:
        text = fh.read()
    hooks = [h for h in program_hooks(pid)
             if re.search(r'^[^\n;(){}]*\b%s\s*\([^;{}]*\)\s*\n\{\n' % re.escape(h[0]), text, re.M)]
    sdir = os.path.join(OUT, tag, 'src')
    odir = os.path.join(OUT, tag, 'obj')
    os.makedirs(sdir, exist_ok=True)
    os.makedirs(odir, exist_ok=True)
    hdrs = sorted(glob.glob(os.path.join(inc, '*.h')) + glob.glob(os.path.join(inc, 'sys', '*.h')))
    key = digest([src] + hdrs + [os.path.join(HERE, 'lower16.py')], '\0'.join(sync) + ' '.join(native.CFLAGS + native.DATA_FLAGS) +
                 repr(hooks))
    obj = os.path.join(odir, module + '.o')
    stamp = obj + '.key'
    if os.path.exists(obj) and os.path.exists(stamp) and open(stamp).read() == key:
        return obj, []
    low = os.path.join(sdir, module + '.c')
    warns = lower16.run(src, low, [inc], ['DT_PORT'], sync, cc=native.cc(), target=native.TARGET or native.CROSS, hooks=hooks)
    err = native.compile_obj(low, obj, ['-nostdlibinc', '-DDT_PORT', '-I', inc, '-fvisibility=hidden', '-w',
                                             '-fno-zero-initialized-in-bss'] + native.PIC + native.DATA_FLAGS,
                             host_lib=False)
    with open(stamp, 'w') as fh:
        fh.write(key)
    return obj, warns


def build_program(pid, jobs, compile_only=False):
    game = pid.split('/')[0]
    inc = include_dir(game)
    sync = sync_names(game)
    srcs = sources(pid)
    missing = [m for m, p, k in srcs if p is None]
    objs, warns, fails = [], [], []
    with concurrent.futures.ThreadPoolExecutor(jobs) as ex:
        futs = {ex.submit(build_game_file, pid, m, p, inc, sync): (m, p) for m, p, k in srcs if p}
        for f in concurrent.futures.as_completed(futs):
            m, p = futs[f]
            try:
                o, w = f.result()
                objs.append(o)
                warns += w
            except SystemExit as e:
                fails.append('%s (%s): %s' % (m, os.path.relpath(p, ROOT), e))
    for w in warns:
        print(w)
    for x in fails:
        print('FAILED ' + x)
    print('%s: %d files compiled, %d failed, %d modules without C: %s' % (
        pid, len(objs), len(fails), len(missing), ' '.join(missing)))
    if fails or missing or compile_only:
        return False
    return link_program(pid, sorted(objs))


# ---- the program library: the game's objects, the residue's BSS, the run-time library --------------------------
RTL = os.path.join(PLAT, 'rtl')
PCDIR = os.path.join(PLAT, 'pc')
HOSTDIR = os.path.join(PLAT, 'host')
BIN = os.path.join(OUT, 'bin')


def build_host_c(src, obj, extra=(), headers=()):
    """compile one file of the platform (host C, the host's C library) unless its object is current."""
    hdrs = sorted(glob.glob(os.path.join(PCDIR, '*.h')) + glob.glob(os.path.join(RTL, '*.h'))) + list(headers)
    if native.DATA_FLAGS:               # image.c then leaves the library's read-only data alone
        extra = list(extra) + ['-DRTL_DATA_FLAGS']
    key = digest([src] + hdrs, ' '.join(list(extra) + native.CFLAGS))
    stamp = obj + '.key'
    if os.path.exists(obj) and os.path.exists(stamp) and open(stamp).read() == key:
        return obj
    native.compile_obj(src, obj, list(extra) + native.PIC + ['-Wall', '-Wno-unused-function'])
    with open(stamp, 'w') as fh:
        fh.write(key)
    return obj


def rtl_objects():
    return [build_host_c(f, os.path.join(OUT, 'rtl', os.path.basename(f)[:-2] + '.o'))
            for f in sorted(glob.glob(os.path.join(RTL, '*.c')))]


def bss_residue(pid):
    """[(name, bytes)] of the _BSS pieces that stay assembler in the matching build (docs/data/phase3_residue.tsv,
    build.py dec_bss_residue): the C defines no _BSS there, so the native build defines each label of the piece.
    The C's own declarations give the types; the definition only has to be large enough, so it is a byte array of
    twice the original's size (a far pointer of 4 bytes is 8 here)."""
    out = []
    for row in read_tsv(os.path.join(ROOT, 'docs', 'data', 'phase3_residue.tsv')):
        if len(row) < 5 or row[0] != pid or row[2] != '_BSS' or row[4] != 'c':
            continue
        path = os.path.join(ASM, *pid.split('/'), row[1] + '_d.asm')
        inside, name, size = False, None, 0
        with open(path, encoding='utf-8') as fh:
            for line in fh:
                t = line.split(';')[0].strip()
                if t == '_BSS SEGMENT':
                    inside = True
                    continue
                if not inside:
                    continue
                if t == '_BSS ENDS':
                    break
                parts = t.split()
                if len(parts) == 3 and parts[1] == 'label':
                    if name:
                        out.append((name, size))
                    name, size = parts[0], 0
                elif parts and parts[0] in ('db', 'dw', 'dd') and 'dup' in t:
                    n = t.split(None, 1)[1].split('dup')[0].strip()
                    n = int(n[:-1], 16) if n.lower().endswith('h') else int(n)
                    size += n * {'db': 1, 'dw': 2, 'dd': 4}[parts[0]]
        if name:
            out.append((name, size))
    return [(n[1:] if n.startswith('_') else n, sz) for n, sz in out]


def pointer_labels(pid):
    """(wide, arrays): the residue labels whose C declaration (derived/dec, derived/port) holds a pointer (a '*', a
    function pointer, or a record of types.h with a pointer field; their host size differs from the original's), and
    those declared as arrays (the host's ABI aligns an array of 16 bytes or more to 16, and its compiler counts on
    it)."""
    game, prog = pid.split('/')
    types = os.path.join(DEC, game, 'include', 'types.h')
    ptr_types = set()
    if os.path.exists(types):
        text = re.sub(r'/\*.*?\*/', '', open(types, encoding='utf-8').read(), flags=re.S)
        for body, name in re.findall(r'typedef struct \w*\s*\{(.*?)\}\s*(\w+)\s*;', text, flags=re.S):
            if '*' in body or '(' in body:
                ptr_types.add(name)
        changed = True
        while changed:
            changed = False
            for body, name in re.findall(r'typedef struct \w*\s*\{(.*?)\}\s*(\w+)\s*;', text, flags=re.S):
                if name not in ptr_types and any(re.search(r'\b%s\b' % t, body) for t in ptr_types):
                    ptr_types.add(name)
                    changed = True
    names = {n for n, _s in bss_residue(pid)}
    wide, arrays = set(), set()
    recs = {n: (s, ptrs) for n, s, ptrs in record_types(game)}
    elems = {}                  # name: (original size, host size, original offsets of the pointers, count or None)
    files = glob.glob(os.path.join(DEC, game, prog, '*.c')) + glob.glob(os.path.join(PORT, game, prog, '*.c')) + \
        glob.glob(os.path.join(PORT, game, 'common', '*.c')) + glob.glob(os.path.join(PORT, 'ww', '*.c'))
    for f in files:
        for line in open(f, encoding='utf-8', errors='replace'):
            if 'extern' not in line:
                continue
            decl = re.sub(r'/\*.*?\*/', '', line).strip()
            m = re.match(r'extern\s+(.*?)\s*;', decl)
            if not m:
                continue
            body = m.group(1)
            fp = re.search(r'\(\s*(?:FAR\s*)?\*\s*(?:FAR\s*)?(\w+)\s*(?:\[[^\]]*\]\s*)*\)\s*\(', body)
            if fp:
                name, ptr = fp.group(1), True        # a function pointer
                dims = re.findall(r'\[\s*(\w*)\s*\]', fp.group(0))
                if name in names and name not in elems:
                    elems[name] = (4, 8, [0], count_of(dims))
            elif '(' in body:
                continue                            # a function's prototype
            else:
                d = re.search(r'(\w+)\s*(?:\[[^\]]*\]\s*)*$', body)
                if not d:
                    continue
                name = d.group(1)
                ids = re.findall(r'[A-Za-z_]\w*', body)
                ptr = '*' in body or any(i in ptr_types for i in ids)
                dims = re.findall(r'\[\s*(\w*)\s*\]', body)
                # the largest extent any declaration gives (EOB2's thrownItemShapes[13] in ovl13 runs on into
                # thrownLargeShapes, where ovl01 indexes it with a spell's type 9: Fireball; ovl01/ovl06 say [9])
                old = elems.get(name, (0, 0, 0, None))[3]
                if name in names and ptr and '*' in body and old is not None and (count_of(dims) or 0) > old:
                    elems[name] = (4, 8, [0], count_of(dims))
                if name in names and ptr and elems.get(name, (0, 0, 0, None))[3] is None:
                    if '*' in body:
                        elems[name] = (4, 8, [0], count_of(dims) or COUNTS.get((pid, name)))
                    else:
                        rt = [i for i in ids if i in recs]
                        if rt:
                            s, ptrs = recs[rt[0]]
                            elems[name] = (s, s + 4 * len(ptrs), ptrs, count_of(dims) or COUNTS.get((pid, name)))
                if name in names and re.search(r'\[\s*\w+\s*\]', body):
                    arrays.add(name)
            if name in names and ptr:
                wide.add(name)
    pointer_labels.elems = elems
    return wide, arrays


# element counts of residue arrays whose declarations leave them out (extern EoBCharacter party[])
COUNTS = {('eob1/eob', 'party'): 6, ('eob2/start', 'party'): 6,
          ('eob1/eob', 'itemIconShapes'): 90, ('eob2/start', 'itemIconShapes'): 113,  # [89] / [112]: the hand's
          ('eob2/start', 'faceShapes'): 50, ('eob2/start', 'magicShapes'): 17}


def count_of(dims):
    """the element count of an array declarator's dimensions (['18'], ['2', '9']), None when one is open or not a
    number; 1 for no dimensions"""
    n = 1
    for d in dims:
        try:
            n *= int(d, 0)
        except ValueError:
            return None
    return n


def record_types(game):
    """[(type, size, [offsets of its far pointers])] of the records of types.h with pointer fields, in the original's
    layout (the offset comments; DT_SIZE gives the size): the table of dt_records (src/platform/rtl/records.c)."""
    path = os.path.join(DEC, game, 'include', 'types.h')
    if not os.path.exists(path):
        return []
    text = open(path, encoding='utf-8').read()
    sizes = {n: int(s, 16 if s.lower().startswith('0x') else 10)
             for n, s in re.findall(r'DT_SIZE\((\w+),\s*(0x[0-9A-Fa-f]+|\d+)\)', text)}
    out = []
    for body, name in re.findall(r'typedef struct \w*\s*\{(.*?)\n\}\s*(\w+)\s*;', text, flags=re.S):
        ptrs = []
        for line in body.split('\n'):
            m = re.match(r'\s*([^;/]*);\s*/\*\s*([0-9A-Fa-f]+)\b', line)
            if not m or '*' not in m.group(1):
                continue
            n = 1
            for d in re.findall(r'\[(\w+)\]', m.group(1).split('*')[-1]):
                n *= int(d, 0)
            ptrs += [int(m.group(2), 16) + 4 * k for k in range(n)]
        if ptrs and name in sizes:
            out.append((name, sizes[name], ptrs))
    return out


def exe_header(pid):
    """(ss, sp) of the original's MZ header, from the rebuilt executable (build/asm, byte-identical)."""
    game, prog = pid.split('/')
    for name in os.listdir(os.path.join(ROOT, 'build', 'asm', game, prog)):
        if name.upper().endswith('.EXE'):
            with open(os.path.join(ROOT, 'build', 'asm', game, prog, name), 'rb') as fh:
                h = fh.read(32)
            import struct
            return struct.unpack_from('<HH', h, 14)
    raise SystemExit('port: no rebuilt executable of %s in build/asm (run tools/build/build.py)' % pid)


# the first block of the far heap (program_glue), from the oracle: MCGA.OVL at 20BBh (INTRO.EXE) and 3D2Fh (EOB.EXE),
# MGA.OVL at 4624h (EOB2 START.EXE)
HEAP_BASE = {'eob1/intro': 0x20BA, 'eob1/eob': 0x3D2E, 'eob2/start': 0x4623}


def program_glue(pid):
    """build/port/<program>/src/_program.c: the heap's first paragraph and the residue's BSS."""
    tag = pid.replace('/', '_')
    ss, sp = exe_header(pid)
    # The far heap's first block, as in the oracle: its DOS loads every program at 0810h (PSP 0800h,
    # tools/oracle/dos.py), and above the image and the stack Borland's overlay manager keeps its buffer. The
    # programs that use the heap have their first block measured (the graphics driver's load buffer is their first
    # allocation: the oracle's report gives the driver's load segment, one above the block's); the others start
    # above the stack.
    heap = HEAP_BASE.get(pid, 0x0810 + ss + ((sp + 15) >> 4))
    lines = ['/* generated by tools/port/build.py: do not edit */', '#include <stdint.h>',
             'const uint16_t dt_prog_heap_seg = 0x%04x;' % heap,
             # linked with Borland's overlay manager: its exit is one more sync event (src/platform/rtl/entry.c)
             'const uint8_t dt_prog_overlays = %d;'
             % (1 if glob.glob(os.path.join(ROOT, 'derived', 'asm', pid, 'ovl*.asm')) else 0)]
    lines.append('typedef struct { const char *name; uint16_t size, nptr; const uint16_t *ptr; } DtRecordType;')
    recs = record_types(pid.split('/')[0])
    for name, size, ptrs in recs:
        lines.append('static const uint16_t ptr_%s[] = { %s };' % (name, ', '.join('0x%x' % p for p in ptrs)))
    lines.append('const DtRecordType dt_record_types[] = {')
    for name, size, ptrs in recs:
        lines.append('    { "%s", 0x%x, %d, ptr_%s },' % (name, size, len(ptrs), name))
    lines.append('    { 0, 0, 0, 0 }')
    lines.append('};')
    # the game-state digest's variables (derived/port/<game>/sched.tsv, kind state; src/platform/rtl/state.c)
    lines.append('typedef struct { const char *name; const uint8_t *p; uint32_t size; uint16_t rec, nptr; '
                 'const uint16_t *ptr; } DtState;')
    # and the inspector's (kind inspect: what it reads that the digest leaves out; src/inspect/inspect.c)
    rows_of = {'state': [], 'inspect': [], 'rule': [], 'dgroup': [], 'call': []}
    sched = os.path.join(ROOT, 'derived', 'port', pid.split('/')[0], 'sched.tsv')
    if os.path.exists(sched):
        for r in read_tsv(sched):
            if len(r) == 7 and r[0] == pid.split('/')[1] and r[1] in rows_of:
                rows_of[r[1]].append(r)
    for _p, _k, name, _s, _o, size, rec in rows_of['state'] + rows_of['inspect']:
        lines.append('extern uint8_t %s[];' % name)
        if rec != '-':
            rs, _c, ptrs = rec.partition(':')
            lines.append('static const uint16_t sptr_%s[] = { %s };' % (name, ', '.join('0x' + q for q in ptrs.split(','))))
    for kind in ('state', 'inspect'):
        lines.append('const DtState dt_%s[] = {' % kind)
        for _p, _k, name, _s, _o, size, rec in rows_of[kind]:
            if rec == '-':
                lines.append('    { "%s", %s, 0x%s, 0, 0, 0 },' % (name, name, size))
            else:
                rs, _c, ptrs = rec.partition(':')
                lines.append('    { "%s", %s, 0x%s, 0x%s, %d, sptr_%s },' % (name, name, size, rs,
                                                                          len(ptrs.split(',')), name))
        lines.append('    { 0, 0, 0, 0, 0, 0 }')
        lines.append('};')
    # the variables the game rules may change (kind rule, src/platform/pc/pcapi.h PcRule, docs/9c-phase8.md 4.2)
    lines.append('typedef struct { const char *name; void *p; uint32_t size; uint16_t rec, nptr; const uint16_t *ptr; '
                 'uint8_t strings; uint16_t dgroup_para, dgroup_off; } DtRule;')
    para = rows_of['dgroup'][0][3] if rows_of['dgroup'] else '0'
    for _p, _k, name, _s, _o, size, rec in rows_of['rule']:
        lines.append('extern uint8_t %s[];' % name)
        if rec not in ('-', 'strings'):
            rs, _c, ptrs = rec.partition(':')
            lines.append('static const uint16_t rptr_%s[] = { %s };' % (name, ', '.join('0x' + q for q in ptrs.split(','))))
    lines += ['#ifdef _WIN32', '__declspec(dllexport)', '#else', '__attribute__((visibility("default")))', '#endif',
              'const DtRule dt_rules[] = {']
    for _p, _k, name, seg, off, size, rec in rows_of['rule']:
        if seg != 'DGROUP':
            raise SystemExit('%s: rule %s is not in DGROUP' % (pid, name))
        if rec in ('-', 'strings'):
            lines.append('    { "%s", %s, 0x%s, 0, 0, 0, %d, 0x%s, 0x%s },' % (name, name, size, rec == 'strings', para,
                                                                          off))
        else:
            rs, _c, ptrs = rec.partition(':')
            lines.append('    { "%s", %s, 0x%s, 0x%s, %d, rptr_%s, 0, 0x%s, 0x%s },' % (
                name, name, size, rs, len(ptrs.split(',')), name, para, off))
    lines.append('    { 0, 0, 0, 0, 0, 0, 0, 0, 0 }')
    lines.append('};')
    # the functions the host may call at a safe point (kind call, pcapi.h PcCall, docs/9c-phase8.md section 4.6)
    for r in rows_of['call']:
        lines.append('extern void %s(void);' % r[2])
    lines += ['typedef struct { const char *name; void *fn; } DtCall;', '#ifdef _WIN32', '__declspec(dllexport)',
              '#else', '__attribute__((visibility("default")))', '#endif', 'const DtCall dt_calls[] = {']
    for r in rows_of['call']:
        lines.append('    { "%s", (void *)%s },' % (r[2], r[2]))
    lines.append('    { 0, 0 }')
    lines.append('};')
    rows = bss_residue(pid)
    if rows:
        # One block in the original's order and sizes, so that the game's copies over a run of variables
        # (EOBDATA.SAV's 40h bytes from currentLevel, ...) see the same neighbours; a label whose C type holds a
        # pointer gets room for the host's pointers (twice its size), and breaks the run there as it must.
        wide, arrays = pointer_labels(pid)
        elems = pointer_labels.elems
        asm = ['.bss', '.p2align 4']
        i = 0
        while i < len(rows):
            name, size = rows[i]
            i += 1
            el = elems.get(name)
            if name in wide and el and el[3]:
                # a variable with pointers, its extent known: the labels inside it are its parts (EOB2's buf1400 is
                # party[0].faceShape), at the host's offsets of the same bytes
                osz, hsz, ptrs, count = el
                ext = osz * count
                asm += ['.p2align 4', '.globl %s' % name, '%s:' % name]
                rel = size
                while i < len(rows) and rel < ext:
                    k, r = divmod(rel, osz)
                    host = k * hsz + r + 4 * sum(1 for q in ptrs if q + 4 <= r)
                    inside = [q for q in ptrs if q <= r < q + 4]
                    if inside:
                        host = k * hsz + inside[0] + 4 * sum(1 for q in ptrs if q < inside[0]) + (r - inside[0])
                    if not re.match(r'd_[0-9a-f]{4}$', rows[i][0]):
                        asm += ['.globl %s' % rows[i][0], '.set %s, %s + %d' % (rows[i][0], name, host)]
                    rel += rows[i][1]
                    i += 1
                # no padding after it when its size keeps the next label aligned: the original's indexes run on
                # from one table of pointers into the next (EOB1's largeItemShapes[15][4] into smallItemShapes)
                asm += ['.zero %d' % (count * hsz + (0 if (count * hsz) % 16 == 0 else 16))]
                if rel > ext:
                    asm += ['.zero %d' % (rel - ext)]
                continue
            if name in wide or name in arrays:
                # the unnamed labels after it (d_xxxx: a far pointer's segment word, an array's other elements)
                # are the same variable
                while i < len(rows) and re.match(r'd_[0-9a-f]{4}$', rows[i][0]):
                    size += rows[i][1]
                    i += 1
            if name in wide:
                asm += ['.p2align 4', '.globl %s' % name, '%s:' % name, '.zero %d' % (2 * size + 16)]
            elif name in arrays and size >= 16:
                asm += ['.p2align 4', '.globl %s' % name, '%s:' % name, '.zero %d' % size]
            else:
                asm += ['.globl %s' % name, '%s:' % name, '.zero %d' % max(size, 1)]
        asm += ['.p2align 4', '.zero 16']
        if native.MAC:
            # Mach-O's C symbols carry a leading underscore: the labels must have it to be the C's variables
            asm = [re.sub(r'^(\.globl |\.set )?([A-Za-z_]\w*)(:|,|$)', lambda m: (m.group(1) or '') + '_' +
                          m.group(2) + m.group(3), a) if not a.startswith(('.bss', '.p2align', '.zero')) else a
                   for a in asm]
            asm = [re.sub(r'(, )([A-Za-z_]\w*)( \+)', r'\1_\2\3', a) for a in asm]
        lines.append('/* the residue\'s _BSS (data only: labels and zero fill) */')
        lines.append('__asm__(' + ''.join('\n    "%s\\n"' % a for a in asm) + ');')
    src = os.path.join(OUT, tag, 'src', '_program.c')
    os.makedirs(os.path.dirname(src), exist_ok=True)
    text = '\n'.join(lines) + '\n'
    if not os.path.exists(src) or open(src).read() != text:
        with open(src, 'w') as fh:
            fh.write(text)
    return build_host_c(src, os.path.join(OUT, tag, 'obj', '_program.o'))


def link_program(pid, objs):
    game, prog = pid.split('/')
    out = os.path.join(BIN, '%s_%s%s' % (game, prog, native.LIB))
    objs = list(objs) + [program_glue(pid)] + rtl_objects()
    native.link_shared(objs, out)
    print('%s: %s' % (pid, os.path.relpath(out, ROOT)))
    return True


# the native programs' version (the About box, VERSIONINFO) and the window's titles
PORT_VERSION = (1, 3, 0)
CAPTION_ALL = 'Eye of the Beholder Trilogy 64bit'      # the product's name (VERSIONINFO ProductName)
PRODUCT_ALL = "Eye of the Beholder I-III"
RESDIR = os.path.join(HOSTDIR, 'res')


def build_resources(odir):
    """Windows: eob.res: the icons (src/platform/host/res/, the owner's artwork: 1 the executable's and the
    launcher's, eob.ico, the owner's picture (make_icon.py); 11-13 EOB1-EOB3's windows,
    src/frontend/games.c), the licence texts the About box shows (win_chrome.c: RCDATA 2 the GPL, 3
    Nuked-OPL3's LGPL, 4 SDL's zlib licence, 5 Source Sans 3's SIL Open Font License) and the VERSIONINFO."""
    ver = '.'.join(map(str, PORT_VERSION))
    num = ','.join(map(str, PORT_VERSION + (0,)))
    q = lambda f: '"%s"' % f.replace('\\', '\\\\')
    ico = lambda g: q(os.path.join(RESDIR, g + '.ico'))
    rc = ('#include <winver.h>\n\n1 ICON %s\n11 ICON %s\n12 ICON %s\n13 ICON %s\n' %
          (ico('eob'), ico('eob1'), ico('eob2'), ico('eob3')) +
          '2 RCDATA %s\n3 RCDATA %s\n4 RCDATA %s\n5 RCDATA %s\n\n' % (
              q(os.path.join(ROOT, 'LICENSE')), q(os.path.join(native.OPL, 'LICENSE')),
              q(os.path.join(native.SDL, 'LICENSE.txt')), q(os.path.join(native.FONT, 'LICENSE.md'))) +
          'VS_VERSION_INFO VERSIONINFO\n FILEVERSION %s\n PRODUCTVERSION %s\n FILEFLAGSMASK VS_FFI_FILEFLAGSMASK\n'
          ' FILEFLAGS 0x0L\n FILEOS VOS_NT_WINDOWS32\n FILETYPE VFT_APP\n FILESUBTYPE VFT2_UNKNOWN\nBEGIN\n'
          '    BLOCK "StringFileInfo"\n    BEGIN\n        BLOCK "040904B0"\n        BEGIN\n'
          '            VALUE "FileDescription", "%s"\n            VALUE "FileVersion", "%s"\n'
          '            VALUE "InternalName", "eob"\n'
          '            VALUE "LegalCopyright", "Copyright (c) 2026 Onur BUYUKCAGLAR; GNU GPL 3 or later"\n'
          '            VALUE "OriginalFilename", "eob.exe"\n            VALUE "ProductName", "%s"\n'
          '            VALUE "ProductVersion", "%s"\n        END\n    END\n'
          '    BLOCK "VarFileInfo"\n    BEGIN\n        VALUE "Translation", 0x0409, 1200\n    END\nEND\n') % (
              num, num, PRODUCT_ALL, ver, CAPTION_ALL, ver)
    os.makedirs(odir, exist_ok=True)
    src, out = os.path.join(odir, 'eob.rc'), os.path.join(odir, 'eob.res')
    with open(src, 'w', encoding='utf-8') as f:
        f.write(rc)
    incs, _ = native.msvc_env()
    native.run([native.rc()] + sum((['/I', i] for i in incs), []) + ['/FO', out, src])
    return out


def ico_png(path):
    """the largest PNG image of an .ico file (the icons hold PNG images, src/platform/host/res/README.md)"""
    with open(path, 'rb') as f:
        b = f.read()
    best = None
    for i in range(int.from_bytes(b[4:6], 'little')):
        e = b[6 + 16 * i:22 + 16 * i]
        size, off = int.from_bytes(e[8:12], 'little'), int.from_bytes(e[12:16], 'little')
        if b[off:off + 8] == b'\x89PNG\r\n\x1a\n' and (best is None or (e[0] or 256) > best[0]):
            best = (e[0] or 256, b[off:off + size])
    if best is None:
        raise SystemExit('port: %s holds no PNG image' % path)
    return best[1]


def build_assets(odir):
    """fe_assets.c: what the launcher draws with (src/frontend/ui.h), as byte arrays in the executable on every
    system: the two faces of Source Sans 3 (tools/external, SIL Open Font License 1.1) and each game's icon and the
    launcher's (eob.ico, the fourth) as its largest PNG (src/platform/host/res/, the owner's artwork). Written again
    only when a source changed."""
    fonts = [('asset_font_regular', os.path.join(native.FONT, 'SourceSans3-Regular.ttf')),
             ('asset_font_semibold', os.path.join(native.FONT, 'SourceSans3-Semibold.ttf'))]
    icons = [os.path.join(RESDIR, g + '.ico') for g in ('eob1', 'eob2', 'eob3', 'eob')]
    for _, f in fonts:
        if not os.path.exists(f):
            raise SystemExit('port: %s missing (tools/toolchain.lock: source-sans)' % f)
    out = os.path.join(odir, 'fe_assets.c')
    key = digest([f for _, f in fonts] + icons, 'assets 2')
    stamp = out + '.key'
    if os.path.exists(out) and os.path.exists(stamp) and open(stamp).read() == key:
        return out

    def array(name, data):
        rows = [','.join(map(str, data[i:i + 32])) for i in range(0, len(data), 32)]
        return 'const unsigned char %s[] = {\n%s\n};\nconst unsigned int %s_size = %d;\n' % (
            name, ',\n'.join(rows), name, len(data))
    parts = ['/* generated by tools/port/build.py (build_assets): do not edit */\n']
    for name, f in fonts:
        with open(f, 'rb') as fh:
            parts.append(array(name, fh.read()))
    for i, f in enumerate(icons):
        parts.append(array('asset_icon_%d' % i, ico_png(f)).replace('const unsigned', 'static const unsigned'))
    parts.append('const unsigned char *const asset_icon[4] = {asset_icon_0, asset_icon_1, asset_icon_2, '
                 'asset_icon_3};\n'
                 'const unsigned int asset_icon_size[4] = {asset_icon_0_size, asset_icon_1_size, asset_icon_2_size, '
                 'asset_icon_3_size};\n')
    os.makedirs(odir, exist_ok=True)
    with open(out, 'w', encoding='ascii', newline='\n') as fh:
        fh.write(''.join(parts))
    with open(stamp, 'w') as fh:
        fh.write(key)
    return out


AUTOMAP = os.path.join(ROOT, 'src', 'automap')


def automap_sources():
    """the automap's core (docs/9a-phase6.md WP6-WP8), the same in the three hosts; amtool.c is a tool"""
    return [f for f in sorted(glob.glob(os.path.join(AUTOMAP, '*.c')))
            if os.path.basename(f) not in ('amtool.c', 'am_sdl.c')]


def automap_headers():
    return sorted(glob.glob(os.path.join(AUTOMAP, '*.h')))


def build_eob():
    """build/port/bin/eob.exe (or eob): the one executable (docs/9b-phase7.md section 4.1). The front end
    (src/frontend/: the entry, the launcher, detection, settings, saves), the Westwood host (src/platform/host/main.c
    with the PC of src/platform/pc/; it loads the programs' libraries <game>_<program>.dll beside the executable), the
    AESOP host (eob3_main.c: the VM of src/aesop/, EOB3's natives, the cut-scene player), both inspectors
    (src/inspect/inspect.c and inspect3.c under their prefixes, dispatch.c) and the automap. On Windows it is a
    program of the Windows subsystem: no console window opens with it (src/frontend/eob.c gives its output to the
    console it was started from)."""
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'aesop'))
    import vm
    odir = os.path.join(OUT, 'host', 'eob')
    sdl_c, sdl_l = native.sdl_flags()
    cine = os.path.join(ROOT, 'derived', 'port', 'eob3', 'cine')     # the cut-scene player (docs/99 WP10)
    insp = os.path.join(ROOT, 'src', 'inspect')
    front = os.path.join(ROOT, 'src', 'frontend')
    midi_c, midi_l = native.midi_flags()
    defs = ['-DPORT_VERSION=\"%s\"' % '.'.join(map(str, PORT_VERSION)), '-I', vm.SRC, '-I', vm.EOB3, '-I', native.OPL,
            '-I', cine, '-I', native.STB, '-O2'] + sdl_c + midi_c
    hdrs = (vm.headers() + [os.path.join(cine, 'cine.h')] + automap_headers() +
            sorted(glob.glob(os.path.join(front, '*.h'))) + sorted(glob.glob(os.path.join(front, '*.inc'))) +
            sorted(glob.glob(os.path.join(PCDIR, '*.h'))) +
            sorted(glob.glob(os.path.join(HOSTDIR, '*.h'))))
    units = [(f, 'vm_') for f in vm.sources([os.path.join(HOSTDIR, 'eob3_main.c'), os.path.join(cine, 'cine.c')])]
    units += [(f, 'pc_') for f in sorted(glob.glob(os.path.join(PCDIR, '*.c'))) + [os.path.join(HOSTDIR, 'main.c')]]
    units += [(f, 'am_') for f in automap_sources() + [os.path.join(AUTOMAP, 'am_sdl.c')]]
    units += [(f, 'fe_') for f in sorted(glob.glob(os.path.join(front, '*.c')))]
    if not os.path.exists(os.path.join(native.STB, 'stb_truetype.h')):
        raise SystemExit('port: %s missing (tools/toolchain.lock: stb-truetype)' % native.STB)
    units += [(os.path.join(native.OPL, 'opl3.c'), ''), (os.path.join(insp, 'dispatch.c'), ''),
              (os.path.join(HOSTDIR, 'present.c'), ''), (os.path.join(HOSTDIR, 'allattack.c'), ''), (os.path.join(HOSTDIR, 'maxstats.c'), ''),
              (os.path.join(HOSTDIR, 'keymap.c'), ''),
              (os.path.join(HOSTDIR, 'winstate.c'), ''),
              (os.path.join(HOSTDIR, 'rules.c'), '')]
    objs = [build_host_c(f, os.path.join(odir, pre + os.path.basename(os.path.dirname(f)) + '_' +
                                         os.path.basename(f)[:-2] + '.o'), defs, hdrs) for f, pre in units]
    objs.append(build_host_c(os.path.join(insp, 'inspect.c'), os.path.join(odir, 'insp_ww.o'), defs + ['-DINSP_WW'],
                             hdrs))
    objs.append(build_host_c(os.path.join(insp, 'inspect3.c'), os.path.join(odir, 'insp_a3.o'), defs + ['-DINSP_A3'],
                             hdrs))
    objs.append(build_host_c(build_assets(odir), os.path.join(odir, 'fe_assets.o'), [], []))
    extra = [] if native.WIN else ['-ldl'] + native.math_lib()
    if not native.WIN:                  # the icon and the About box with SDL alone (sdl_chrome.c)
        objs.append(build_host_c(os.path.join(HOSTDIR, 'sdl_chrome.c'), os.path.join(odir, 'sdl_chrome.o'), defs,
                                 hdrs))
    if native.WIN:                      # the window's OS theme and the About box (win_chrome.c), the resources, MIDI
        objs.append(build_host_c(os.path.join(HOSTDIR, 'win_chrome.c'), os.path.join(odir, 'win_chrome.o'), defs,
                                 hdrs))
        objs.append(build_resources(odir))
        extra += ['-ldwmapi', '-luxtheme', '-lshell32', '-luser32', '-lgdi32', '-ladvapi32', '-lole32', '-lwinmm']
    out = os.path.join(BIN, 'eob' + ('.exe' if native.WIN else ''))
    native.link_exe(objs, out, sdl_l + midi_l + extra, gui=True)
    native.sdl_runtime(BIN)             # SDL3.dll; libSDL3.so.0 of a local build
    print('host eob: %s' % os.path.relpath(out, ROOT))
    write_ini()
    return True


WORK = {'eob1': 'eob1-1.7-cd', 'eob2': 'eob2-1.1-gog-en', 'eob3': 'eob3-gog'}


def write_ini():
    """build/port/bin/eob.ini: where the executable finds the games when started without --game (a double click): the
    working copies tools/gamedir.py made under build/work/ (tests/local.cfg); the saves beside the executable
    (save=save\\<game>, relative to the executable's directory: build/port/bin/save/<game>/). An existing eob.ini
    keeps the player's settings: only a missing game= is filled in (src/frontend/settings.c reads it)."""
    sys.path[:0] = [os.path.join(ROOT, 'tests')]
    import localcfg
    sys.path.insert(0, HERE)
    import ini
    path = os.path.join(BIN, 'eob.ini')
    doc = ini.load(path)
    for game, sub in WORK.items():
        work = os.path.join(localcfg.path('work', os.path.join(ROOT, 'build', 'work')), sub)
        if os.path.isdir(work) and not doc.get(game, {}).get('game'):
            doc.setdefault(game, {})['game'] = os.path.abspath(work)
            doc[game].setdefault('save', os.path.join('save', game))
    ini.save(path, doc)


def main(argv):
    jobs = os.cpu_count() or 4
    progs, compile_only = [], False
    it = iter(argv)
    for a in it:
        if a == '--jobs':
            jobs = int(next(it))
        elif a == '--compile-only':
            compile_only = True
        elif a == '--clean':
            shutil.rmtree(OUT, ignore_errors=True)
        elif a == '--list':
            for p in PROGRAMS:
                for m, s, k in sources(p):
                    print('%s\t%s\t%s\t%s' % (p, m, k, os.path.relpath(s, ROOT) if s else '-'))
            return 0
        else:
            progs.append(a)
    ok, built_eob = True, False
    for p in progs or PROGRAMS + ['eob']:
        if p in ('eob', 'eob1', 'eob2', 'eob3', 'eob3pc'):     # the one executable (the old host names build it too)
            if not built_eob:
                ok = build_eob() and ok
                built_eob = True
        else:
            ok = build_program(p, jobs, compile_only) and ok
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
