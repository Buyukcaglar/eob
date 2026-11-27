# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit tests for the oracle's helper modules that need no game files: replay parsing and the ZMBV decoder."""
import os, struct, sys, unittest, zlib

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'oracle')]
import replay as rp  # noqa: E402
import zmbv  # noqa: E402


class ReplayTest(unittest.TestCase):
    def test_press_extended_key(self):
        self.assertEqual(list(rp._expand(10, 'press', ['E0', '50', '20'], 1)),
                         [(10, 'key', ('down', [0xE0, 0x50])), (30, 'key', ('up', [0xE0, 0x50]))])

    def test_press_default_hold(self):
        self.assertEqual(list(rp._expand(10, 'press', ['enter'], 1)),
                         [(10, 'key', ('down', [0x1C])), (10 + rp.PRESS_HOLD, 'key', ('up', [0x1C]))])

    def test_click(self):
        ev = list(rp._expand(100, 'click', ['30', '40'], 1))
        self.assertEqual([e[0] for e in ev], [100, 100 + rp.CLICK_GAP, 100 + 2 * rp.CLICK_GAP])
        self.assertEqual([e[2][2] for e in ev], [0, 1, 0])

    HEAD = 'EOBREPLAY 1\ngame eob2-1.1-gog-en\n%s\nend @5\n'

    def test_seed_hex_and_by_hash(self):
        r = rp.parse(self.HEAD % ('seed EOSPREFS.DAT 030001000100\nseed levels.tmp sha1=' + 'AB' * 20))
        self.assertEqual(r.seed, [('EOSPREFS.DAT', bytes.fromhex('030001000100'))])
        self.assertEqual(r.seed_ref, [('LEVELS.TMP', 'ab' * 20)])

    def test_seed_patch(self):
        r = rp.parse(self.HEAD % ('seed SAVEGAME/LVL14_01.BIN sha1=%s patch=1A:0100,2b:FF' % ('ab' * 20)))
        self.assertEqual(r.seed_ref, [('SAVEGAME\\LVL14_01.BIN', 'ab' * 20)])
        self.assertEqual(r.seed_patch, {'SAVEGAME\\LVL14_01.BIN': [(0x1A, b'\x01\x00'), (0x2B, b'\xff')]})
        with self.assertRaises(rp.ReplayError):
            rp.parse(self.HEAD % ('seed X.BIN sha1=%s patch=1A' % ('ab' * 20)))

    def test_seed_bad_hash(self):
        with self.assertRaises(rp.ReplayError):
            rp.parse(self.HEAD % 'seed LEVELS.TMP sha1=1234')

    def test_hashes_round_trip(self):
        recs = [(0, 'frame', 'ab' * 20), (5, 'mark', 'menu ' + 'cd' * 20)]
        text = rp.hashes_text('ef' * 20, recs, 9, 1234)
        self.assertEqual(rp.parse_hashes(text), recs)


class ZmbvTest(unittest.TestCase):
    W, H = 32, 16

    def frames(self, vec_dx):
        """Key frame with pixel value = x + 1 (32 bpp), then a delta frame moving block 0 by vec_dx."""
        z = zlib.compressobj()
        pix = b''.join(struct.pack('<I', (x + 1) * 0x010101) for _y in range(self.H) for x in range(self.W))
        key = bytes((1, 0, 1, 1, 8, 16, 16)) + z.compress(pix) + z.flush(zlib.Z_SYNC_FLUSH)
        vx = ((vec_dx & 0x7F) << 1) & 0xFF                 # signed 7-bit dx in bits 7..1, no XOR data
        delta = bytes((0,)) + z.compress(bytes((vx, 0, 0, 0))) + z.flush(zlib.Z_SYNC_FLUSH)
        return [key, delta]

    def test_key_frame(self):
        rgb, w, h = next(zmbv.decode_chunks(self.frames(0), self.W, self.H))
        self.assertEqual((w, h), (self.W, self.H))
        self.assertEqual(rgb[:6], bytes((1, 1, 1, 2, 2, 2)))

    def test_vector_past_the_left_edge(self):
        out = list(zmbv.decode_chunks(self.frames(-4), self.W, self.H))
        row = out[1][0][:16 * 3]
        # The codec's border is zero: 4 black pixels, then the first 12 pixels of the previous frame.
        self.assertEqual(row[:12], bytes(12))
        self.assertEqual([row[3 * i] for i in range(4, 16)], list(range(1, 13)))


if __name__ == '__main__':
    unittest.main()
