# SPDX-License-Identifier: GPL-3.0-or-later
"""Original-art material decoding on synthetic assets: no original game files are required.

Compiles a small C harness against the production loaders. Checks transparency/mirroring, source-floor pitch,
palette overrides, complete compressed streams, malformed resource fallback and level-local classification.
"""
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'port'))
import native


HARNESS = r'''
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "materials.h"
static int dump(const char *dir, const char *name, const AmTexture *t) {
    char path[1000]; FILE *f; int y;
    if (!t) return 0;
    snprintf(path,sizeof path,"%s/%s",dir,name);
    f=fopen(path,"wb"); if(!f)return 1;
    for(y=0;y<t->h;y++)if(fwrite(t->px+y*t->pitch,4,t->w,f)!=(size_t)t->w){fclose(f);return 1;}
    return fclose(f)!=0;
}
int main(int argc,char **argv) {
    AmLevel lv={0}; const AmMaterials *m; const AmTexture *w,*f; int i,raw;
    if(argc==2 && !strcmp(argv[1],"classify")) {
        AmLevel other={0}; uint8_t walls[AM_W*AM_H][4];
        memset(walls,1,sizeof walls);lv.wflags[1]=other.wflags[1]=1;lv.wvmp[1]=1;
        am_set_walls(&lv,(const uint8_t(*)[4])walls);
        am_set_walls(&other,(const uint8_t(*)[4])walls);
        am_set_walls(&lv,(const uint8_t(*)[4])walls);
        return lv.c[0].kind!=AM_ILLUSION || other.c[0].kind!=AM_FLOOR;
    }
    if(argc<8)return 3;
    lv.game=atoi(argv[2]);lv.level=1;
    snprintf(lv.wallset,sizeof lv.wallset,"%s",argv[3]);
    if(strcmp(argv[4],"-"))snprintf(lv.palette,sizeof lv.palette,"%s",argv[4]);
    for(i=0;i<256;i++)lv.wvmp[i]=(uint8_t)i;
    lv.wvmp[62]=1;raw=atoi(argv[6]);
    if(am_materials_floor(NULL)||am_materials_wall(NULL,&lv,1)||am_materials_forest(NULL)||
       !(am_materials_cap(NULL)>>24))return 4;
    m=am_materials_get(argv[1],&lv,atoi(argv[5]));
    if(!m){puts("{\"ok\":0}");am_materials_reset();am3_free();return 0;}
    w=am_materials_wall(m,&lv,raw);f=am_materials_floor(m);
    printf("{\"ok\":1,\"forest\":%d,\"cap\":%u,\"wall\":[%d,%d,%d],\"floor\":[%d,%d,%d],\"cached\":%d}\n",
        am_materials_forest(m),am_materials_cap(m),w?w->w:0,w?w->h:0,w?w->pitch:0,
        f?f->w:0,f?f->h:0,f?f->pitch:0,m==am_materials_get(argv[1],&lv,atoi(argv[5])));
    if(dump(argv[7],"wall.bin",w)||dump(argv[7],"floor.bin",f))return 5;
    am_materials_reset();am3_free();return 0;
}
'''


def palette():
    return bytes(c for i in range(256) for c in (i % 64, (i * 2) % 64, (i * 3) % 64))


