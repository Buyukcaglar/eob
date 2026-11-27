# SPDX-License-Identifier: GPL-3.0-or-later
"""Compile C modules with the original Borland compilers in headless DOSBox-X (docs/97-phase3.md WP1).

Usage: python -I tools/dec/cc.py <toolchain> <file.c>... [--flags "-ms -O"] [-I dir]... [--out dir] [--no-cache]

Toolchains (tools/build/dosrun.py): tcpp100 (Turbo C++ 1.00, EOB1), bcpp20 (Borland C++ 2.0, EOB2), bcpp31
(Borland C++ 3.1, EOB3's CHGEN.EXE). Each file is compiled with `-c -y` (an object with line numbers: tools/dec
objdiff.py finds the functions by them; they change no code) plus its flags. The sources and the headers of the
include directories (the source's own directory first) are copied into a fresh work folder, which DOSBox-X mounts
as C:; a TURBOC.CFG there replaces the one beside the compiler, so nothing but the given flags and the compiler's
own INCLUDE directory takes part. File names must be DOS 8.3 names.

Objects are cached in build/dec-cc/cache/ by the SHA-1 of the toolchain, the flags, the source and every header it
can see, so an unchanged module is not compiled again. Several files go to one DOSBox-X run (about a second to
start), and several runs go side by side.

As a library: compile(jobs) with jobs [Job(src, toolchain, flags, includes, name)] gives [Result(obj, messages,
ok)]. name is the module the object is for, when it is not the source's own name: a file of derived/dec/<game>/common/
is compiled once for each program module it is (tools/build/build.py dec_source), under that module's name, which
the compiler writes into the object (the code segment SEG13_TEXT of seg13.c in the large model).
"""
import concurrent.futures, glob, hashlib, os, re, shutil, sys, threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'build'))
import dosrun  # noqa: E402

CACHE = os.path.join(ROOT, 'build', 'dec-cc', 'cache')
WORK = os.path.join(ROOT, 'build', 'dec-cc', 'work')
VERSION = 'cc5'                                  # part of the cache key: change it when the command line changes
COMPILER = {'tcpp100': 'TCC', 'bcpp20': 'BCC', 'bcpp31': 'BCC'}
BATCH = 24                                       # files per DOSBox-X run
# BC++ 2.0 and TC++ 1.00 were unpacked from their disks without their installers, which leaves the SYS headers in
# INCLUDE itself; the work folder gets a SYSINC\SYS\ with copies, last on the include path, so that <sys/stat.h>
# finds them
SYS_FLAT = {'bcpp20': ('STAT.H', 'TIMEB.H', 'TYPES.H'), 'tcpp100': ('STAT.H', 'TIMEB.H', 'TYPES.H')}
DOSNAME = re.compile(r'^[A-Za-z0-9_$~!#%&\-{}@^]{1,8}$')
_seq = [0]
_lock = threading.Lock()


class Job:
    def __init__(self, src, toolchain, flags=(), includes=(), name=None):
        if toolchain not in COMPILER:
            raise ValueError('toolchain %s: one of %s' % (toolchain, ', '.join(COMPILER)))
        self.src = os.path.abspath(src)
        self.toolchain = toolchain
        self.flags = list(flags)
        self.includes = [os.path.dirname(self.src)] + [os.path.abspath(d) for d in includes]
        stem, ext = os.path.splitext(os.path.basename(src))
        if not DOSNAME.match(stem) or ext.lower() != '.c':
            raise ValueError('%s: not a DOS 8.3 name ending in .c' % src)
        if name is not None and not DOSNAME.match(name):
            raise ValueError('%s: module name %s is not a DOS 8.3 name' % (src, name))
        self.stem = (name or stem).upper()        # the file's name in the work folder, and so the object's names

    def headers(self):
        """[(dos dir index, file name, path)] of the headers the job can see, in search order."""
        out = []
        for i, d in enumerate(self.includes):
            for p in sorted(glob.glob(os.path.join(d, '*.h')) + glob.glob(os.path.join(d, '*.H'))):
                out.append((i, os.path.basename(p).upper(), p))
        return out

    def key(self):
        h = hashlib.sha1()
        h.update(('%s\0%s\0%s\0%s\0' % (VERSION, self.toolchain, ' '.join(self.flags), self.stem)).encode())
        with open(self.src, 'rb') as fh:
            h.update(fh.read())
        for i, name, p in self.headers():
            h.update(('\0%d/%s\0' % (i, name)).encode())
            with open(p, 'rb') as fh:
                h.update(fh.read())
        return h.hexdigest()

    def command(self):
        inc = ';'.join(['C:\\INC%d' % i for i in range(len(self.includes))] + ['D:\\INCLUDE'] +
                       (['C:\\SYSINC'] if self.toolchain in SYS_FLAT else []))
        return '%s -c -y %s -I%s %s.C' % (COMPILER[self.toolchain], ' '.join(self.flags), inc, self.stem)


class Result:
    def __init__(self, job, obj, messages, cached=False):
        self.job, self.obj, self.messages, self.cached = job, obj, messages, cached

    @property
    def ok(self):
        return self.obj is not None

    def errors(self):
        return [m for m in self.messages if m.startswith(('Error', 'Fatal'))]

    def warnings(self):
        return [m for m in self.messages if m.startswith('Warning')]


