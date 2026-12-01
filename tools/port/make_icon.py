# SPDX-License-Identifier: GPL-3.0-or-later
"""The program's own icon (src/platform/host/res/eob.ico) from the owner's picture.

Usage: python tools/port/make_icon.py PNG          (needs Pillow, so without -I; not part of the build)

Reads a square PNG with transparency (the owner's artwork "Eye of the Beholder Trilogy Icon", 2026-12-01; until then
eob.ico was the three games' icons as one picture) and writes eob.ico with PNG images of 256, 128, 64, 48, 32, 24 and
16 pixels, each reduced from the picture itself. The file is committed; run this again only when the picture changes.
tools/port/build.py makes it the executable's own icon (resource 1) and the launcher's (the window, the About box, the
top bar); tools/port/package.py makes the Linux package's eob64.png and the macOS bundle's eob.icns from it."""
import io, os, sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.normpath(os.path.join(HERE, '..', '..', 'src', 'platform', 'host', 'res'))
SIZES = (256, 128, 64, 48, 32, 24, 16)


def ico(images):
    """an .ico file holding one PNG image a size"""
    head = (0).to_bytes(2, 'little') + (1).to_bytes(2, 'little') + len(images).to_bytes(2, 'little')
    entries, body, off = b'', b'', 6 + 16 * len(images)
    for side, png in images:
        b = side % 256
        entries += bytes([b, b, 0, 0]) + (1).to_bytes(2, 'little') + (32).to_bytes(2, 'little') + \
            len(png).to_bytes(4, 'little') + (off + len(body)).to_bytes(4, 'little')
        body += png
    return head + entries + body


def main(argv):
    if len(argv) != 1:
        print(__doc__)
        return 2
    src = Image.open(argv[0]).convert('RGBA')
    if src.width != src.height:
        raise SystemExit('make_icon: %s is %dx%d, not square' % (argv[0], src.width, src.height))
    images = []
    for side in SIZES:
        buf = io.BytesIO()
        src.resize((side, side), Image.LANCZOS).save(buf, format='PNG', optimize=True)
        images.append((side, buf.getvalue()))
    out = os.path.join(RES, 'eob.ico')
    with open(out, 'wb') as f:
        f.write(ico(images))
    print('wrote %s (%d bytes)' % (out, os.path.getsize(out)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
