# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 4 tools (docs/98-phase4.md WP2, WP10): the lowering pass (tools/port/lower16.py), the residue's BSS
(tools/port/build.py bss_residue) and the comparison of native runs with the oracle (tools/port/run.py).

The lowering tests compile a small C file through lower16 and the host compiler and check that its expressions
have Borland's 16-bit results; they are skipped when clang is not installed. The probes (PROBES) are compiled and run
three ways, natively through lower16, with Turbo C++ 1.00 and with Borland C++ 2.0 in headless DOSBox-X
(tools/build/dosrun.py; skipped when DOSBox-X or the compilers are not in tools/external), and every line of output
must be equal (N3). Run:
python -I -m unittest discover -s tests/unit
"""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'port')]
import lower16  # noqa: E402
import native  # noqa: E402


def _port_module(name):
    """tools/port/<name>.py by path: other tests import tests/run.py and tools/build/build.py under the same names."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('port_' + name, os.path.join(ROOT, 'tools', 'port', name + '.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

SNIPPET = r"""
#include <stdio.h>
int i7 = 0x7FFF, im = -1;
unsigned uf = 0xFFFF;
char c80 = (char)0x80;
unsigned char uc = 200;
long l;
int main(void)
{
    int r = 0;
    r |= ((i7 + 1) < 0) << 0;               /* int overflow wraps at 16 bits */
    r |= ((unsigned)(uf + 1) == 0) << 1;    /* unsigned wraps */
    r |= (c80 < 0) << 2;                    /* char is signed */
    r |= (sizeof(int) == 2) << 3;
    r |= (sizeof(long) == 4) << 4;
    r |= ((im >> 1) == -1) << 5;            /* arithmetic shift */
    r |= ((uf / 2) == 0x7FFF) << 6;
    r |= (40000 > 0) << 7;                  /* 40000 is long */
    l = i7 * 2;                             /* the product is int: -2 */
    r |= (l == -2) << 8;
    r |= ((uc * uc) == 0x9C40 - 0x10000) << 9;  /* int: 40000 wraps to -25536 */
    r |= ((-1 < uf) == 0) << 10;            /* -1 converts to unsigned 0xFFFF */
    printf("%d\n", r);
    return 0;
}
"""


# Probe expressions: (format, expression); a long is printed as its two 16-bit halves (the host's printf has no
# Borland long). The globals hide the values from constant folding.
PROBE_GLOBALS = r"""
int i7 = 0x7FFF, im = -1, i300 = 300, m7 = -7, two = 2;
unsigned uf = 0xFFFF, u1 = 1;
char c80 = (char)0x80, c200 = (char)200;
unsigned char uc = 200, uc250 = 250;
long lv = 1, lm = -1;
unsigned long ul = 0xFFFFFFFFUL;
"""
PROBES = [
    ('%d', 'i7 + 1'), ('%u', 'uf + 1'), ('%d', 'c80'), ('%d', 'sizeof(int)'), ('%d', 'sizeof(long)'),
    ('%d', 'sizeof(short)'), ('%d', 'im >> 1'), ('%u', 'uf / 2'), ('%d', '40000 > 0'), ('%d', 'sizeof(40000)'),
    ('%d', 'i7 * 2'), ('%d', 'uc * uc'), ('%d', '-1 < uf'), ('%d', 'sizeof(0x8000)'), ('%u', '0x8000 >> 1'),
    ('%d', '1 << 15'), ('%u', 'u1 << 15'), ('%d', 'i7 << 1'), ('%d', 'm7 / two'), ('%d', 'm7 % two'),
    ('%d', 'i300 * i300'), ('L', '(long)i300 * i300'), ('%d', 'lm < uf'), ('%d', 'c200 + 1'), ('%d', 'uc - 201'),
    ('L', 'ul + 1'), ('%d', '(int)40000L'), ('%u', '1 ? im : uf'), ('L', 'lv << 20'), ('%u', 'uf % 7'),
    ('%d', '(uc250 += 10, uc250)'), ('%d', 'i7 + i7 > 0'), ('L', 'i7 + 1L'), ('%u', '(unsigned)m7 >> 1'),
    ('%d', '(char)(c200 * 2)'), ('L', 'lm >> 4'), ('L', '(unsigned long)lm >> 4'), ('%d', 'sizeof(uc + uc)'),
    ('%d', '~uc'), ('%u', '-u1'), ('%d', '!uf'), ('%d', 'uf == -1'), ('%d', 'c80 == 0x80'),
]


# Where a compiler's code, not C's rules, decides the result, and the lowering cannot follow: Turbo C++ 1.00 and
# Borland C++ 2.0 test a sum against 0 with the flags of its ADD (jg after add: SF == OF), so an overflowing sum
# compares as the exact value (0x7FFF + 0x7FFF > 0 is true), where C's 16-bit sum is -2. Recorded here so that a
# change shows; the replays' digests (tools/port/check.py) would show such a case in the game.
QUIRKS = {('tcpp100', 'i7 + i7 > 0'): ('1', '0'), ('bcpp20', 'i7 + i7 > 0'): ('1', '0')}


def probe_source():
    out = ['int printf(const char *fmt, ...);', PROBE_GLOBALS, 'int main(void)', '{']
    for fmt, e in PROBES:
        if fmt == 'L':
            out.append('    { long v = (long)(%s); printf("%%u %%u\\n", (unsigned)((unsigned long)v >> 16), '
                       '(unsigned)v); }' % e)
        else:
            out.append('    printf("%s\\n", %s);' % (fmt, e))
    out += ['    return 0;', '}', '']
    return '\n'.join(out)


def have_clang():
    try:
        return subprocess.run([native.cc(), '--version'], capture_output=True).returncode == 0
    except OSError:
        return False


