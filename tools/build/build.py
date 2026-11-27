# SPDX-License-Identifier: GPL-3.0-or-later
"""Rebuild the Westwood programs from generated assembler source (docs/96-phase2.md WP4).

Usage: python -I tools/build/build.py [program...] [--check] [--no-emit] [--unsure const|offset] [--pad16] [--pad2]
                                     [--pad16r] [--twin16] [--variant ID] [--lib original] [--dec] [--list]

program: an id from PROGRAMS (eob1/start, eob2/setup, ...), default all that are buildable. For each:

  1. generate the source from the user's installation and the analysis database (tools/build/emit.py) into
     derived/asm/<game>/<program>/, assembling every module and checking it against the original (round trip);
     --no-emit assembles the committed source instead;
  2. link (tools/build/link.py) into build/asm/<game>/<program>/<FILE>, with built.json beside it (the file's and
     the original's SHA-1: tools/oracle/oracle.py run --rebuilt build/asm puts the file in place of the original);
  3. compare the SHA-1 with the original's (tests/golden/versions.tsv values, below).

--check generates into a scratch directory instead and also fails when the committed source differs from what the
database gives now (the source is never edited by hand, D1). Exit status 0 when every program is identical.

Library objects (Y6): --lib original assembles the committed source but links, in place of each module that is one
library object (linkmap.json 'libobjects': the matched library modules, C0, the data-only ones such as FILES), that
object as the compiler's library holds it, into build/asm-lib-original/, and compares the SHA-1 with the original's.

Variants (Y5): --variant ID assembles the committed source of the variant's program with the variant's switch (a
hints.tsv 'variant' row, tools/build/emit.py) into build/asm-ID/ and compares the SHA-1 with that release's
(VARIANTS below). A run over all programs with neither a pad nor --unsure builds every variant at the end too.

Shiftable builds (WP7, Y3) are not identical by design and go to their own directories:
  --pad16, --pad2   assemble with the PAD16 switch (16 bytes before every code module and overlay) and/or PAD2 (2
                    bytes before the game's data in DGROUP) and link in shifted mode, into build/asm-pad16/ (-pad2,
                    -pad16-pad2); the program builds when it links;
  --pad16r          PAD16 in every module but the overlays and the drivers (resident code, C0, the library), into
                    build/asm-pad16r/: no loop of the program runs over a size it changes, so its replays must give
                    the golden records exactly (a padded driver is 16 bytes longer, and so is its heap block);
  --twin16          the timing twin of --pad16: no padding in the source, but the linker appends 16 zero bytes to each
                    overlay and to each driver's file (link.py overlay_tail), and the TWIN16 switch puts 16 bytes
                    before each driver's end, the size its init reports, into build/asm-twin16/. The overlays and
                    the drivers' heap blocks grow as under PAD16 and nothing moves, so the overlay manager's size
                    loops and the heap run as in the padded build; --pad16 and --pad16 --pad2 must give the twin's
                    records exactly (tests/run.py --expect);
  --unsure offset   generate with the unsure literals written as symbols, into build/asm-src-unsure-offset/
                    (never committed), and build into build/asm-unsure-offset/ (with a pad: -unsure-offset-pad16 ...).
Each has its built.json, so tests/run.py --rebuilt <dir> runs the replays against it.

C modules (Phase 3, docs/97-phase3.md WP5): --dec assembles the committed source of each program, but in place of
each module that derived/dec/<game>/<program>/modules.tsv gives in state c it compiles <module>.c beside the table
with the original compiler (tools/dec/cc.py), links into build/dec/<game>/<program>/ and compares the SHA-1 with the
original's: the hash gate (Z1). Rows of modules.tsv: module<TAB>state<TAB>toolchain<TAB>flags<TAB>note; a module the
table does not list stays assembler. A module's data file <module>_d.asm (WP8) stays in the link while the module
is c-code (its data still assembler) and leaves it when the module's C defines its data (c, c+residue). A module that
two programs share is one file in derived/dec/<game>/common/, which common/uses.tsv lists as each program's module
(dec_source); it is compiled under the module's name in each.

The originals are found under tests/local.cfg's 'references' (the user's installations, never committed).
"""
import difflib, filecmp, hashlib, json, os, re, shutil, struct, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tests')]
import emit  # noqa: E402
import link  # noqa: E402
import localcfg  # noqa: E402
import omf  # noqa: E402  (tools/re, on the path through emit)

# id, file, size, SHA-1 (the pristine originals, tests/golden/versions.tsv), buildable yet
PROGRAMS = [
    ('eob1/start', 'START.EXE', 8652, '897c34e6d4f199e6cc1d58f32fe16dacd1430b3c', True),
    ('eob1/cga', 'CGA.OVL', 13271, '20902a3fb33501244577838bd7e68869bebdfec7', True),
    ('eob1/ega', 'EGA.OVL', 10594, '8f8138c1b45b540e680f182b998f013374ed3450', True),
    ('eob1/mcga', 'MCGA.OVL', 11832, '44b1617ba3247506e56cbd9d8a8bc33a7e9efaf4', True),
    ('eob1/tga', 'TGA.OVL', 11440, '076571fdba46d489b0710bb053f814d8bae27248', True),
    ('eob1/intro', 'INTRO.EXE', 88032, 'ae2c50493473d6320785bbdf1242eab91cf91244', True),
    ('eob1/eob', 'EOB.EXE', 264480, 'f2bb352fbb1556d03aced278a026886817e4c2df', True),
    ('eob2/setup', 'SETUP.EXE', 16866, '563099b75328006fc1135336263e316f90609981', True),
    ('eob2/mga', 'MGA.OVL', 9994, '52a03c755df301accfd6f2f39ed7b802d6c24f85', True),
    ('eob2/xga', 'XGA.OVL', 12587, '2f81ac1c0ef7c0befb059fcfeb9c12cf6f299b63', True),
    ('eob2/start', 'START.EXE', 333328, '197c98df140070b3e5aa0123768167f90f46809f', True),
    ('eob3/chgen', 'CHGEN.EXE', 152512, 'a09e666415f5f9ca92d4d505d5104f86ce5667c6', True),
]

