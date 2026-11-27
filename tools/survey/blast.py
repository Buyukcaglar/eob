# SPDX-License-Identifier: GPL-3.0-or-later
# The decompressor is a port of zlib contrib/blast.c, Copyright (C) 2003-2013 Mark Adler (zlib licence).
"""PKWARE DCL 'implode' decompressor (Python port of zlib contrib/blast.c by Mark Adler)
plus an extractor for the EOB1 CD installer archive EYE.PAK.

Usage: python -I blast.py eyepak <EYE.PAK> <outdir>

EYE.PAK layout (reverse engineered): 9 unknown header bytes, then per member:
  0x0A, u8 namelen, name, u32 size, u16 dos_date, u16 dos_time, u32 crc32,
  u8 method (0=stored, 1=DCL implode), u8 0x14, u32 stored_size, data, 1 separator byte (0x1E)
"""
import sys, os, struct, zlib

MAXBITS = 13


class Huffman:
    def __init__(self, rep):
        length = []
        for b in rep:
            length += [b & 15] * ((b >> 4) + 1)
        self.count = [0] * (MAXBITS + 1)
        for ln in length:
            self.count[ln] += 1
        offs = [0] * (MAXBITS + 2)
        for ln in range(1, MAXBITS):
            offs[ln + 1] = offs[ln] + self.count[ln]
        self.symbol = [0] * len(length)
        for sym, ln in enumerate(length):
            if ln:
                self.symbol[offs[ln]] = sym
                offs[ln] += 1


LITLEN = bytes([11, 124, 8, 7, 28, 7, 188, 13, 76, 4, 10, 8, 12, 10, 12, 10, 8, 23, 8,
                9, 7, 6, 7, 8, 7, 6, 55, 8, 23, 24, 12, 11, 7, 9, 11, 12, 6, 7, 22, 5,
                7, 24, 6, 11, 9, 6, 7, 22, 7, 11, 38, 7, 9, 8, 25, 11, 8, 11, 9, 12,
                8, 12, 5, 38, 5, 38, 5, 11, 7, 5, 6, 21, 6, 10, 53, 8, 7, 24, 10, 27,
                44, 253, 253, 253, 252, 252, 252, 13, 12, 45, 12, 45, 12, 61, 12, 45,
                44, 173])
LENLEN = bytes([2, 35, 36, 53, 38, 23])
DISTLEN = bytes([2, 20, 53, 230, 247, 151, 248])
BASE = [3, 2, 4, 5, 6, 7, 8, 9, 10, 12, 16, 24, 40, 72, 136, 264]
EXTRA = [0, 0, 0, 0, 0, 0, 0, 0, 1, 2, 3, 4, 5, 6, 7, 8]
LITCODE, LENCODE, DISTCODE = Huffman(LITLEN), Huffman(LENLEN), Huffman(DISTLEN)


def explode(data):
    pos = 0
    bitbuf = 0
    bitcnt = 0

    def bits(n):
        nonlocal pos, bitbuf, bitcnt
        while bitcnt < n:
            bitbuf |= data[pos] << bitcnt
            pos += 1
            bitcnt += 8
        v = bitbuf & ((1 << n) - 1)
        bitbuf >>= n
        bitcnt -= n
        return v

    def decode(h):
        code = first = index = 0
        for ln in range(1, MAXBITS + 1):
            code |= bits(1) ^ 1
            count = h.count[ln]
            if code < first + count:
                return h.symbol[index + code - first]
            index += count
            first = (first + count) << 1
            code <<= 1
        raise ValueError('bad code')

    lit = bits(8)
    dict_bits = bits(8)
    if lit > 1 or not 4 <= dict_bits <= 6:
        raise ValueError('bad DCL header')
    out = bytearray()
    while True:
        if bits(1):
            sym = decode(LENCODE)
            ln = BASE[sym] + bits(EXTRA[sym])
            if ln == 519:
                break
            sh = 2 if ln == 2 else dict_bits
            dist = (decode(DISTCODE) << sh) + bits(sh) + 1
            if dist > len(out):
                raise ValueError('distance too far back')
            for _ in range(ln):
                out.append(out[-dist])
        else:
            out.append(decode(LITCODE) if lit else bits(8))
    return bytes(out)


def eyepak(path, outdir):
    d = open(path, 'rb').read()
    os.makedirs(outdir, exist_ok=True)
    p = d.index(b'\x0a')
    while p < len(d) - 4 and d[p] == 0x0A:
        n = d[p + 1]
        name = d[p + 2:p + 2 + n].decode('latin1')
        q = p + 2 + n
        size, dt, tm, crc, meth, _x, csz = struct.unpack_from('<IHHIBBI', d, q)
        q += 18
        raw = d[q:q + csz]
        data = explode(raw) if meth == 1 else raw
        ok = len(data) == size and zlib.crc32(data) & 0xFFFFFFFF == crc
        print('%-13s %8d %04d-%02d-%02d %02d:%02d %s' % (name, size, 1980 + (dt >> 9), (dt >> 5) & 15, dt & 31,
                                                       tm >> 11, (tm >> 5) & 63, 'crc OK' if ok else 'CRC FAIL'))
        with open(os.path.join(outdir, name), 'wb') as f:
            f.write(data)
        p = q + csz
        if p < len(d) and d[p] != 0x0A:
            p += 1


if __name__ == '__main__':
    if sys.argv[1] == 'eyepak':
        eyepak(sys.argv[2], sys.argv[3])
