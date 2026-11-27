# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile a program's C modules and compare them with the original modules, in one step (docs/97-phase3.md WP2).

Usage: python -I tools/dec/match.py <program> [<module>...] [--func NAME] [--listing] [--quiet]

<program> is the database directory (eob1/start, eob2/setup, ...). Each module is compiled from
derived/dec/<program>/<module>.c with the toolchain and flags of its modules.tsv row (tools/dec/cc.py, the
include directories of tools/build/build.py --dec), and its object compared with the original's
(tools/dec/objdiff.py). Without modules, every module the table gives in a compiled state (c-code, c,
c+residue). A module with a .c file and no compiled state is compared too when it is named, with its row's
toolchain and flags. A module whose C is a common file (derived/dec/<game>/common/uses.tsv) is compiled under its
own name and compared with the module whose addresses the file's tags give (the same bytes: the hash gate of
build.py --dec checks the other program). Objects go to build/dec-match/<program>/.

The compare needs the reference objects of the byte-identical build (tools/build/build.py <program>).
Exit status 0 when every module compared is identical.
"""
import os, shutil, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'build')]
import build  # noqa: E402
import cc  # noqa: E402
import objdiff  # noqa: E402

OUT = os.path.join(ROOT, 'build', 'dec-match')


def match(pid, modules=(), only=None, listing=False, quiet=False, log=print):
    """Compile and compare; returns {module: identical}."""
    rows = build.dec_modules(pid)
    if not rows:
        raise SystemExit('%s: no derived/dec/%s/modules.tsv' % (pid, pid))
    if not modules:
        modules = sorted(m for m, (st, _tc, _fl) in rows.items() if st in build.DEC_COMPILED)
    bad = [m for m in modules if m not in rows or rows[m][1] == '-']
    if bad:
        raise SystemExit('%s: no toolchain in modules.tsv for %s' % (pid, ', '.join(bad)))
    none = [m for m in modules if build.dec_source(pid, m)[0] is None]
    if none:
        raise SystemExit('%s: no C file for %s' % (pid, ', '.join(none)))
    jobs = [build.dec_job(pid, m, rows[m]) for m in modules]
    out = os.path.join(OUT, *pid.split('/'))
    os.makedirs(out, exist_ok=True)
    res = {}
    for m, r in zip(modules, cc.compile(jobs)):
        for msg in r.messages:
            if not quiet:
                log('  ' + msg)
        if not r.ok:
            log('%s %s: compile failed' % (pid, m))
            res[m] = False
            continue
        obj = os.path.join(out, m + '.obj')
        shutil.copyfile(r.obj, obj)
        path, tags = build.dec_source(pid, m)
        rep = objdiff.compare(tags[0], tags[1], path, obj)
        log('%s %s: %s' % (pid, m, 'identical' if rep.identical else 'differs'))
        if not quiet or not rep.identical:
            log(rep.text(listing=listing, only=only))
        res[m] = rep.identical
    return res


def main(argv):
    flags = {'--listing', '--quiet'}
    only = argv[argv.index('--func') + 1] if '--func' in argv else None
    args = [a for a in argv if a not in flags and a != '--func' and a != only]
    if not args:
        print(__doc__)
        return 2
    res = match(args[0], args[1:], only, '--listing' in argv, '--quiet' in argv)
    return 0 if all(res.values()) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