# id, program, switch, SHA-1 of that release's file (tests/golden/versions.tsv): releases built from a program's
# source with a switch (docs/96-phase2.md WP9)
VARIANTS = [
    ('eob1-gog', 'eob1/eob', 'GOG', '61a22a94b474e12c633571d68101dcbc2fcf2caf'),   # EOB1 1.7 GOG: the crack
]


def find_original(name, size, sha1):
    for key in ('work', 'references'):
        root = localcfg.path(key)
        if not root or not os.path.isdir(root):
            continue
        for d, _dirs, files in os.walk(root):
            for f in files:
                if f.upper() != name:
                    continue
                p = os.path.join(d, f)
                if os.path.getsize(p) != size:
                    continue
                with open(p, 'rb') as fh:
                    if hashlib.sha1(fh.read()).hexdigest() == sha1:
                        return p
    return None


def assemble_all(srcdir, objdir, modules, jobs=8, defines=()):
    with ThreadPoolExecutor(jobs) as ex:
        res = list(ex.map(lambda m: (m,) + emit.assemble(os.path.join(srcdir, m), objdir, defines), modules))
    bad = ['%s: %s' % (m, msg) for m, ok, _obj, _lst, msg in res if not ok]
    if bad:
        raise emit.EmitError('assembler errors:\n' + '\n'.join(bad))


def diff_dirs(a, b):
    """Differences between the committed source a and the generated b: [lines]."""
    out = []
    names = sorted(set(os.listdir(a) if os.path.isdir(a) else []) | set(os.listdir(b)))
    for n in names:
        pa, pb = os.path.join(a, n), os.path.join(b, n)
        if not os.path.exists(pa):
            out.append('%s: not committed' % n)
        elif not os.path.exists(pb):
            out.append('%s: no longer generated' % n)
        elif not filecmp.cmp(pa, pb, shallow=False):
            with open(pa, encoding='utf-8') as fa, open(pb, encoding='utf-8') as fb:
                d = list(difflib.unified_diff(fa.read().splitlines(), fb.read().splitlines(), n, n, lineterm='', n=1))
            out.append('%s: differs\n  %s' % (n, '\n  '.join(d[:12])))
    return out


PAD_SETS = ('PAD16', 'PAD2', 'PAD16R', 'TWIN16')   # --pad16 ...: docstring above


def module_defines(module, switches):
    """The assembler switches of one module: PAD16R is PAD16 outside the overlays and the drivers, TWIN16 a switch
    of the drivers only (it moves a driver's end; the linker grows the overlays), the rest as given."""
    out = []
    for x in switches:
        if x == 'PAD16R':
            if not module.startswith('ovl') and module != 'driver.asm':
                out.append('PAD16')
        elif x != 'TWIN16' or module == 'driver.asm':
            out.append(x)
    return tuple(sorted(set(out)))


def assemble_set(srcdir, objdir, modules, switches):
    groups = {}
    for m in modules:
        groups.setdefault(module_defines(m, switches), []).append(m)
    for defs, mods in sorted(groups.items()):
        assemble_all(srcdir, objdir, mods, defines=defs)


def build_dir(unsure='const', pad=()):
    """Suffix of a build's directories: '' for the identical build, else -unsure-offset, -pad16, -pad2 ..."""
    parts = (['unsure-' + unsure] if unsure != 'const' else []) + sorted(x.lower() for x in pad)
    return ''.join('-' + x for x in parts)


def lib_module_bytes(path, offset, name):
    """The records of one module of an OMF library (or object file) from its THEADR at offset to its MODEND."""
    with open(path, 'rb') as fh:
        d = fh.read()
    k = offset
    if d[k] != 0x80:
        raise link.LinkError('%s: no THEADR at %x' % (path, offset))
    while True:
        t, n = d[k], struct.unpack_from('<H', d, k + 1)[0]
        k += 3 + n
        if t in (0x8A, 0x8B):
            break
    out = d[offset:k]
    mods = omf.parse(out)
    if len(mods) != 1 or mods[0].name.upper() != name.upper():
        raise link.LinkError('%s at %x: module %s, expected %s' % (path, offset, mods[0].name if mods else '-', name))
    return out


