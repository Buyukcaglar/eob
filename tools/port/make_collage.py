# SPDX-License-Identifier: GPL-3.0-or-later
"""The launcher's icon: the three games' icons as one picture (src/platform/host/res/eob.ico).

Usage: python tools/port/make_collage.py          (needs Pillow, so without -I; not part of the build)

Reads the 256-pixel PNG of eob1.ico, eob2.ico and eob3.ico (the owner's artwork, src/platform/host/res/README.md)
and writes eob.ico with PNG images of 256, 128, 64, 48, 32, 24 and 16 pixels: EOB2's medallion at the lower left,
EOB3's at the lower right, EOB1's in front of them at the top. The file is committed; run this again only when one
of the three icons changes. tools/port/build.py makes it the executable's own icon (resource 1) and the launcher's
(the window, the About box, the top bar)."""
import io, os, sys

from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
RES = os.path.normpath(os.path.join(HERE, '..', '..', 'src', 'platform', 'host', 'res'))
SIZE = 1024                 # worked on large, then reduced
EACH = 620                  # a medallion's side on that canvas
PLACES = (('eob2', 0, SIZE - EACH), ('eob3', SIZE - EACH, SIZE - EACH), ('eob1', (SIZE - EACH) // 2, 0))


def main():
    from build import ico_png
    canvas = Image.new('RGBA', (SIZE, SIZE), (0, 0, 0, 0))
    for game, x, y in PLACES:
        im = Image.open(io.BytesIO(ico_png(os.path.join(RES, game + '.ico')))).convert('RGBA')
        im = im.resize((EACH, EACH), Image.LANCZOS)
        canvas.alpha_composite(im, (x, y))
    out = os.path.join(RES, 'eob.ico')
    canvas.resize((256, 256), Image.LANCZOS).save(
        out, format='ICO', sizes=[(s, s) for s in (256, 128, 64, 48, 32, 24, 16)])
    print('wrote %s' % out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