MESSAGE = re.compile(r'^(Error|Warning|Fatal)\b')


def _messages(text, stem):
    """The compiler's error and warning lines for one file, the path made the host's."""
    out = []
    for line in text.splitlines():
        line = line.rstrip()
        if MESSAGE.match(line):
            out.append(line)
    return out


def _run_batch(jobs, log):
    with _lock:
        _seq[0] += 1
        n = _seq[0]
    work = os.path.join(WORK, 'w%d_%d' % (os.getpid(), n))
    shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work)
    try:
        dirs = {}
        for j in jobs:
            shutil.copyfile(j.src, os.path.join(work, j.stem + '.C'))
            for i, name, p in j.headers():
                d = os.path.join(work, 'INC%d' % i)
                os.makedirs(d, exist_ok=True)
                dirs.setdefault((i, name), p)
                if dirs[(i, name)] != p:
                    raise ValueError('header %s: two directories of index %d in one batch' % (name, i))
                shutil.copyfile(p, os.path.join(d, name))
        if jobs[0].toolchain in SYS_FLAT:
            d = os.path.join(work, 'SYSINC', 'SYS')
            os.makedirs(d)
            inc = os.path.join(dosrun.TOOLCHAINS[jobs[0].toolchain], 'INCLUDE')
            for name in SYS_FLAT[jobs[0].toolchain]:
                shutil.copyfile(os.path.join(inc, name), os.path.join(d, name))
        with open(os.path.join(work, 'TURBOC.CFG'), 'w', newline='\r\n') as fh:
            fh.write('\n')
        cmds = []
        for j in jobs:
            cmds.append(j.command())
        text = dosrun.run(work, jobs[0].toolchain, cmds, timeout=60 + 10 * len(jobs))
        parts = dosrun.split(text, len(jobs))
        out = []
        for j, part in zip(jobs, parts):
            msgs = _messages(part, j.stem)
            obj = os.path.join(work, j.stem + '.OBJ')
            if not os.path.exists(obj) or any(m.startswith(('Error', 'Fatal')) for m in msgs):
                if not part.strip():
                    msgs.append('Fatal: no compiler output (DOSBox-X run failed)')
                out.append(Result(j, None, msgs))
                continue
            key = j.key()
            os.makedirs(CACHE, exist_ok=True)
            dst = os.path.join(CACHE, key + '.obj')
            shutil.copyfile(obj, dst)
            with open(os.path.join(CACHE, key + '.msg'), 'w', encoding='utf-8', newline='\n') as fh:
                fh.write('\n'.join(msgs) + ('\n' if msgs else ''))
            out.append(Result(j, dst, msgs))
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def compile(jobs, parallel=4, cache=True, log=None):
    """[Result] in the order of jobs."""
    res = [None] * len(jobs)
    todo = []
    for i, j in enumerate(jobs):
        if cache:
            key = j.key()
            obj = os.path.join(CACHE, key + '.obj')
            if os.path.exists(obj):
                msg = os.path.join(CACHE, key + '.msg')
                msgs = open(msg, encoding='utf-8').read().splitlines() if os.path.exists(msg) else []
                res[i] = Result(j, obj, msgs, cached=True)
                continue
        todo.append(i)
    batches = []
    by_tc = {}
    for i in todo:
        by_tc.setdefault(jobs[i].toolchain, []).append(i)
    for tc, idx in by_tc.items():
        seen = []                                 # two files of one stem cannot share a work folder
        for i in idx:
            for b in batches:
                if b[0] == tc and len(b[1]) < BATCH and all(jobs[k].stem != jobs[i].stem for k in b[1]):
                    b[1].append(i)
                    break
            else:
                batches.append((tc, [i]))
            seen.append(i)
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, parallel)) as ex:
        futs = {ex.submit(_run_batch, [jobs[i] for i in idx], log): idx for _tc, idx in batches}
        for f in concurrent.futures.as_completed(futs):
            for i, r in zip(futs[f], f.result()):
                res[i] = r
    return res


def main(argv):
    if len(argv) < 2 or argv[0] not in COMPILER:
        print(__doc__)
        return 2
    tc, rest = argv[0], argv[1:]
    flags, incs, out, cache, files = [], [], None, True, []
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == '--flags':
            flags = rest[i + 1].split()
            i += 2
        elif a == '-I':
            incs.append(rest[i + 1])
            i += 2
        elif a == '--out':
            out = rest[i + 1]
            i += 2
        elif a == '--no-cache':
            cache = False
            i += 1
        else:
            files.append(a)
            i += 1
    jobs = [Job(f, tc, flags, incs) for f in files]
    bad = 0
    for r in compile(jobs, cache=cache):
        print('%s: %s%s' % (r.job.src, 'ok' if r.ok else 'FAILED', ' (cached)' if r.cached else ''))
        for m in r.messages:
            print('  ' + m)
        if r.ok and out:
            os.makedirs(out, exist_ok=True)
            shutil.copyfile(r.obj, os.path.join(out, r.job.stem.lower() + '.obj'))
        bad += not r.ok
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