def build_libobj(pid, log=print):
    """Y6: the committed source of pid linked with the library's own objects in place of the modules that are one
    (linkmap.json 'libobjects'): (identical, message)."""
    row = next(r for r in PROGRAMS if r[0] == pid)
    _pid, name, size, sha1, _ok = row
    srcdir = os.path.join(emit.ASM_DIR, *pid.split('/'))
    objdir = os.path.join(emit.OBJ_DIR + '-lib-original', *pid.split('/'))
    t0 = time.time()
    with open(os.path.join(srcdir, 'linkmap.json'), encoding='utf-8') as fh:
        lmap = json.load(fh)
    libobj = lmap.get('libobjects', {})
    modules = sorted(f for f in os.listdir(srcdir) if f.endswith('.asm') and f[:-4] not in libobj)
    assemble_all(srcdir, objdir, modules)
    for m, (path, mname, offset) in libobj.items():
        with open(os.path.join(objdir, m + '.obj'), 'wb') as fh:
            fh.write(lib_module_bytes(os.path.join(ROOT, path), offset, mname))
    lk = link.Linker(lmap, objdir)
    data = lk.link()
    exe = os.path.join(objdir, lmap['output'])
    with open(exe, 'wb') as fh:
        fh.write(data)
    got = hashlib.sha1(data).hexdigest()
    same = got == sha1
    with open(os.path.join(objdir, 'built.json'), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump({'program': pid, 'file': lmap['output'], 'sha1': got, 'original_sha1': sha1}, fh, indent=1)
    kept = sorted(m for m in lmap['objects'] if m.startswith(('lib_', 'c0')) and m[:-4] not in libobj)
    msg = '%s: %s with %d library objects %s (%d bytes, %.0f s)%s' % (
        pid, name, len(libobj), 'identical' if same else 'DIFFERS: SHA-1 ' + got, len(data), time.time() - t0,
        '; library modules from source: ' + ', '.join(x[:-4] for x in kept) if kept else '')
    if lk.warnings:
        msg += ''.join('\n  link: ' + w for w in lk.warnings)
    if not same:
        orig = find_original(name, size, sha1)
        if orig:
            with open(orig, 'rb') as fh:
                msg += '\n' + '\n'.join('  ' + x for x in link.diff_report(data, fh.read()))
    return same, msg


DEC_DIR = os.path.join(ROOT, 'derived', 'dec')
DEC_OBJ = os.path.join(ROOT, 'build', 'dec')
DT_DIR = os.path.join(ROOT, 'src', 'dualtarget')
DEC_STATES = ('asm', 'asm-origin', 'c-code', 'c', 'c+residue')    # docs/97-phase3.md §4
DEC_COMPILED = ('c-code', 'c', 'c+residue')
DEC_RESIDUE = os.path.join(ROOT, 'docs', 'data', 'phase3_residue.tsv')


def dec_bss_residue(pid, piece='_BSS'):
    """The c+residue modules whose _BSS stays assembler (docs/data/phase3_residue.tsv rows whose function is _BSS,
    mechanism c): their C defines the data and no _BSS, and the _BSS piece of their data file <module>_d.asm is
    linked right after them, where it was. Turbo C++ orders a module's _BSS by a hash of the names (bssorder.py), so
    a module of many globals that other modules name keeps its BSS this way rather than under names made to fit.
    With piece '_TEXT': the modules of data alone whose empty code segment stays assembler (dec_text_residue); with
    'FAR_DATA': the modules whose far data stays assembler (dec_far_residue)."""
    out = set()
    if os.path.exists(DEC_RESIDUE):
        with open(DEC_RESIDUE, encoding='utf-8') as fh:
            for line in fh:
                f = line.rstrip('\n').split('\t')
                if not line.startswith('#') and len(f) >= 5 and f[0] == pid and f[2] == piece and f[4] == 'c':
                    out.add(f[1])
    return out


def dec_text_residue(pid):
    """The c+residue modules of data alone whose code segment stays assembler (phase3_residue.tsv rows whose function
    is _TEXT, mechanism c): the original's empty code segment is word-aligned, and Borland C++ aligns a module's code
    segment to a byte whatever its flags (-a aligns data only). Their generated <module>.asm (the empty segment) is
    assembled as <module>_t and linked right before the C object, so the segments after them stay where they were."""
    return dec_bss_residue(pid, '_TEXT')


def dec_far_residue(pid):
    """The c+residue modules whose far data stays assembler (phase3_residue.tsv rows whose function is FAR_DATA,
    mechanism c): Borland C++ 3.1 puts all of a module's far data in one segment (<MODULE><n>_DATA), and the
    original's far globals each have a segment of their own, as Borland C++ 2.0 makes them. Their C names the far
    data extern; the far pieces of their data file <module>_d.asm are linked right after them, where they were."""
    return dec_bss_residue(pid, 'FAR_DATA')


def bss_only(src, dst, far=False, bss=True):
    """Writes the _BSS piece of the generated data file src as dst (with far, also its far pieces, farNNN; with bss
    false, those alone): the header, the PUBLIC lines of the labels the pieces define, DGROUP of _BSS alone, and the
    pieces; no other segment (the C defines them)."""
    with open(src, encoding='utf-8') as fh:
        lines = fh.read().split('\n')
    kept = {'_BSS'} if bss else set()
    if far:
        kept |= {l.split()[0] for l in lines if re.match(r'^far\d{3} SEGMENT$', l)}
    body = []
    for name in sorted(kept, key=lambda n: lines.index(n + ' SEGMENT')):
        start = lines.index(name + ' SEGMENT')
        body += lines[start:lines.index(name + ' ENDS', start) + 1] + ['']
    labels = {l.split()[0] for l in body if l.endswith(' label byte')}
    exported = set()                                   # the far pieces' labels, which the C names from outside
    for name in sorted(kept - {'_BSS'}, key=lambda n: lines.index(n + ' SEGMENT')):
        start = lines.index(name + ' SEGMENT')
        exported |= {l.split()[0] for l in lines[start:lines.index(name + ' ENDS', start)] if l.endswith(' label byte')}
    head = []
    first = next(i for i, l in enumerate(lines) if re.match(r'^\w+ SEGMENT$', l))
    for l in lines[:first]:                            # the declarations, before the first piece
        seg = l.split()[0] if l.split() and l.split()[-1] != 'NOTHING' and (' SEGMENT ' in l or
                                                                            l.endswith(' ENDS')) else None
        if l.startswith(('PUBLIC ', 'EXTRN ')):
            if l.startswith('PUBLIC ') and l.split()[1] in labels:
                head.append(l)
        elif l.startswith('DGROUP GROUP'):
            if bss:
                head.append('DGROUP GROUP _BSS')
        elif seg is None or seg in kept:
            head.append(l)
    public = {l.split()[1] for l in head if l.startswith('PUBLIC ')}
    defined = {l.split()[0] for l in lines if l.endswith(' label byte')}
    used = {w for l in body if not l.endswith(' label byte') and not l.startswith(';')
            for w in re.findall(r'[A-Za-z_@$?][\w@$?]*', l.split(';')[0])}
    outside = (used & defined) - labels                # labels of the pieces left out (the C defines them now)
    at = next(i for i, l in enumerate(head) if ' SEGMENT ' in l)
    head[at:at] = ['PUBLIC ' + n for n in sorted(exported - public)] + ['EXTRN %s:BYTE' % n for n in sorted(outside)]
    with open(dst, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(head + body + ['END', '']))


def dec_modules(pid):
    """modules.tsv of a program: {module: (state, toolchain, flags)} ({} when there is none)."""
    path = os.path.join(DEC_DIR, *pid.split('/'), 'modules.tsv')
    out = {}
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for n, line in enumerate(fh, 1):
            line = line.rstrip('\n')
            if not line or line.startswith('#'):
                continue
            f = line.split('\t')
            if len(f) < 4 or f[1] not in DEC_STATES:
                raise emit.EmitError('%s:%d: module<TAB>state (%s)<TAB>toolchain<TAB>flags<TAB>note' % (
                    path, n, '/'.join(DEC_STATES)))
            out[f[0]] = (f[1], f[2], f[3].split())
    return out


def asm_pads(path):
    """The pad points of one generated module: [(segment, switch, bytes)] in source order (IFDEF PAD16 / PAD2 with
    'db N dup(0)' after it, tools/build/emit.py)."""
    out, seg, sw = [], None, None
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            t = line.split(';')[0].split()
            if len(t) >= 2 and t[1] == 'SEGMENT':
                seg = t[0]
            elif len(t) == 2 and t[0] == 'IFDEF' and t[1].startswith('PAD'):
                sw = t[1]
                continue
            elif sw and len(t) == 3 and t[0] == 'db' and t[2] == 'dup(0)':
                out.append((seg, sw, int(t[1])))
            sw = None
    return out


def pad_object(objdir, module, pads, cobj):
    """A pad object for C module module: for each of its assembler's active pads a segment of the same name, class
    and alignment as the compiled object's, holding that many zero bytes, linked just before the module, so that
    its pieces land where the padded assembler's would (docs/97-phase3.md §4, Shiftable C). Returns its file name."""
    segs = {s.name: s for s in omf.read(cobj)[0].segments[1:]}
    lines = []
    for seg, _sw, n in pads:
        s = segs.get(seg)
        if s is None:
            raise emit.EmitError('%s.c: no segment %s for its pad' % (module, seg))
        al = s.align or 1
        if n % al:
            raise emit.EmitError('%s.c: segment %s aligned to %d: a pad of %d bytes would move it' % (module, seg, al, n))
        lines += ["%s SEGMENT %s PUBLIC '%s'" % (seg, emit.ALIGN[al], s.cls), '    db %d dup(0)' % n, '%s ENDS' % seg]
    name = 'pad_' + module
    src = os.path.join(objdir, name + '.asm')
    with open(src, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('; the pads of C module %s (tools/build/build.py)\n%s\nEND\n' % (module, '\n'.join(lines)))
    ok, _obj, _lst, msg = emit.assemble(src, objdir)
    if not ok:
        raise emit.EmitError('%s: %s' % (src, msg))
    return name + '.obj'


def dec_includes(pid):
    """The include directories of a program's C: its game's include/ and src/dualtarget/ (dt.h)."""
    return [d for d in (os.path.join(DEC_DIR, pid.split('/')[0], 'include'), DT_DIR) if os.path.isdir(d)]


def ww_uses():
    """derived/dec/ww/uses.tsv: the modules that EOB1 and EOB2 share (docs/9b-phase7.md section 4.6), rows
    file<TAB>game/program<TAB>module, as [(file, program, module)] in file order; a file's first row gives its tags'
    addresses, for every game."""
    path = os.path.join(DEC_DIR, 'ww', 'uses.tsv')
    out = []
    if not os.path.exists(path):
        return out
    with open(path, encoding='utf-8') as fh:
        for n, line in enumerate(fh, 1):
            line = line.rstrip('\n')
            if not line or line.startswith('#'):
                continue
            f = line.split('\t')
            if len(f) < 3 or '/' not in f[1]:
                raise emit.EmitError('%s:%d: file<TAB>game/program<TAB>module' % (path, n))
            out.append(('../../ww/' + f[0], f[1], f[2]))
    return out


def dec_uses(game):
    """common/uses.tsv of a game: [(file, program, module)] in file order. A file's first row is the program module
    whose addresses its tags give (docs/97-phase3.md section 4: modules that two programs share are kept once). The
    shared Westwood modules of derived/dec/ww/ (ww_uses) follow, as files '../../ww/<file>' (relative to common/)."""
    path = os.path.join(DEC_DIR, game, 'common', 'uses.tsv')
    out = []
    if os.path.exists(path):
        with open(path, encoding='utf-8') as fh:
            for n, line in enumerate(fh, 1):
                line = line.rstrip('\n')
                if not line or line.startswith('#'):
                    continue
                f = line.split('\t')
                if len(f) < 3:
                    raise emit.EmitError('%s:%d: file<TAB>program<TAB>module' % (path, n))
                out.append((f[0], '%s/%s' % (game, f[1]), f[2]))
    return out + [r for r in ww_uses() if r[1].split('/')[0] == game]


def dec_source(pid, module):
    """The C of a program module: (path, tags) with tags the (program, module) whose addresses its tags give, or
    None when the module has no C file. Its own derived/dec/<program>/<module>.c, else the common file that
    common/uses.tsv lists for it, else the shared file of derived/dec/ww/ (whose first row may be another game's)."""
    own = os.path.join(DEC_DIR, *pid.split('/'), module + '.c')
    if os.path.exists(own):
        return own, (pid, module)
    game = pid.split('/')[0]
    first = {}
    for f, p, m in ww_uses():
        first.setdefault(f, (p, m))
    for f, p, m in dec_uses(game):
        first.setdefault(f, (p, m))
        if (p, m) == (pid, module):
            return os.path.normpath(os.path.join(DEC_DIR, game, 'common', f)), first[f]
    return None, None


def dec_job(pid, module, row):
    """The cc.py job of a C module (row: its modules.tsv (state, toolchain, flags)), under the module's name."""
    tools_dec = os.path.join(ROOT, 'tools', 'dec')
    if tools_dec not in sys.path:
        sys.path.insert(0, tools_dec)
    import cc
    path, _tags = dec_source(pid, module)
    if path is None:
        raise emit.EmitError('%s %s: no %s.c and no common file in uses.tsv' % (pid, module, module))
    return cc.Job(path, row[1], row[2], dec_includes(pid), name=module)


def dec_far_renames(srcdir, objdir, cmods, far_kept=()):
    """{object: {C name: original name}}: Turbo C++ puts each far global of a C module in a segment of its own
    (<MODULE><n>_FAR, class FAR_DATA, in the order of the definitions); the emitter names the original's far
    segments farNNN in address order, and the link map places those. They pair in that order (as objdiff.py)."""
    out = {}
    for m in cmods:
        names = []
        for f in (m + '.asm', m + '_d.asm'):
            path = os.path.join(srcdir, f)
            if not os.path.exists(path) or (m in far_kept and f == m + '_d.asm'):     # its far data stays assembler
                continue
            with open(path, encoding='utf-8') as fh:
                text = fh.read()
            for nm in re.findall(r'^(far\d{3}) SEGMENT\s*$', text, re.M):     # a segment that holds bytes
                if nm not in names and re.search(r'^%s SEGMENT\s*\n(?!%s ENDS)' % (nm, nm), text, re.M):
                    names.append(nm)
        cfar = [sg.name for sg in omf.read(os.path.join(objdir, m + '.obj'))[0].segments[1:]
                if (sg.cls or '').upper() == 'FAR_DATA' and sg.length]
        if not cfar and not names:
            continue
        if len(cfar) != len(names):
            raise emit.EmitError('%s.c: %d far segments, the original %d (%s)' % (m, len(cfar), len(names),
                                                                                 ', '.join(sorted(names))))
        out[m + '.obj'] = dict(zip(cfar, sorted(names)))
    return out


def dec_variant_patches(pid, srcdir, cmods, switch, kind='variant'):
    """{object: [(segment, offset, old bytes, new bytes)]}: a variant's hints.tsv rows ('variant', the bytes as
    '(74 -> EB)' in the evidence) that fall in a C module, at their offset in the module's code segment. The C stays
    the CD's; the linker patches the compiled bytes, and fails when they are not the CD's (docs/97-phase3.md).
    kind 'cpatch': the same for the program's own build (the switch column is ignored), where the release itself is
    the patched one: EOB2's GOG START.EXE holds GOG's crack, which the C does not."""
    rows = []
    path = os.path.join(ROOT, 'derived', 're', *pid.split('/'), 'hints.tsv')
    if not os.path.exists(path):        # a program without hints (the drivers)
        return {}
    with open(path, encoding='utf-8') as fh:
        for line in fh:
            f = line.rstrip('\n').split('\t')
            if f[0] == kind and len(f) > 4 and (kind == 'cpatch' or f[2] == switch):
                rows.append(f)
    out = {}
    for m in cmods:
        with open(os.path.join(srcdir, m + '.asm'), encoding='utf-8') as fh:
            text = fh.read()
        hit = re.search(r'^(\w+_TEXT) SEGMENT\s*\n; (\w+):([0-9a-f]+)-([0-9a-f]+),', text, re.M)
        if not hit:
            continue
        seg, space, lo, hi = hit.group(1), hit.group(2), int(hit.group(3), 16), int(hit.group(4), 16)
        for f in rows:
            sp, at = f[1].split(':')
            if sp != space or not lo <= int(at, 16) < hi:
                continue
            b = re.search(r'\(([0-9A-Fa-f ]+) -> ([0-9A-Fa-f ]+)\)', f[4])
            if not b:
                raise emit.EmitError('%s: variant row %s has no "(old -> new)" bytes' % (pid, f[1]))
            out.setdefault(m + '.obj', []).append((seg, int(at, 16) - lo, bytes.fromhex(b.group(1)),
                                                  bytes.fromhex(b.group(2))))
    return out


def build_dec(pid, pad=(), log=print, variant=None):
    """Phase 3: the committed source of pid with its C modules (modules.tsv) compiled in place of their assembler,
    linked into build/dec/ (build/dec-pad16/ ...): (identical, or for a shiftable build linked, message).

    Without a pad this is Y6's build, C0 and the library from the original objects (linkmap.json 'libobjects'), and
    the SHA-1 must be the original's: the hash gate (Z1). With pads (Z6) every assembler module is assembled with
    the switches as in Phase 2's shiftable builds, and a pad object goes before each C module where its assembler
    has a pad."""
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'dec'))
    import cc
    row = next(r for r in PROGRAMS if r[0] == pid)
    _pid, name, size, sha1, _ok = row
    switches = tuple(pad)
    if variant:
        _vid, _vp, switch, sha1 = next(v for v in VARIANTS if v[0] == variant)
        switches += (switch,)
    srcdir = os.path.join(emit.ASM_DIR, *pid.split('/'))
    decdir = os.path.join(DEC_DIR, *pid.split('/'))
    suffix = build_dir('const', pad) + ('-' + variant if variant else '')
    objdir = os.path.join(DEC_OBJ + suffix, *pid.split('/'))
    t0 = time.time()
    mods = dec_modules(pid)
    cmods = sorted(m for m, (st, _tc, _fl) in mods.items() if st in DEC_COMPILED)
    asm = sorted(f for f in os.listdir(srcdir) if f.endswith('.asm'))
    taken = {m + '_d' for m in cmods if mods[m][0] != 'c-code'}     # data files whose data the C defines (WP8)
    bss_kept = {m + '_d' for m in dec_bss_residue(pid) if m in cmods and mods[m][0] == 'c+residue'}
    far_kept = {m for m in dec_far_residue(pid) if m in cmods and mods[m][0] == 'c+residue'}
    data_kept = bss_kept | {m + '_d' for m in far_kept}     # the data files of which pieces stay assembler
    text_kept = {m for m in dec_text_residue(pid) if m in cmods and mods[m][0] == 'c+residue'}
    asm = [f for f in asm if f[:-4] not in taken or f[:-4] in data_kept]
    unknown = [m for m in mods if m + '.asm' not in asm]
    if unknown:
        return False, '%s: modules.tsv names modules the source does not have: %s' % (pid, ', '.join(unknown))
    with open(os.path.join(srcdir, 'linkmap.json'), encoding='utf-8') as fh:
        lmap = json.load(fh)
    libobj = {} if pad else {m: v for m, v in lmap.get('libobjects', {}).items() if m not in cmods}
    os.makedirs(objdir, exist_ok=True)
    for f in os.listdir(objdir):                      # no object of an earlier run may stand in for a module
        if f.endswith('.obj'):
            os.remove(os.path.join(objdir, f))
    assemble_set(srcdir, objdir, [f for f in asm if f[:-4] not in cmods and f[:-4] not in libobj
                                  and f[:-4] not in data_kept], switches)
    if data_kept:                                     # the _BSS and far pieces that stay assembler (dec_bss_residue,
        bssdir = os.path.join(objdir, 'bss')          # dec_far_residue)
        os.makedirs(bssdir, exist_ok=True)
        for d in sorted(data_kept):
            bss_only(os.path.join(srcdir, d + '.asm'), os.path.join(bssdir, d + '.asm'), far=d[:-2] in far_kept,
                     bss=d in bss_kept)
        assemble_set(bssdir, objdir, [d + '.asm' for d in sorted(data_kept)], switches)
    if text_kept:                                     # the empty code segments that stay assembler (dec_text_residue)
        textdir = os.path.join(objdir, 'text')
        os.makedirs(textdir, exist_ok=True)
        for m in sorted(text_kept):
            shutil.copyfile(os.path.join(srcdir, m + '.asm'), os.path.join(textdir, m + '_t.asm'))
        assemble_set(textdir, objdir, [m + '_t.asm' for m in sorted(text_kept)], switches)
    for m, (path, mname, offset) in libobj.items():
        with open(os.path.join(objdir, m + '.obj'), 'wb') as fh:
            fh.write(lib_module_bytes(os.path.join(ROOT, path), offset, mname))
    jobs = [dec_job(pid, m, mods[m]) for m in cmods]
    bad = []
    for m, r in zip(cmods, cc.compile(jobs)):
        if not r.ok:
            bad.append('%s.c: %s' % (m, '; '.join(r.messages) or 'no object'))
            continue
        shutil.copyfile(r.obj, os.path.join(objdir, m + '.obj'))
    if bad:
        return False, '%s: compile errors\n  %s' % (pid, '\n  '.join(bad))
    objects, npads = [], 0
    for o in lmap['objects']:
        m = o[:-4]
        if m in taken and m not in data_kept:
            continue
        if m in text_kept:
            objects.append(m + '_t.obj')
        if m in cmods:
            # the pads of the module and of its data file (<module>_d.asm, whose object the C replaces)
            pads = [x for f in (m + '.asm', m + '_d.asm') if os.path.exists(os.path.join(srcdir, f))
                    for x in asm_pads(os.path.join(srcdir, f)) if x[1] in module_defines(m + '.asm', pad)]
            if pads:
                objects.append(pad_object(objdir, m, pads, os.path.join(objdir, o)))
                npads += 1
        objects.append(o)
    # a data file's relocations (far pointers in its data) are its C module's, at the same offsets of _DATA: the C
    # defines the same bytes (objdiff.py)
    # (but those of far pieces that stay assembler, dec_far_residue)
    relocs = [[r[0][:-2] if r[0] in taken and not (r[0][:-2] in far_kept and re.match(r'far\d{3}$', r[1]))
               else r[0]] + r[1:] for r in lmap.get('relocs', [])]
    lk = link.Linker(dict(lmap, objects=objects, relocs=relocs), objdir, shifted=bool(pad),
                     overlay_tail=16 if 'TWIN16' in pad else 0,
                     seg_renames=dec_far_renames(srcdir, objdir, cmods, far_kept),
                     patches=dec_variant_patches(pid, srcdir, cmods, switch) if variant else
                     dec_variant_patches(pid, srcdir, cmods, None, 'cpatch') or None)
    data = lk.link()
    with open(os.path.join(objdir, lmap['output']), 'wb') as fh:
        fh.write(data)
    got = hashlib.sha1(data).hexdigest()
    same = got == sha1
    with open(os.path.join(objdir, 'built.json'), 'w', encoding='utf-8', newline='\n') as fh:
        json.dump({'program': pid, 'file': lmap['output'], 'sha1': got, 'original_sha1': sha1,
                   'c_modules': cmods}, fh, indent=1)
    if pad:
        with open(os.path.join(objdir, 'layout.json'), 'w', encoding='utf-8', newline='\n') as fh:
            lay = lk.layout()                        # for tools/oracle/lockstep.py, as build() writes it
            lay['pads'] = [x[:3] + [x[4]] for x in lmap.get('pads', ()) if x[3] in module_defines(x[0] + '.asm', pad)]
            json.dump(lay, fh)
        msg = '%s: %s with %d of %d modules in C built into build/dec%s (%d bytes, SHA-1 %s, %d pad objects, %.0f s)' % (
            pid, name, len(cmods), len(asm), suffix, len(data), got, npads, time.time() - t0)
        return not lk.warnings, msg + ''.join('\n  link: ' + w for w in lk.warnings)
    msg = '%s: %s%s with %d of %d modules in C and %d library objects %s (%d bytes, %.0f s)' % (
        pid, name, ' (%s)' % variant if variant else '', len(cmods), len(asm), len(libobj), 'identical' if same else 'DIFFERS: SHA-1 ' + got, len(data),
        time.time() - t0)
    if lk.warnings:
        msg += ''.join('\n  link: ' + w for w in lk.warnings)
    if not same:
        orig = find_original(name, size, sha1)
        if orig:
            with open(orig, 'rb') as fh:
                msg += '\n' + '\n'.join('  ' + x for x in link.diff_report(data, fh.read()))
    return same, msg


