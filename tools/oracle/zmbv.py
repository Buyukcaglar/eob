# SPDX-License-Identifier: GPL-3.0-or-later
"""Decoder for DOSBox(-X) AVI captures with the ZMBV codec.

Format (DOSBox src/libs/zmbv): one zlib stream per key frame interval. Frame byte 0 = flags (bit 0 key frame,
bit 1 palette delta). Key frame header: u8 major, u8 minor, u8 compression (0 raw, 1 zlib), u8 format
(4 = 8 bpp palettised, 5/6 = 15/16 bpp, 8 = 32 bpp), u8 block width, u8 block height; payload = [768-byte palette
for 8 bpp] + width*height pixels. Delta frame payload = [768-byte palette XOR if flag bit 1] + per block
(u8 dx<<1 | xor, u8 dy<<1), padded to 4 bytes, then the XOR data of every block that has the xor bit.

decode() yields one RGB24 image (bytes, width*height*3) per video frame; empty chunks (dropped frames) repeat the
previous image.
"""
import struct, zlib

BPP = {4: 1, 5: 2, 6: 2, 8: 4}


def avi_frames(path):
    """Raw '00dc' chunks of an AVI file, plus (width, height)."""
    with open(path, 'rb') as f:
        data = f.read()
    if data[:4] != b'RIFF' or data[8:12] != b'AVI ':
        raise ValueError('not an AVI file')
    width = height = None
    out = []

    def walk(pos, end):
        nonlocal width, height
        while pos + 8 <= end:
            cid, size = data[pos:pos + 4], struct.unpack_from('<I', data, pos + 4)[0]
            body = pos + 8
            if cid in (b'RIFF', b'LIST'):
                walk(body + 4, min(end, body + size))
            elif cid == b'strf' and width is None:
                width, height = struct.unpack_from('<ii', data, body + 4)
            elif cid[2:] == b'dc':
                out.append(data[body:body + size])
            pos = body + size + (size & 1)

    walk(12, len(data))
    return out, (width, abs(height))


def to_rgb(pix, fmt, pal):
    if fmt == 4:
        return b''.join(pal[3 * p:3 * p + 3] for p in pix)
    if fmt == 8:
        out = bytearray(len(pix) // 4 * 3)
        out[0::3] = pix[2::4]
        out[1::3] = pix[1::4]
        out[2::3] = pix[0::4]
        return bytes(out)
    out = bytearray()
    for i in range(0, len(pix), 2):
        v = pix[i] | pix[i + 1] << 8
        if fmt == 5:
            r, g, b = (v >> 10) & 31, (v >> 5) & 31, v & 31
            out += bytes((r << 3 | r >> 2, g << 3 | g >> 2, b << 3 | b >> 2))
        else:
            r, g, b = (v >> 11) & 31, (v >> 5) & 63, v & 31
            out += bytes((r << 3 | r >> 2, g << 2 | g >> 4, b << 3 | b >> 2))
    return bytes(out)


def decode(path):
    """Yields (rgb24 bytes, width, height)."""
    chunks, (w, h) = avi_frames(path)
    yield from decode_chunks(chunks, w, h)


def decode_chunks(chunks, w, h):
    """decode() on raw ZMBV frame chunks."""
    pix = pal = None
    z = None
    bw = bh = 0
    fmt = 4
    bpp = 1
    for c in chunks:
        if not c:
            if pix is not None:
                yield to_rgb(pix, fmt, pal), w, h
            continue
        flags = c[0]
        if flags & 1:
            _maj, _min, comp, fmt, bw, bh = c[1:7]
            if fmt not in BPP:
                raise ValueError('unsupported ZMBV format %d' % fmt)
            bpp = BPP[fmt]
            z = zlib.decompressobj() if comp == 1 else None
            payload = z.decompress(c[7:]) if z else c[7:]
            p = 0
            pal = bytearray(768)
            if fmt == 4:
                pal[:] = payload[:768]
                p = 768
            pix = bytearray(payload[p:p + w * h * bpp])
        else:
            payload = z.decompress(c[1:]) if z else c[1:]
            p = 0
            if flags & 2:
                for i in range(768):
                    pal[i] ^= payload[i]
                p = 768
            bx, by = (w + bw - 1) // bw, (h + bh - 1) // bh
            nblocks = bx * by
            vec = payload[p:p + 2 * nblocks]
            p += (2 * nblocks + 3) & ~3
            prev = bytes(pix)
            stride = w * bpp
            for b in range(nblocks):
                vx, vy = vec[2 * b], vec[2 * b + 1]
                dx = (vx >> 1) - 128 if vx & 0x80 else vx >> 1
                dy = (vy >> 1) - 128 if vy & 0x80 else vy >> 1
                x0, y0 = (b % bx) * bw, (b // bx) * bh
                cw, ch = min(bw, w - x0), min(bh, h - y0)
                if dx == 0 and dy == 0 and not vx & 1:
                    continue
                for yy in range(ch):
                    sy, sx = y0 + yy + dy, x0 + dx
                    dst = (y0 + yy) * stride + x0 * bpp
                    if 0 <= sy < h and 0 <= sx and sx + cw <= w:
                        row = prev[sy * stride + sx * bpp:sy * stride + (sx + cw) * bpp]
                    elif 0 <= sy < h:
                        # The codec's frame buffers have a zero border: only the part outside the image reads as 0.
                        lo, hi = max(sx, 0), min(sx + cw, w)
                        row = (bytes((lo - sx) * bpp) + prev[sy * stride + lo * bpp:sy * stride + hi * bpp]
                               + bytes((sx + cw - hi) * bpp)) if lo < hi else bytes(cw * bpp)
                    else:
                        row = bytes(cw * bpp)
                    if vx & 1:
                        x = payload[p:p + cw * bpp]
                        p += cw * bpp
                        row = (int.from_bytes(row, 'little') ^ int.from_bytes(x, 'little')).to_bytes(cw * bpp, 'little')
                    pix[dst:dst + cw * bpp] = row
        yield to_rgb(pix, fmt, pal), w, h
