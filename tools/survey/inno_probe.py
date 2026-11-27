# SPDX-License-Identifier: GPL-3.0-or-later
"""Probe an Inno Setup 5.6.x (unicode) installer: locate setup-0, decompress its two header blocks."""
import sys, struct, zlib, lzma

def read_block(buf, pos):
    crc, stored, comp = struct.unpack_from('<IIB', buf, pos)
    assert zlib.crc32(buf[pos+4:pos+9]) & 0xffffffff == crc, 'block header crc'
    pos += 9
    end = pos + stored
    data = bytearray()
    while pos < end:
        ccrc = struct.unpack_from('<I', buf, pos)[0]; pos += 4
        n = min(4096, end - pos)
        chunk = buf[pos:pos+n]
        assert zlib.crc32(chunk) & 0xffffffff == ccrc, 'chunk crc'
        data += chunk; pos += n
    if comp:
        props = data[0]; dsz = struct.unpack_from('<I', data, 1)[0]
        lc = props % 9; props //= 9; lp = props % 5; pb = props // 5
        d = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA1, 'dict_size': dsz, 'lc': lc, 'lp': lp, 'pb': pb}])
        data = d.decompress(bytes(data[5:]))
    return bytes(data), end

if __name__ == '__main__':
    buf = open(sys.argv[1], 'rb').read()
    sig = b'Inno Setup Setup Data (5.6.2) (u)'
    pos = buf.rfind(sig)
    print('setup-0 at', pos)
    b1, p = read_block(buf, pos + 64)
    b2, p2 = read_block(buf, p)
    print('block1', len(b1), 'block2', len(b2), 'end', p2, 'filesize', len(buf))
    open(sys.argv[2] + '.b1', 'wb').write(b1)
    open(sys.argv[2] + '.b2', 'wb').write(b2)
    z = [i for i in range(len(buf)) if buf.startswith(b'zlb\x1a', i)] if False else None
    i = buf.find(b'zlb\x1a'); print('first zlb chunk at', i, buf[i:i+16].hex())