def build(pid, check=False, no_emit=False, unsure='const', log=print, pad=(), variant=None):
    """Build one program: (identical, or for a shiftable build linked, message). variant: an id from VARIANTS, whose
    switch is set and whose SHA-1 the build must have."""
    row = next(r for r in PROGRAMS if r[0] == pid)
    _pid, name, size, sha1, _ok = row
    want, switches = sha1, tuple(pad)
    if variant:
        _vid, _vp, switch, want = next(v for v in VARIANTS if v[0] == variant)
        switches += (switch,)
    # the committed source, or a variant's ('--unsure offset': never committed), which --no-emit then reuses
    top = emit.ASM_DIR if unsure == 'const' else os.path.join(ROOT, 'build', 'asm-src-unsure-' + unsure)
    srcdir = os.path.join(top, *pid.split('/'))
    suffix = build_dir(unsure, pad) + ('-' + variant if variant else '')
    objdir = os.path.join(emit.OBJ_DIR + suffix, *pid.split('/'))
    t0 = time.time()
    problems = []
    if no_emit or (switches and unsure == 'const'):
        modules = sorted(f for f in os.listdir(srcdir) if f.endswith('.asm'))
        assemble_set(srcdir, objdir, modules, switches)
        lmap_dir = srcdir
    else:
        orig = find_original(name, size, sha1)
        if orig is None:
            return False, '%s: original %s not found (tests/local.cfg)' % (pid, name)
        if check:
            out = tempfile.mkdtemp(prefix='eobasm-')
        else:
            out = srcdir
        e = emit.generate(orig, out, objdir, unsure, log=lambda m: log('  ' + m))
        if e.game_dir != pid:
            problems.append('database directory %s, expected %s' % (e.game_dir, pid))
        if check:
            problems += diff_dirs(srcdir, out)
        if switches:
            assemble_set(out, objdir, sorted(f for f in os.listdir(out) if f.endswith('.asm')), switches)
        lmap_dir = out
    with open(os.path.join(lmap_dir, 'linkmap.json'), encoding='utf-8') as fh:
        lmap = json.load(fh)
    lk = link.Linker(lmap, objdir, shifted=bool(pad), overlay_tail=16 if 'TWIN16' in pad else 0)
    data = lk.link()
    if check and not no_emit:
        shutil.rmtree(lmap_dir, ignore_errors=True)
    exe = os.path.join(objdir, lmap['output'])
    with open(exe, 'wb') as fh:
        fh.write(data)
    got = hashlib.sha1(data).hexdigest()
    same = got == want
    with open(os.path.join(objdir, 'built.json'), 'w', encoding='utf-8', newline='\n') as fh:
        # what the oracle's --rebuilt needs to put this file in place of the original (docs/96-phase2.md WP5)
        json.dump({'program': pid, 'file': lmap['output'], 'sha1': got, 'original_sha1': want}, fh, indent=1)
    with open(os.path.join(objdir, 'layout.json'), 'w', encoding='utf-8', newline='\n') as fh:
        lay = lk.layout()                            # for tools/oracle/lockstep.py (WP6)
        lay['pads'] = [x[:3] + [x[4]] for x in lmap.get('pads', ())                   # [module, segment, at, bytes]
                       if x[3] in module_defines(x[0] + '.asm', pad)]
        json.dump(lay, fh)
    if pad or unsure != 'const':                     # shiftable: built when it links (its replays decide the rest)
        msg = '%s: %s built into build/asm%s (%d bytes, SHA-1 %s, %.0f s)' % (pid, name, suffix, len(data), got,
                                                                           time.time() - t0)
        return not lk.warnings and not problems, msg + ''.join('\n  link: ' + w for w in lk.warnings)
    msg = '%s: %s%s %s (%d bytes, %.0f s)' % (pid, name, ' (%s)' % variant if variant else '',
                                             'identical' if same else 'DIFFERS: SHA-1 ' + got, len(data), time.time() - t0)
    if lk.warnings:
        msg += ''.join('\n  link: ' + w for w in lk.warnings)
    if not same:
        orig = find_original(name, size, want)
        if orig:
            with open(orig, 'rb') as fh:
                msg += '\n' + '\n'.join('  ' + x for x in link.diff_report(data, fh.read()))
    if problems:
        msg += ''.join('\n  check: ' + x for x in problems)
    return same and not problems, msg


