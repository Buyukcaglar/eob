# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the automap's level tool (tools/inspect/levels.py): how it reads the inspector's views for the
replay consistency check, on synthetic views (no game files, no amtool). The models themselves are held to
tests/golden/automap/ by levels.py."""
import os, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'inspect')]
import levels  # noqa: E402


def view(mark, level, x, y, cell, objects=()):
    out = ['mark %s program p' % mark, 'pos level %d sub 0 x %d y %d dir 1' % (level, x, y)]
    out += ['row %02d %s' % (r, ' '.join([cell] * 32)) for r in range(32)]
    return out + list(objects)


class Marks(unittest.TestCase):
    def marks(self, lines):
        fd, path = tempfile.mkstemp(suffix='.inspect')
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
        try:
            return list(levels.marks(path))
        finally:
            os.remove(path)

    def test_eob12(self):
        got = self.marks(['mark 0 program p', 'nogame'] + view('1', 2, 3, 4, '01020304.0.0.0'))
        self.assertEqual(len(got), 1)
        mark, level, sub, x, y, rows, objects = got[0]
        self.assertEqual((mark, level, sub, x, y, objects), ('1', 2, 0, 3, 4, ''))
        self.assertEqual(rows[5][7], '01020304.0.0.0')

    def test_level0_skipped(self):
        self.assertEqual(self.marks(view('1', 0, 3, 4, '00.0.0.0')), [])

    def test_eob3_objects(self):
        objs = ['object 1001 at 5,6 place 0 region 10 hp - flags 8000 class marble door',
                'object 12 at 5,6 place 0 region 0 hp 7 class troll']
        got = self.marks(view('2', 3, 7, 24, 'ff.0.0.0', objs))
        self.assertEqual(got[0][6], '1001 5 6 10 32768\n')


if __name__ == '__main__':
    unittest.main()