def argb(index, override=False):
    values = (0, 0, 63) if override else (index % 64, (index * 2) % 64, (index * 3) % 64)
    r, g, b = (x * 255 // 63 for x in values)
    return 0xff000000 | r << 16 | g << 8 | b


def write_westwood(directory, compressed=False):
    raw = struct.pack('<H', 3) + bytes(range(16)) * 2 + bytes(32) + bytes([0x11]) * 32
    raw += bytes([0x01, 0x23, 0x45, 0x67]) * 8
    if compressed:
        payload = b''.join(bytes([0x80 + len(raw[i:i + 63])]) + raw[i:i + 63]
                           for i in range(0, len(raw), 63)) + b'\x80'
    else:
        payload = raw
    (directory / 'FOREST.VCN').write_bytes(struct.pack('<HHIH', len(payload) + 8, 4 if compressed else 0,
                                                     len(raw), 0) + payload)
    words = [1] * (330 + 431 * 2)
    words[13 * 22 + 2] = 2         # floor crop begins here; must retain pitch 176
    words[330 + 239] = 0           # absent wall tile stays transparent
    words[330 + 240] = 0xc002      # foreground clear-zero and horizontal mirror
    words[330 + 431 + 239] = 2
    (directory / 'FOREST.VMP').write_bytes(struct.pack('<H', len(words)) + struct.pack('<%dH' % len(words), *words))
    (directory / 'FOREST.PAL').write_bytes(palette())
    (directory / 'BLUE.PAL').write_bytes(bytes([0, 0, 63]) * 256)


def shape(width, height, colour):
    row = b''
    left = width
    while left:
        n = min(left, 127)
        row += bytes([n * 2, colour])
        left -= n
    return struct.pack('<6i', 0, 0, 0, 0, width - 1, height - 1) + (row + b'\0') * height


def write_resources(directory, truncate_shape=False, directory_cycle=False):
    dictionary = struct.pack('<HI', 1, 6)
    for name, ordinal in [('Fixed palette', 1), ('Test palette', 2), ('Test walls', 3)]:
        key, value = name.encode() + b'\0', str(ordinal).encode() + b'\0'
        dictionary += struct.pack('<H', len(key)) + key + struct.pack('<H', len(value)) + value
    dictionary += b'\0\0'
    shapes = bytearray(b'1.10' + struct.pack('<I', 19) + bytes(19 * 8))
    wall, floor = shape(128, 96, 1), shape(176, 120, 2)
    struct.pack_into('<I', shapes, 8 + 8 * 8, len(shapes))
    shapes += wall
    struct.pack_into('<I', shapes, 8 + 18 * 8, len(shapes))
    shapes += floor[:-1] if truncate_shape else floor
    data = bytearray(28 + 644)
    struct.pack_into('<I', data, 24, 28)
    if directory_cycle:
        struct.pack_into('<I', data, 28, 28)
    resources = [dictionary, struct.pack('<HH', 176, 4) + palette()[:176 * 3],
                 struct.pack('<HH', 16, 4) + palette()[:16 * 3], shapes]
    for i, resource in enumerate(resources):
        struct.pack_into('<I', data, 28 + 132 + 4 * i, len(data))
        data += struct.pack('<III', 0, 0, len(resource)) + resource
    (directory / 'EYE.RES').write_bytes(data)


@unittest.skipUnless(shutil.which(native.cc()), 'native clang compiler unavailable')
class Materials(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = tempfile.TemporaryDirectory(prefix='eob-material-tests-')
        build = Path(cls.build.name)
        source = build / 'harness.c'
        source.write_text(HARNESS)
        cls.exe = build / ('materials-test' + native.EXE)
        srcs = [str(ROOT / 'src' / 'automap' / name) for name in
                ('materials.c', 'wwfile.c', 'eob12.c', 'eob3.c')]
        rc = native.compile_exe(srcs + [str(source)], str(cls.exe),
                                ['-I', str(ROOT / 'src' / 'automap'), '-Wall', '-Wextra', '-Werror'])
        if rc:
            raise RuntimeError('material test harness failed to compile')

    @classmethod
    def tearDownClass(cls):
        cls.build.cleanup()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='eob-material-fixtures-')
        self.directory = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def probe(self, game=2, pal='-', resource=0, raw=1):
        result = subprocess.run([str(self.exe), str(self.directory), str(game), 'FOREST', pal,
                                 str(resource), str(raw), str(self.directory)],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def pixels(self, name):
        data = (self.directory / (name + '.bin')).read_bytes()
        return struct.unpack('<%dI' % (len(data) // 4), data)

    def test_wall_transparency_mirroring_and_floor_source_pitch(self):
        write_westwood(self.directory)
        got = self.probe(raw=62)
        self.assertEqual(got['wall'], [128, 96, 128])
        self.assertEqual(got['floor'], [144, 16, 176])
        self.assertEqual((got['forest'], got['cached']), (1, 1))
        wall, floor = self.pixels('wall'), self.pixels('floor')
        self.assertEqual(wall[:8], (0,) * 8)
        self.assertEqual(wall[8:16], tuple(argb(i) for i in range(7, 0, -1)) + (0,))
        self.assertEqual(floor[:8], tuple(argb(i) for i in range(8)))
        self.assertEqual(floor[144:152], floor[:8])
        self.assertEqual(floor[8], argb(1))

    def test_explicit_palette_and_unmapped_wall(self):
        write_westwood(self.directory)
        self.assertEqual(self.probe(pal='BLUE')['ok'], 1)
        self.assertEqual(self.pixels('floor')[0], 0xff0000ff)
        self.assertEqual(self.probe(raw=0)['wall'], [0, 0, 0])
        self.assertEqual(self.probe(raw=255)['wall'], [0, 0, 0])

    def test_compressed_vcn_must_finish(self):
        write_westwood(self.directory, compressed=True)
        self.assertEqual(self.probe()['ok'], 1)
        path = self.directory / 'FOREST.VCN'
        path.write_bytes(path.read_bytes()[:-3])
        self.assertEqual(self.probe()['ok'], 0)

    def test_invalid_tile_falls_back(self):
        write_westwood(self.directory)
        path = self.directory / 'FOREST.VMP'
        data = bytearray(path.read_bytes())
        struct.pack_into('<H', data, 2, 0x3fff)
        path.write_bytes(data)
        self.assertEqual(self.probe()['ok'], 0)

    def test_archive_material_reads_and_bad_member_bounds(self):
        write_westwood(self.directory)
        names = ['FOREST.PAL', 'FOREST.VCN', 'FOREST.VMP']
        assets = [(name, (self.directory / name).read_bytes()) for name in names]
        first = sum(4 + len(name) + 1 for name in names) + 4
        offset, index, content = first, bytearray(), bytearray()
        for name, data in assets:
            index += struct.pack('<I', offset) + name.encode() + b'\0'
            content += data
            offset += len(data)
            (self.directory / name).unlink()
        index += struct.pack('<I', offset)
        path = self.directory / 'EOBDATA1.PAK'
        path.write_bytes(index + content)
        self.assertEqual(self.probe(game=1)['ok'], 1)
        self.assertEqual(self.pixels('floor')[:8], tuple(argb(i) for i in range(8)))
        struct.pack_into('<I', index, 4 + len(names[0]) + 1, first - 1)
        path.write_bytes(index + content)
        self.assertEqual(self.probe(game=1)['ok'], 0)

    def test_oversized_source_and_output_are_rejected(self):
        write_westwood(self.directory)
        with (self.directory / 'FOREST.VCN').open('wb') as out:
            out.seek(2 * 1024 * 1024)
            out.write(b'\0')
        self.assertEqual(self.probe()['ok'], 0)
        write_westwood(self.directory)
        path = self.directory / 'FOREST.VCN'
        data = bytearray(path.read_bytes())
        struct.pack_into('<I', data, 4, 0xffffffff)
        path.write_bytes(data)
        self.assertEqual(self.probe()['ok'], 0)

    def test_missing_assets_and_unknown_eob3_resource(self):
        self.assertEqual(self.probe()['ok'], 0)
        write_resources(self.directory)
        self.assertEqual(self.probe(game=3, resource=0)['ok'], 0)
        self.assertEqual(self.probe(game=3, resource=999)['ok'], 0)

    def test_eob3_shapes_and_source_floor(self):
        write_resources(self.directory)
        self.assertEqual(self.probe(game=3, resource=3)['ok'], 1)
        self.assertEqual(set(self.pixels('wall')), {argb(1)})
        self.assertEqual(set(self.pixels('floor')), {argb(2)})

    def test_eob3_truncated_shape_and_cyclic_directory(self):
        write_resources(self.directory, truncate_shape=True)
        self.assertEqual(self.probe(game=3, resource=3)['ok'], 0)
        write_resources(self.directory, directory_cycle=True)
        self.assertEqual(self.probe(game=3, resource=3)['ok'], 0)

    def test_classification_retains_each_levels_view_mapping(self):
        result = subprocess.run([str(self.exe), 'classify'], capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