def main(argv):
    opts = [a for a in argv if a.startswith('--')]
    unsure = 'const'
    if '--unsure' in argv:
        unsure = argv[argv.index('--unsure') + 1]
    variant = argv[argv.index('--variant') + 1] if '--variant' in argv else None
    lib = argv[argv.index('--lib') + 1] if '--lib' in argv else 'generated'
    args = [a for a in argv if not a.startswith('--') and a not in (unsure, variant, lib)]
    if '--list' in opts:
        for pid, name, size, sha1, ok in PROGRAMS:
            print('%-12s %-10s %7d %s%s' % (pid, name, size, sha1, '' if ok else '  (not yet)'))
        for vid, pid, switch, sha1 in VARIANTS:
            print('%-12s %-10s %7s %s  (variant of %s, switch %s)' % (vid, '', '', sha1, pid, switch))
        return 0
    pad = tuple(x for x in PAD_SETS if '--' + x.lower() in opts)
    if variant is not None:
        v = next((x for x in VARIANTS if x[0] == variant), None)
        if v is None:
            print('unknown variant: %s (--list)' % variant)
            return 2
        try:
            if '--dec' in opts:
                same, msg = build_dec(v[1], pad, variant=variant)
            else:
                same, msg = build(v[1], unsure=unsure, pad=pad, variant=variant)
        except (emit.EmitError, link.LinkError) as ex:
            same, msg = False, '%s: %s' % (variant, ex)
        print(msg, flush=True)
        return 0 if same else 1
    ids = args or [r[0] for r in PROGRAMS if r[4]]
    unknown = [i for i in ids if i not in {r[0] for r in PROGRAMS}]
    if unknown:
        print('unknown program: %s (--list)' % ', '.join(unknown))
        return 2
    if '--dec' in opts:
        ok = True
        for pid in ids:
            try:
                same, msg = build_dec(pid, pad)
            except (emit.EmitError, link.LinkError) as ex:
                same, msg = False, '%s: %s' % (pid, ex)
            print(msg, flush=True)
            ok &= same
        if not args and not pad:
            for vid, pid, _switch, _sha1 in VARIANTS:     # Z1 holds for the variants too
                try:
                    same, msg = build_dec(pid, variant=vid)
                except (emit.EmitError, link.LinkError) as ex:
                    same, msg = False, '%s: %s' % (vid, ex)
                print(msg, flush=True)
                ok &= same
        return 0 if ok else 1
    if lib != 'generated':
        if lib != 'original':
            print('--lib original or generated')
            return 2
        ok = True
        for pid in ids:
            try:
                same, msg = build_libobj(pid)
            except (emit.EmitError, link.LinkError) as ex:
                same, msg = False, '%s: %s' % (pid, ex)
            print(msg, flush=True)
            ok &= same
        return 0 if ok else 1
    ok = True
    for pid in ids:
        try:
            same, msg = build(pid, '--check' in opts, '--no-emit' in opts, unsure, pad=pad)
        except (emit.EmitError, link.LinkError) as ex:
            same, msg = False, '%s: %s' % (pid, ex)
        print(msg, flush=True)
        ok &= same
    if not args and not pad and unsure == 'const':
        for vid, pid, _switch, _sha1 in VARIANTS:     # Y5, from the source just built or checked
            same, msg = build(pid, variant=vid)
            print(msg, flush=True)
            ok &= same
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
