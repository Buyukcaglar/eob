# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic geometry/discovery/pixel checks for the cutaway, with no game data or SDL."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'tools' / 'port'))
import native  # noqa: E402

HARNESS = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "oblique.h"

struct AmMaterials { int mode; };
static struct AmMaterials m;
static uint32_t wallpx[8] = {0xFFCC4422u,0xFFCC4422u,0,0,0xFFCC4422u,0xFFCC4422u,0,0};
static uint32_t floorpx[10] = {0xFF111111u,0xFF222222u,0xFF333333u,0xFFFF00FFu,0xFFFF00FFu,
                              0xFF444444u,0xFF555555u,0xFF666666u,0xFFFF00FFu,0xFFFF00FFu};
static const AmTexture wt = {wallpx,4,2,4}, ft = {floorpx,3,2,5};
const AmTexture *am_materials_wall(const AmMaterials *a,const AmLevel *l,int raw)
{ (void)l; (void)raw; return a && a->mode == 1 ? &wt : NULL; }
const AmTexture *am_materials_floor(const AmMaterials *a) { return a && a->mode == 2 ? &ft : NULL; }
int am_materials_forest(const AmMaterials *a) { return a && a->mode == 1; }
uint32_t am_materials_cap(const AmMaterials *a) { (void)a; return 0xFF777777u; }

#define W 256
#define H 256
#define P (W+3)
#define BG 0xFF010203u
#define GUARD 0xAB345678u
static AmLevel lv;
static uint8_t seen[1024], floors[1024];
static uint32_t pixels[P*H+2], saved[P*H+2];
static AmFrame frame = {pixels+1,W,H,P};
static AmOblique pr;
static int at(int x,int y) { return y*32+x; }

