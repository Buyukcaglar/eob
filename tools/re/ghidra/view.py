# SPDX-License-Identifier: GPL-3.0-or-later
"""The Ghidra view of the analysis database (docs/94-phase1.md WP9).

  python -I tools/re/ghidra/view.py import <program or dir>... [--project dir/name] [--analyse]
  python -I tools/re/ghidra/view.py export <program or dir>... [--project dir/name]
  python -I tools/re/ghidra/view.py decompile <program or dir>... [--project dir/name]

import writes each target program's layout (layout.py, build/ghidra/layout/) and builds it in the Ghidra project
(default build/ghidra/eob/eob.gpr) with the PyGhidra venv (pyg.py): memory, the database's instructions and
functions, names from names.tsv. Open the project in Ghidra (ghidraRun) to browse and decompile; import again after
the database changes (it replaces the programs).

export reads back the names a user gave in Ghidra (functions and labels whose source is USER_DEFINED) and writes
them as 'name' rows into the program's hints.tsv (hand-made input; the next propagate.py run puts them into
names.tsv with source 'hand'). A row for the same address is replaced. Addresses map back through the layout:
overlay blocks to o<stub>:off, DGROUP to DGROUP:off, the rest of the image to seg:off with the code segment that
holds it.

decompile writes Ghidra's draft C of every function of each program (imported before) into
build/dec-draft/<game>/<program>/, one file per function named by its database address (0000_0239.c, o2106_0c77.c),
headed by that address: the starting point of a C function in Phase 3 (docs/97-phase3.md section 4), never committed.
"""
import base64, datetime, glob, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
import cfg  # noqa: E402
import propagate  # noqa: E402
from image import Program  # noqa: E402
import layout  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
OUT = os.path.join(ROOT, 'build', 'ghidra')


def venv_python():
    for d in sorted(glob.glob(os.path.join(ROOT, 'tools', 'external', 'pyghidra-venv-*'))):
        for exe in (os.path.join(d, 'Scripts', 'python.exe'), os.path.join(d, 'bin', 'python')):
            if os.path.exists(exe):
                return exe
    raise SystemExit('no PyGhidra venv in tools/external/ (tools/toolchain.lock: jpype1)')


def pyg(*args):
    cmd = [venv_python(), '-I', os.path.join(HERE, 'pyg.py')] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True)
    for line in r.stdout.splitlines():
        print(line)
    if r.returncode:
        sys.stderr.write('\n'.join(l for l in r.stderr.splitlines() if not l.startswith(('INFO', 'WARN')))[-4000:])
        raise SystemExit(r.returncode)


def to_db(lin, kind, d, p):
    """Database address of a linear address in the Ghidra program described by layout d."""
    base = d['segments']['base']
    if d['segments']['dgroup'] and kind == 'data':
        lo = int(d['segments']['dgroup'], 16) * 16
        if lo <= lin < lo + 0x10000:
            return 'DGROUP:%04x' % (lin - lo)
    for b in d['blocks']:
        if b['name'].startswith('ovl_'):
            n = len(base64.b64decode(b['bytes']))
            if b['lin'] <= lin < b['lin'] + n:
                return 'o%s:%04x' % (b['name'][4:], lin - b['lin'])
    img = lin - base * 16
    if 0 <= img < len(p.image):
        return p.fmt('r', img)
    return None


def hints_path(label, sha1):
    path = os.path.join(propagate.DERIVED, label, 'hints.tsv')
    if not os.path.exists(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write('# Hand-made analysis input (docs/94-phase1.md §4). Rows: kind<TAB>address<TAB>...\nsha1\t%s\n'
                     % sha1)
    return path


def merge(path, rows):
    """Replace or add name rows (address -> name) in a hints.tsv."""
    with open(path, encoding='utf-8') as fh:
        lines = fh.read().splitlines()
    keep = [l for l in lines if not (l.startswith('name\t') and l.split('\t')[1] in rows)]
    stamp = datetime.date.today().isoformat()
    if '# Names given in the Ghidra view (view.py export).' not in keep:
        keep.append('# Names given in the Ghidra view (view.py export).')
    keep += ['name\t%s\t%s\tGhidra view %s' % (a, n, stamp) for a, n in sorted(rows.items())]
    with open(path, 'w', encoding='utf-8', newline='\n') as fh:
        fh.write('\n'.join(keep) + '\n')


def main(argv):
    cmd = argv[0]
    proj = os.path.join(OUT, 'eob', 'eob')
    if '--project' in argv:
        proj = argv[argv.index('--project') + 1]
        argv = [x for x in argv if x != proj]
    args = [x for x in argv[1:] if not x.startswith('--')]
    found = propagate.find_targets(args)
    ldir = os.path.join(OUT, 'layout')
    os.makedirs(ldir, exist_ok=True)
    pdir, pname = os.path.dirname(proj), os.path.basename(proj)
    if cmd == 'import':
        jsons = []
        for label, path in sorted(found.items()):
            L = layout.Layout(path)
            fn = os.path.join(ldir, label.replace('/', '_') + '.json')
            with open(fn, 'w', encoding='utf-8') as fh:
                json.dump(L.describe(), fh)
            jsons.append(fn)
        pyg('import', pdir, pname, *(jsons + (['--analyse'] if '--analyse' in argv else [])))
    elif cmd == 'decompile':
        for label, path in sorted(found.items()):
            fn = os.path.join(ldir, label.replace('/', '_') + '.json')
            if not os.path.exists(fn):
                raise SystemExit('%s: not imported (view.py import first)' % label)
            with open(fn, encoding='utf-8') as fh:
                d = json.load(fh)
            out = os.path.join(OUT, 'decompile.json')
            pyg('decompile', pdir, pname, label.replace('/', '_'), out)
            with open(out, encoding='utf-8') as fh:
                funcs = json.load(fh)
            p = Program(path)
            ddir = os.path.join(ROOT, 'build', 'dec-draft', *label.split('/'))
            os.makedirs(ddir, exist_ok=True)
            n = 0
            for f in funcs:
                a = to_db(f['lin'], 'func', d, p)
                if a is None:
                    continue
                with open(os.path.join(ddir, a.replace(':', '_') + '.c'), 'w', encoding='utf-8', newline='\n') as fh:
                    fh.write('/*@ %s */ /* Ghidra draft of %s */\n%s' % (a, f['name'], f['c']))
                n += 1
            print('%s: %d drafts in %s' % (label, n, ddir))
    elif cmd == 'export':
        out = os.path.join(OUT, 'export.json')
        pyg('export', pdir, pname, out)
        with open(out, encoding='utf-8') as fh:
            names = json.load(fh)
        for label, path in sorted(found.items()):
            fn = os.path.join(ldir, label.replace('/', '_') + '.json')
            if not os.path.exists(fn):
                continue
            with open(fn, encoding='utf-8') as fh:
                d = json.load(fh)
            p = Program(path)
            rows = {}
            for n in names:
                if n['program'] == label.replace('/', '_'):
                    a = to_db(n['lin'], n['kind'], d, p)
                    if a:
                        rows[a] = n['name']
            if rows:
                merge(hints_path(label, d['sha1']), rows)
                print('%s: %d names into hints.tsv' % (label, len(rows)))
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