class TypeRewrite(unittest.TestCase):
    def test_tokens(self):
        src = 'unsigned long a; long b; unsigned c; unsigned int d; int e; short f; char *g;'
        out = lower16.rewrite_types(src)
        self.assertIn('unsigned int a', out)
        self.assertIn('int b', out)
        self.assertIn('unsigned short c', out)
        self.assertIn('unsigned short d', out)
        self.assertIn('short e', out)
        self.assertIn('char *g', out)

    def test_comments_and_strings_untouched(self):
        out = lower16.rewrite_types('/* int */ char *s = "long int";')
        self.assertIn('/* int */', out)
        self.assertIn('"long int"', out)


class Hooks(unittest.TestCase):
    def test_hook_and_skip(self):
        out = lower16.add_hooks('void f(void)\n{\n    a();\n}\n\nvoid g(void)\n{\n    b();\n}\n',
                                [('f', 1), ('g', 5, 'skip')])
        self.assertIn('void f(void)\n{\n    rtl_hook(1);\n    a();', out)
        self.assertIn('void g(void)\n{\n    if (rtl_skip(5))\n        return;\n    b();', out)


@unittest.skipUnless(have_clang(), 'clang is not installed')
class Lowering(unittest.TestCase):
    def test_borland_results(self):
        with tempfile.TemporaryDirectory() as d:
            src = os.path.join(d, 't.c')
            low = os.path.join(d, 't_low.c')
            with open(src, 'w') as fh:
                fh.write(SNIPPET.replace('#include <stdio.h>', 'int printf(const char *, ...);'))
            lower16.run(src, low, [], [], cc=native.cc(), target=native.TARGET)
            exe = os.path.join(d, 't.exe' if native.WIN else 't')
            native.compile_exe([low], exe)
            r = subprocess.run([exe], capture_output=True, text=True)
            self.assertEqual(r.stdout.strip(), str((1 << 11) - 1))


@unittest.skipUnless(have_clang(), 'clang is not installed')
class Probes(unittest.TestCase):
    def native(self, d):
        src = os.path.join(d, 'probe.c')
        low = os.path.join(d, 'probe_low.c')
        with open(src, 'w') as fh:
            fh.write(probe_source())
        lower16.run(src, low, [], [], cc=native.cc(), target=native.TARGET)
        exe = os.path.join(d, 'probe.exe' if native.WIN else 'probe')
        native.compile_exe([low], exe)
        return subprocess.run([exe], capture_output=True, text=True).stdout.split()

    def borland(self, d, toolchain, cc):
        import importlib.util
        spec = importlib.util.spec_from_file_location('dosrun', os.path.join(ROOT, 'tools', 'build', 'dosrun.py'))
        dosrun = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(dosrun)
        if not os.path.exists(dosrun.DOSBOX) or not os.path.isdir(dosrun.TOOLCHAINS[toolchain]):
            self.skipTest('DOSBox-X or %s is not in tools/external' % toolchain)
        work = os.path.join(d, toolchain)
        os.makedirs(work)
        with open(os.path.join(work, 'PROBE.C'), 'w', newline='\r\n') as fh:
            fh.write(probe_source())
        log = dosrun.run(work, toolchain, ['%s -ml -ID:\\INCLUDE -LD:\\LIB PROBE.C' % cc, 'PROBE.EXE'], timeout=90)
        return dosrun.split(log, 2)[1].split()

    def test_borland_equal(self):
        with tempfile.TemporaryDirectory() as d:
            mine = self.native(d)
            self.assertTrue(mine, 'the native probe printed nothing')
            for toolchain, cc in (('tcpp100', 'tcc'), ('bcpp20', 'bcc')):
                theirs = self.borland(d, toolchain, cc)
                self.assertEqual(len(theirs), len(mine), '%s: %r' % (toolchain, theirs))
                # one line per probe: a long is two numbers
                rows, k = [], 0
                for fmt, e in PROBES:
                    n = 2 if fmt == 'L' else 1
                    rows.append((e, mine[k:k + n], theirs[k:k + n]))
                    k += n
                bad = []
                for e, a, b in rows:
                    q = QUIRKS.get((toolchain, e))
                    if q and (b[0], a[0]) == q:
                        continue
                    if a != b:
                        bad.append((e, a, b))
                self.assertFalse(bad, '%s differs: %s' % (toolchain, bad))


class Residue(unittest.TestCase):
    def test_bss_labels(self):
        build = _port_module('build')
        rows = build.bss_residue('eob1/eob')
        if not rows:
            self.skipTest('no residue rows')
        names = dict(rows)
        self.assertIn('party', names)
        self.assertTrue(all(size > 0 for _n, size in rows))


class Compare(unittest.TestCase):
    def test_prefix_and_marks(self):
        run = _port_module('run')
        with tempfile.TemporaryDirectory() as d:
            a, g = os.path.join(d, 'a.hashes'), os.path.join(d, 'g.hashes')
            with open(g, 'w') as fh:
                fh.write('EOBHASHES 1\n@0 frame aa\n@3 frame bb\n@4 opl 11\n@9 mark m bb\n')
            with open(a, 'w') as fh:
                fh.write('EOBHASHES 1\n@0 frame aa\n@5 frame bb\n@6 opl 11\n@9 mark m bb\n')
            ok, lines = run.compare(a, g)
            self.assertTrue(ok, lines)
            with open(a, 'w') as fh:            # free mode: a frame the oracle never showed fails
                fh.write('EOBHASHES 1\n@0 frame aa\n@2 frame cc\n@6 opl 11\n@9 mark m aa\n')
            ok, lines = run.compare(a, g)
            self.assertFalse(ok)


if __name__ == '__main__':
    unittest.main()