static void clear(void)
{
    int x,y;
    for(x=0;x<P*H+2;x++)pixels[x]=GUARD;
    for(y=0;y<H;y++)for(x=0;x<W;x++)frame.px[y*P+x]=BG;
}
static void init(int rotation)
{
    int i,d; double x,y;
    memset(&lv,0,sizeof lv); memset(seen,0,sizeof seen); memset(floors,0,sizeof floors);
    for(i=0;i<1024;i++)for(d=0;d<4;d++){lv.c[i].face[d]=AM_F_WALL;lv.c[i].wall[d]=1;}
    pr.ox=pr.oy=0;pr.s=48;pr.rotation=rotation;
    am_oblique_project(&pr,10.5,10.5,0,&x,&y);pr.ox=128-x;pr.oy=128-y;
    clear();
}
static void add_floor(int x,int y)
{ int i=at(x,y);lv.c[i].kind=AM_FLOOR;memset(lv.c[i].face,0,4);seen[i]=63;floors[i]=1; }
static int hit(double x,double y,double z,const AmMaterials *a,int contrast,int *face)
{
    double sx,sy;am_oblique_project(&pr,x,y,z,&sx,&sy);
    return am_oblique_pick(&pr,&lv,seen,floors,a,contrast,(int)floor(sx),(int)floor(sy),face);
}
static uint32_t pixel(double x,double y,double z)
{
    double sx,sy;am_oblique_project(&pr,x,y,z,&sx,&sy);
    return frame.px[(int)floor(sy)*P+(int)floor(sx)];
}
static void guards(void)
{
    int x,y;assert(pixels[0]==GUARD&&pixels[P*H+1]==GUARD);
    for(y=0;y<H;y++)for(x=W;x<P;x++)assert(frame.px[y*P+x]==GUARD);
}
static void projection(void)
{
    int r,i;double sx,sy,x,y,mnx,mny,mxx,mxy;
    for(r=0;r<4;r++){
        init(r);
        for(i=0;i<31;i++){
            double a=i+.25,b=31-i+.75;
            am_oblique_project(&pr,a,b,0,&sx,&sy);am_oblique_unproject(&pr,sx,sy,&x,&y);
            assert(fabs(x-a)<1e-10&&fabs(y-b)<1e-10);
        }
        am_oblique_bounds(&pr,&mnx,&mny,&mxx,&mxy);
        assert(mxx>mnx&&mxy>mny);
        add_floor(10,10);am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);
        assert(hit(10.5,10.5,0,NULL,0,NULL)==at(10,10));guards();
    }
    pr.ox=pr.oy=0;pr.s=1;pr.rotation=1;
    am_oblique_project(&pr,17,16,0,&sx,&sy);
    assert(fabs(sx-(16+.35*17))<1e-10&&fabs(sy-.72*17)<1e-10);
}
static void discovery(void)
{
    int f,r;
    for(r=0;r<4;r++){
        init(r);add_floor(10,10);seen[at(10,9)]=1|(2<<2);
        am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);
        assert(hit(10.5,10,.07,NULL,0,&f)==at(10,9)&&f==2);
        clear();seen[at(10,9)]=1;
        am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);memcpy(saved,pixels,sizeof pixels);
        lv.c[at(10,9)].face[2]=AM_F_NICHE;lv.c[at(10,9)].wall[2]=177;
        am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);
        assert(!memcmp(saved,pixels,sizeof pixels));
        /* A known face without an explored adjacent floor must emit nothing. */
        clear();seen[at(10,9)]=63;seen[at(10,10)]=0;
        am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);
        assert(pixel(10.5,10,.07)==BG);assert(hit(10.5,10,.07,NULL,0,NULL)==-1);guards();
    }
}
static void alpha_and_ownership(void)
{
    int f;
    init(0);add_floor(10,10);seen[at(10,9)]=1|(2<<2);m.mode=1;
    am_oblique_draw(&frame,&pr,&lv,seen,floors,&m,0);
    assert(hit(10.25,10,.3,&m,0,&f)==at(10,9)&&f==2);
    assert(hit(10.75,10,.3,&m,0,&f)==-1);assert(pixel(10.75,10,.3)==BG);
    clear();am_oblique_draw(&frame,&pr,&lv,seen,floors,&m,1);
    assert(hit(10.75,10,.3,&m,1,&f)==at(10,9)&&pixel(10.75,10,.3)!=BG);
    /* An EOB3 partition can be a wall face on an otherwise walkable floor cell. */
    init(0);add_floor(10,10);add_floor(10,9);lv.c[at(10,9)].face[2]=AM_F_WALL;
    am_oblique_draw(&frame,&pr,&lv,seen,floors,NULL,0);
    assert(hit(10.5,10,.05,NULL,0,&f)==at(10,9)&&f==2);guards();
}
static int mirror(int a,int n){int q=a%(2*n);return q<n?q:2*n-1-q;}
static void sampling_and_clipping(void)
{
    int r,x,y,n=0;
    m.mode=2;
    for(r=0;r<4;r++){
        init(r);add_floor(10,10);add_floor(11,10);
        am_oblique_draw(&frame,&pr,&lv,seen,floors,&m,0);
        for(y=0;y<H;y++)for(x=0;x<W;x++){
            double wx,wy;uint32_t got=frame.px[y*P+x];
            am_oblique_unproject(&pr,x+.5,y+.5,&wx,&wy);
            if(wx>=10&&wx<12&&wy>=10&&wy<11){
                assert(got==floorpx[mirror((int)floor(wy*64),2)*5+mirror((int)floor(wx*64),3)]);n++;
            }else assert(got==BG);
        }
        guards();
        pr.ox-=130;pr.oy-=130;clear();am_oblique_draw(&frame,&pr,&lv,seen,floors,&m,0);guards();
    }
    assert(n>1000);
}
static void walkable_cores_stay_clear(void)
{
    int r,mode,x,y,n=0;
    for(r=0;r<4;r++)for(mode=0;mode<4;mode++){
        const AmMaterials *material=mode==1||mode==2?&m:NULL;
        int contrast=mode==3;
        init(r);m.mode=mode;
        for(y=8;y<=12;y++)for(x=8;x<=12;x++)if((x+y)%3) add_floor(x,y);
        add_floor(10,10);add_floor(11,10);
        lv.c[at(10,10)].face[1]=AM_F_WALL; /* EOB3 partition inside a floor-owned cell. */
        memset(seen,33,sizeof seen); /* Same ground, with all boundary faces unknown. */
        am_oblique_draw(&frame,&pr,&lv,seen,floors,material,contrast);
        memcpy(saved,pixels,sizeof pixels);
        clear();memset(seen,63,sizeof seen);
        am_oblique_draw(&frame,&pr,&lv,seen,floors,material,contrast);
        for(y=0;y<H;y++)for(x=0;x<W;x++){
            double wx,wy,fx,fy;int cell;
            am_oblique_unproject(&pr,x+.5,y+.5,&wx,&wy);
            if(wx<0||wy<0||wx>=32||wy>=32)continue;
            cell=(int)floor(wy)*32+(int)floor(wx);fx=wx-floor(wx);fy=wy-floor(wy);
            if(floors[cell]&&fx>=.20&&fx<=.80&&fy>=.20&&fy<=.80){
                assert(frame.px[y*P+x]==saved[1+y*P+x]);n++;
            }
        }
        guards();
    }
    assert(n>10000);
}
static void contact_edges_own_visible_pixels(void)
{
    int r,x,y,n=0,face;
    for(r=0;r<4;r++){
        init(r);add_floor(10,10);seen[at(10,9)]=1|(2<<2);m.mode=1;
        am_oblique_draw(&frame,&pr,&lv,seen,floors,&m,0);
        memcpy(saved,pixels,sizeof pixels);
        clear();
        am_oblique_draw_ground(&frame,&pr,&lv,seen,floors,&m,0);
        am_oblique_draw_walls(&frame,&pr,&lv,seen,floors,&m,0);
        assert(!memcmp(saved,pixels,sizeof pixels));
        for(y=0;y<H;y++)for(x=0;x<W;x++)if(frame.px[y*P+x]==0xFF2C2C2Cu){
            assert(am_oblique_pick(&pr,&lv,seen,floors,&m,0,x,y,&face)==at(10,9)&&face==2);n++;
        }
        guards();
    }
    assert(n>20); /* Including the transparent half of the forest wall's source image. */
}
int main(int argc,char **argv)
{
    assert(argc==2);
    switch(atoi(argv[1])){case 1:projection();break;case 2:discovery();break;
    case 3:alpha_and_ownership();break;case 4:sampling_and_clipping();break;
    case 5:walkable_cores_stay_clear();break;case 6:contact_edges_own_visible_pixels();break;default:return 2;}
    puts("PASS");return 0;
}
'''


class Oblique(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='eob-oblique-')
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        source = directory / 'check.c'
        source.write_text(HARNESS, encoding='utf-8')
        cls.exe = directory / ('check' + native.EXE)
        warnings = native.compile_exe([str(source), str(ROOT / 'src/automap/oblique.c')], str(cls.exe),
                                     ['-I' + str(ROOT / 'src/automap'), '-Wall', '-Wextra'])
        if warnings:
            raise AssertionError(warnings)

    def check(self, case):
        result = subprocess.run([str(self.exe), str(case)], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'PASS')

    def test_projection_and_rotation(self):
        self.check(1)

    def test_discovery_does_not_reveal_unknown_topology(self):
        self.check(2)

    def test_transparency_picking_and_floor_owned_wall(self):
        self.check(3)

    def test_continuous_world_sampling_pitch_and_clipping(self):
        self.check(4)

    def test_walkable_cores_remain_unobscured_in_all_rotations(self):
        self.check(5)

    def test_ground_contact_ownership_and_split_render_pass_parity(self):
        self.check(6)


if __name__ == '__main__':
    unittest.main()
