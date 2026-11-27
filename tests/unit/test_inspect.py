# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the inspector's oracle-side views (tools/inspect/views.py), on synthetic state bytes: no game
files. The native side (src/inspect/inspect.c) is held to the same text by tools/inspect/check.py."""
import os, struct, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'inspect')]
import views  # noqa: E402


def eob1_state(block=10 + 15 * 32, direction=1):
    """the state's variables as EOB1's digest orders them, mostly zero"""
    level = struct.pack('<hhh', 1, block, direction) + bytes(0x40 - 6)
    party = bytearray(0xF3 * 6)
    party[1] = 1
    party[2:6] = b'ANN\0'
    party[0x1B], party[0x1C], party[0x1D] = 17, 20, 0xF8            # hp 17/20, ac -8
    party[0x24] = 3
    items = bytearray(0x0E * 500)
    struct.pack_into('<bbBbbbhhhbb', items, 5 * 0x0E, 0, 0, 0x80, 39, 31, 2, 7 + 3 * 32, 0, 0, 1, 0)   # item 5
    struct.pack_into('<bbBbbbhhhbb', items, 6 * 0x0E, 0, 0, 0, 1, 2, 0, 7 + 3 * 32, 0, 0, 2, 0)      # elsewhere
    monsters = bytearray(0x1C * 30)
    struct.pack_into('<bbHbb', monsters, 2 * 0x1C, 4, 1, 20 + 8 * 32, 4, 2)
    struct.pack_into('<hh', monsters, 2 * 0x1C + 0x0C, 9, 5)
    level_map = bytearray(9 * 1024)
    level_map[0:4] = b'\x01\x02\x03\x04'
    level_map[4] = 3
    struct.pack_into('<HH', level_map, 5, 0x10, 0x20)
    rows = [('timerTicks', 4), ('gameTicks', 4), ('party', len(party)), ('currentLevel', len(level)),
            ('items', len(items)), ('itemTypes', 0x3C0), ('monsters', len(monsters)), ('levelMap', len(level_map)),
            ('flyingObjects', 0xB4)]
    data = bytes(8) + bytes(party) + level + bytes(items) + bytes(0x3C0) + bytes(monsters) + bytes(level_map) + \
        bytes(0xB4)
    return data, rows


class ViewsTest(unittest.TestCase):
    def test_eob1(self):
        data, rows = eob1_state()
        out = views.views('eob1', 'here', 'eob', data, rows)
        self.assertEqual(out[0], 'mark here program eob')
        self.assertEqual(out[1], 'pos level 1 sub 0 x 10 y 15 dir 1')
        self.assertEqual(len([l for l in out if l.startswith('row ')]), 32)
        self.assertTrue(out[2].startswith('row 00 01020304.3.10.20 00000000.0.0.0 '))
        self.assertIn('monster 2 type 4 unit 1 at 20,8 pos 4 dir 2 mode 0 flags 0 hp 5/9', out)
        self.assertIn('item 5 type 31 icon 39 flags 80 at 7,3 pos 2', out)
        self.assertFalse(any(l.startswith('item 6 ') for l in out))
        self.assertIn('member 0 flags 1 name ANN hp 17/20 ac -8 race 0 class 0 level 3/0/0 food 0', out)

    def test_no_game(self):
        self.assertEqual(views.views('eob1', 'm', 'intro', bytes(8), [('timerTicks', 4), ('introTimer', 4)]),
                         ['mark m program intro', 'nogame'])
        self.assertEqual(views.views('eob1', 'm', None, b'', None), ['mark m program -', 'nogame'])


if __name__ == '__main__':
    unittest.main()
