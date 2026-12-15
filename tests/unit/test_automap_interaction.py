# SPDX-License-Identifier: GPL-3.0-or-later
"""Production map drawing/picking integration on synthetic cells, without a game or SDL."""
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
#include "automap.c"

int insp_refresh(void){return 0;}
const InspPos *insp_pos(void){static InspPos p;return &p;}
int insp_cell(int x,int y,InspCell *c){(void)x;(void)y;(void)c;return 0;}
int insp_monsters(InspMonster *a,int n){(void)a;(void)n;return 0;}
int insp_items(InspItem *a,int n){(void)a;(void)n;return 0;}
int insp_party(InspMember *a,int n){(void)a;(void)n;return 0;}
int insp_features(InspFeature *a,int n){(void)a;(void)n;return 0;}
int insp_visible(int *x,int *y,int n){(void)x;(void)y;(void)n;return 0;}
int insp_member_get(int s,int f,int *a,int *b){(void)s;(void)f;(void)a;(void)b;return -1000;}
int insp_member_set(int s,int f,int v){(void)s;(void)f;(void)v;return -1;}
int insp_identify(void){return -1;}
int insp_spells_restore(int s){(void)s;return -1;}
int insp_teleport(int x,int y){(void)x;(void)y;return -1;}

#define TW 256
#define TH 256
static uint32_t pixels[TW*TH];
static AmFrame frame={pixels,TW,TH,TW};
static AmLevel level;
static Layout lay;
static int cell_index(int x,int y){return y*32+x;}
static void setup(int rot,int size)
{
    int i,d;double sx,sy;
    memset(&level,0,sizeof level);memset(&lay,0,sizeof lay);memset(&now,0,sizeof now);
    memset(seen,0,sizeof seen);nnotes=nitems=nmons=0;game=1;now_key=1;
    am_set_contrast(0);
    layers=L_NOTES|L_ITEMS|L_MONSTERS|L_BUTTONS;reveal=peek=0;
    for(i=0;i<1024;i++)for(d=0;d<4;d++){level.c[i].face[d]=AM_F_WALL;level.c[i].wall[d]=1;}
    lay.key=1;lay.lv=&level;lay.projected=1;lay.s=size;lay.projection.s=size;lay.projection.rotation=rot;
    am_oblique_project(&lay.projection,10.5,10.5,0,&sx,&sy);
    lay.projection.ox=128-sx;lay.projection.oy=128-sy;last_w=TW;last_h=TH;
    dr_fill(&frame,0,0,TW,TH,C_BG);
}
static void known(int x,int y)
{int k=cell_index(x,y);seen[1][k]=lay.visibility[k]=63;}
static void floor_cell(int x,int y)
{int k=cell_index(x,y);known(x,y);level.c[k].kind=AM_FLOOR;memset(level.c[k].face,0,4);lay.floors[k]=1;}
static void note_on_wall(void)
{
    int rot;
    for(rot=0;rot<4;rot++){
        int px,py,radius;
        setup(rot,48);floor_cell(10,10);known(10,9);
        nnotes=1;notes[0].key=1;notes[0].cell=cell_index(10,9);strcpy(notes[0].text,"wall note");
        draw_level(&frame,&lay);map_point(&lay,10.5,9.5,.03,&px,&py);radius=lay.s/6;
        mouse_x=px+radius+1;mouse_y=py-radius*2+1;
        assert(pixels[mouse_y*TW+mouse_x]==C_NOTE);
        assert(hovered(&lay)==cell_index(10,9));
        assert(am_oblique_pick(&lay.projection,&level,lay.visibility,lay.floors,NULL,0,mouse_x,mouse_y,NULL)!=cell_index(10,9));
    }
}
static void party_over_wall(void)
{
    int x,y,found=0;
    setup(0,48);floor_cell(10,10);known(10,11);now.valid=1;now.x=now.y=10;now.dir=2;
    draw_level(&frame,&lay);
    for(y=14;y<TH-14;y++)for(x=0;x<TW;x++)
        if(pixels[y*TW+x]==C_PARTY && am_oblique_pick(&lay.projection,&level,lay.visibility,lay.floors,NULL,0,x,y,NULL)==cell_index(10,11)){
            mouse_x=x;mouse_y=y;assert(hovered(&lay)==cell_index(10,10));found++;
        }
    assert(found>0);
}
static void face_discovery_gate(void)
{
    int i,n=0,px,py;
    setup(0,48);known(10,9);level.c[cell_index(10,9)].face[2]=AM_F_BUTTON;
    draw_projected_marks(&frame,&lay);
    for(i=0;i<TW*TH;i++)assert(pixels[i]!=C_BUTTON);
    floor_cell(10,10);draw_projected_marks(&frame,&lay);
    for(i=0;i<TW*TH;i++)if(pixels[i]==C_BUTTON)n++;
    assert(n>0);map_point(&lay,10.5,9.98,.1,&px,&py);mouse_x=px;mouse_y=py;
    assert(projected_overlay_pick(&lay)==cell_index(10,9));
}
static void only_drawn_feature_pixels(void)
{
    int px,py,rad,rot,size,open,i,n=0;
    setup(0,48);floor_cell(10,10);level.c[cell_index(10,10)].feat=AM_PIT|AM_STAIRS;
    map_point(&lay,10.5,10.5,.03,&px,&py);rad=lay.s/6;
    mouse_x=px+rad+2;mouse_y=py-2;
    draw_projected_marks(&frame,&lay);
    assert(pixels[mouse_y*TW+mouse_x]!=C_PIT);
    assert(projected_overlay_pick(&lay)==-1); /* no invisible stair wings around a pit */
    for(rot=0;rot<4;rot++)for(size=2;size<=8;size+=2)for(open=0;open<2;open++){
        setup(rot,size);floor_cell(10,10);level.c[cell_index(10,10)].kind=AM_DOOR;
        level.c[cell_index(10,10)].face[0]=AM_F_DOOR;level.c[cell_index(10,10)].open=(uint8_t)open;
        draw_projected_marks(&frame,&lay);
        for(i=0;i<TW*TH;i++)if(pixels[i]==(open?C_DOOR_OP:C_DOOR)){
            mouse_x=i%TW;mouse_y=i/TW;
            assert(projected_overlay_pick(&lay)==cell_index(10,10));n++;
        }
    }
    assert(n>0);
}
static void decoration_is_art_not_an_invisible_marker(void)
{
    const int types[]={AM_F_DECOR,AM_F_BUTTON,AM_F_LEVER,AM_F_NICHE};
    int contrast,type,i,px,py,count;
    for(contrast=0;contrast<2;contrast++)for(type=0;type<4;type++){
        uint32_t color;
        setup(0,48);game=3;level.game=3;am_set_contrast(contrast);
        floor_cell(10,10);known(10,9);level.c[cell_index(10,9)].face[2]=(uint8_t)types[type];
        color=type==0?C_DECOR:type==1?C_BUTTON:type==2?C_LEVER:C_NICHE;
        draw_projected_marks(&frame,&lay);
        count=0;for(i=0;i<TW*TH;i++)if(pixels[i]==color)count++;
        map_point(&lay,10.5,9.98,.1,&px,&py);mouse_x=px;mouse_y=py;
        if(type==0&&!contrast){
            assert(!count);assert(projected_overlay_pick(&lay)==-1);
            /* Terrain retains ownership; no invisible decorative square overrides it. */
            assert(hovered(&lay)==am_oblique_pick(&lay.projection,&level,lay.visibility,lay.floors,NULL,0,px,py,NULL));
        }else{
            assert(count>0);assert(projected_overlay_pick(&lay)==cell_index(10,9));
        }
    }
    /* The existing plain map's decorative stripe is unchanged. */
    setup(0,48);floor_cell(10,10);known(10,9);level.c[cell_index(10,9)].face[2]=AM_F_DECOR;
    lay.projected=0;lay.ox=lay.oy=-400;draw_cell(&frame,&lay,10,9);
    count=0;for(i=0;i<TW*TH;i++)if(pixels[i]==C_DECOR)count++;
    assert(count>0);
}

/* Exercise input through the production full-view layout. The synthetic level is fully known,
   and the party is deliberately far from the fitted centre so a camera reset cannot pass. */
static void zoom_setup(int style,int rot,int width,int height)
{
    int i;
    setup(rot,16);memset(&live,0,sizeof live);
    for(i=0;i<AM_W*AM_H;i++){live.c[i].kind=AM_FLOOR;seen[1][i]=63;}
    live.game=1;live_ok=1;now.valid=1;now.level=1;now.x=6;now.y=22;now_key=1;
    browse=-1;oblique=style;rotation=rot;zoom=0;pan_x=now.x;pan_y=now.y;
    open_=1;help_open=editing=debug_open=0;last_w=width;last_h=height;
    gamedir[0]=savedir[0]=0;mouse_x=mouse_y=-1;
}
static Layout current_layout(void)
{
    Layout result;AmFrame f={NULL,last_w,last_h,last_w};
    memset(&result,0,sizeof result);result.lv=level_shown(&result.key);
    assert(result.lv);layout_full(&f,&result);return result;
}
static void world_at(const Layout *l,double px,double py,double *x,double *y)
{
    if(l->projected)am_oblique_unproject(&l->projection,px,py,x,y);
    else{*x=(px-l->ox)/l->s;*y=(py-l->oy)/l->s;}
}
static void screen_at(const Layout *l,double x,double y,double *px,double *py)
{
    if(l->projected)am_oblique_project(&l->projection,x,y,0,px,py);
    else{*px=l->ox+x*l->s;*py=l->oy+y*l->s;}
}
static void same_anchor(const Layout *before,const Layout *after,double px,double py)
{
    double x,y,ax,ay,dx,dy;
    world_at(before,px,py,&x,&y);screen_at(after,x,y,&ax,&ay);
    dx=ax-px;dy=ay-py;
    if(dx < -1.01 || dx > 1.01 || dy < -1.01 || dy > 1.01){
        fprintf(stderr,"anchor moved %.6f,%.6f pixels: style %d rotation %d, scale %d -> %d\n",
                dx,dy,oblique,rotation,before->s,after->s);
        assert(0);
    }
}
static void fitted_zoom_in_grows(void)
{
    const int sizes[][2]={{640,400},{1600,600},{2560,1440},{3840,2160}};
    int style,rot,i;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++)for(i=0;i<4;i++){
        Layout before,after;
        zoom_setup(style,rot,sizes[i][0],sizes[i][1]);before=current_layout();
        am_key(AMK_PGUP,0);after=current_layout();
        if(after.s<=before.s)fprintf(stderr,"PgUp shrank/stalled fitted scale %d -> %d at %dx%d style %d\n",
                                    before.s,after.s,last_w,last_h,style);
        assert(after.s>before.s);
    }
}
static void keyboard_zoom_keeps_viewport_centre(void)
{
    int style,rot,i;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        Layout before,after;
        zoom_setup(style,rot,1600,600);
        /* Cross the wide plain view's horizontal fit threshold in both directions. */
        for(i=0;i<20;i++){
            before=current_layout();am_key(AMK_PGUP,0);after=current_layout();
            same_anchor(&before,&after,last_w/2.0,last_h/2.0);
        }
        for(i=0;i<20;i++){
            before=current_layout();am_key(AMK_PGDN,0);after=current_layout();
            same_anchor(&before,&after,last_w/2.0,last_h/2.0);
        }
    }
}
static void wheel_zoom_keeps_pointer_world_point(void)
{
    int style,rot,i;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        int px=347,py=381;Layout before,after;
        zoom_setup(style,rot,1024,600);
        for(i=0;i<5;i++){
            before=current_layout();am_mouse(px,py,0,1);after=current_layout();
            same_anchor(&before,&after,px,py);
        }
        for(i=0;i<5;i++){
            before=current_layout();am_mouse(px,py,0,-1);after=current_layout();
            same_anchor(&before,&after,px,py);
        }
    }
}
static void zoom_out_to_fit_preserves_panned_view(void)
{
    int style,rot,i,fit;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        Layout panned,before,after;
        zoom_setup(style,rot,1024,600);fit=current_layout().s;
        for(i=0;i<3;i++)am_key(AMK_PGUP,0);
        for(i=0;i<5;i++)am_key(AMK_RIGHT,0);
        for(i=0;i<4;i++)am_key(AMK_DOWN,0);
        panned=current_layout();
        for(i=0;i<30;i++){
            before=current_layout();am_key(AMK_PGDN,0);after=current_layout();
            same_anchor(&before,&after,last_w/2.0,last_h/2.0);
            if(after.s==before.s)break;
        }
        assert(after.s==fit);same_anchor(&panned,&after,last_w/2.0,last_h/2.0);
    }
}
static void opposite_zoom_does_not_accumulate_drift(void)
{
    int style,rot,wheel,i;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++)for(wheel=0;wheel<2;wheel++){
        Layout original,after;double px=wheel?333:450.5,py=wheel?391:303.5;
        zoom_setup(style,rot,901,607);am_key(AMK_PGUP,0);am_key(AMK_PGUP,0);
        original=current_layout();
        for(i=0;i<100;i++){
            if(wheel){am_mouse((int)px,(int)py,0,1);am_mouse((int)px,(int)py,0,-1);}
            else{am_key(AMK_PGUP,0);am_key(AMK_PGDN,0);}
            after=current_layout();assert(after.s==original.s);same_anchor(&original,&after,px,py);
        }
    }
}
static void zoom_clamps_never_move_the_camera(void)
{
    int style,rot,i;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        Layout original,after,before;
        zoom_setup(style,rot,1024,600);original=current_layout();
        for(i=0;i<10;i++){
            am_mouse(347,381,0,-1);am_key(AMK_PGDN,0);after=current_layout();
            assert(after.s==original.s);same_anchor(&original,&after,347,381);
        }
        for(i=0;i<256;i++){
            before=current_layout();am_key(AMK_PGUP,0);after=current_layout();
            if(before.s==after.s)break;
        }
        assert(i<256);am_key(AMK_RIGHT,0);am_key(AMK_UP,0);original=current_layout();
        for(i=0;i<10;i++){
            am_mouse(347,381,0,1);am_key(AMK_PGUP,0);after=current_layout();
            assert(after.s==original.s);same_anchor(&original,&after,347,381);
        }
    }
}
static void below_new_fit_zoom_never_reverses_direction(void)
{
    int style,rot,x,y;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        Layout before,after;
        zoom_setup(style,rot,640,400);am_key(AMK_PGUP,0);
        /* Resizing makes the current explicit scale smaller than the newly fitted scale. */
        last_w=2560;last_h=1440;before=current_layout();
        am_key(AMK_PGDN,0);after=current_layout();assert(after.s==before.s);
        same_anchor(&before,&after,last_w/2.0,last_h/2.0);
        am_key(AMK_PGUP,0);after=current_layout();assert(after.s>before.s);
        same_anchor(&before,&after,last_w/2.0,last_h/2.0);
    }
    for(rot=0;rot<4;rot++){
        Layout before,after;
        zoom_setup(1,rot,1600,400);memset(seen,0,sizeof seen);
        /* A tall projected explored rectangle fits much larger after a quarter-turn. */
        for(y=0;y<32;y++)for(x=0;x<32;x++)
            if((rot&1)?(y>=8&&y<16):(x>=8&&x<16))seen[1][cell_index(x,y)]=63;
        am_key(AMK_PGUP,0);am_key('e',0);before=current_layout();
        am_key(AMK_PGDN,0);after=current_layout();assert(after.s==before.s);
        same_anchor(&before,&after,last_w/2.0,last_h/2.0);
        am_key(AMK_PGUP,0);after=current_layout();assert(after.s>before.s);
        same_anchor(&before,&after,last_w/2.0,last_h/2.0);
    }
}
static void first_pan_moves_from_fitted_centre(void)
{
    int style,rot;
    for(style=0;style<2;style++)for(rot=0;rot<(style?4:1);rot++){
        Layout before,after;double x,y,px,py,dx,dy;
        zoom_setup(style,rot,901,607);before=current_layout();
        world_at(&before,last_w/2.0,last_h/2.0,&x,&y);
        am_key(AMK_RIGHT,0);after=current_layout();assert(after.s==before.s);
        screen_at(&after,x,y,&px,&py);
        dx=px-(last_w/2.0-before.s);dy=py-last_h/2.0;
        assert(dx>=-1.01&&dx<=1.01&&dy>=-1.01&&dy<=1.01);
        am_key(AMK_LEFT,0);after=current_layout();
        same_anchor(&before,&after,last_w/2.0,last_h/2.0);
        /* Home is an explicit party-centre request even before the first zoom. */
        zoom_setup(style,rot,901,607);am_key(AMK_HOME,0);after=current_layout();
        screen_at(&after,now.x+.5,now.y+.5,&px,&py);
        dx=px-last_w/2.0;dy=py-last_h/2.0;
        assert(dx>=-1.01&&dx<=1.01&&dy>=-1.01&&dy<=1.01);
    }
}
static void navigation_setup_direction(int rot,int size,int direction)
{
    double px,py;
    setup(rot,size);floor_cell(12,4);floor_cell(12+DX[direction],4+DY[direction]);
    known(12+2*DX[direction],4+2*DY[direction]);
    now.valid=1;now.x=12;now.y=4;now.dir=direction;
    am_oblique_project(&lay.projection,12.5,4.5,0,&px,&py);
    lay.projection.ox+=128-px;lay.projection.oy+=128-py;
}
static void navigation_setup(int rot,int size)
{navigation_setup_direction(rot,size,2);}
static int cue_pixels_in_cell(int cell)
{
    int i,count=0;
    for(i=0;i<TW*TH;i++)if(pixels[i]!=C_BG){
        double x,y;am_oblique_unproject(&lay.projection,i%TW+.5,i/TW+.5,&x,&y);
        if(x>=0&&y>=0&&x<AM_W&&y<AM_H&&(int)y*AM_W+(int)x==cell)count++;
    }
    return count;
}
static void navigation_marks_only_party_and_immediate_open_cell(void)
{
    const int party=cell_index(12,4);
    int rot,direction,i,total;
    for(rot=0;rot<4;rot++)for(direction=0;direction<4;direction++){
        int ahead=cell_index(12+DX[direction],4+DY[direction]);
        navigation_setup_direction(rot,48,direction);
        assert(projected_ahead_cell(&lay)==ahead);draw_navigation_cues(&frame,&lay);
        assert(cue_pixels_in_cell(party)>0);assert(cue_pixels_in_cell(ahead)>0);
        total=0;for(i=0;i<TW*TH;i++)if(pixels[i]!=C_BG)total++;
        assert(total==cue_pixels_in_cell(party)+cue_pixels_in_cell(ahead));
        /* The real forest case is open for one step, then solid: no route is implied beyond it. */
        assert(!cue_pixels_in_cell(cell_index(12+2*DX[direction],4+2*DY[direction])));
        navigation_setup_direction(rot,8,direction);draw_navigation_cues(&frame,&lay);
        for(i=0;i<TW*TH;i++)assert(pixels[i]==C_BG);
    }
}
static void navigation_does_not_hint_through_unknown_or_blocked_cells(void)
{
    const int party=cell_index(12,4),ahead=cell_index(12,5);
    int rot,variant;
    for(rot=0;rot<4;rot++)for(variant=0;variant<15;variant++){
        navigation_setup(rot,48);
        switch(variant){
        case 0:seen[1][ahead]=lay.visibility[ahead]=0;lay.floors[ahead]=0;break;
        case 1:seen[1][party]=lay.visibility[party]&=~(FACE_N<<2);break;
        case 2:seen[1][ahead]=lay.visibility[ahead]&=~FACE_N;break;
        case 3:level.c[ahead].kind=AM_SOLID;lay.floors[ahead]=0;break;
        case 4:level.c[ahead].kind=AM_DOOR;level.c[ahead].face[0]=AM_F_DOOR;break;
        case 5:level.c[party].face[2]=AM_F_WALL;break;
        case 6:level.c[ahead].face[0]=AM_F_WALL;break;
        case 7:level.c[ahead].feat=AM_PIT;break;
        case 8:level.c[ahead].kind=AM_ILLUSION;level.c[ahead].face[0]=AM_F_ILLUSION;
               seen[1][ahead]=lay.visibility[ahead]&=~VISITED;lay.floors[ahead]=0;break;
        case 9:level.c[ahead].feat=AM_DAMAGE;break;
        case 10:level.c[ahead].kind=AM_DOOR;level.c[ahead].face[0]=AM_F_DOOR;
                seen[1][ahead]=lay.visibility[ahead]=0;lay.floors[ahead]=0;break;
        case 11:level.c[ahead].feat=AM_PIT;
                seen[1][ahead]=lay.visibility[ahead]=0;lay.floors[ahead]=0;break;
        case 12:level.c[ahead].kind=AM_ILLUSION;level.c[ahead].face[0]=AM_F_ILLUSION;
                seen[1][ahead]=lay.visibility[ahead]=0;lay.floors[ahead]=0;break;
        case 13:level.c[party].kind=AM_DOOR;level.c[party].face[2]=AM_F_DOOR;break;
        case 14:level.c[ahead].kind=AM_ILLUSION;level.c[ahead].face[0]=AM_F_ILLUSION;
                /* W can expose the floor without establishing a discovered traversable illusion. */
                seen[1][ahead]=lay.visibility[ahead]&=~VISITED;lay.floors[ahead]=1;break;
        }
        if(projected_ahead_cell(&lay)!=-1)fprintf(stderr,"unexpected ahead cue: rotation %d gate %d\n",rot,variant);
        assert(projected_ahead_cell(&lay)==-1);draw_navigation_cues(&frame,&lay);
        assert(!cue_pixels_in_cell(ahead));
    }
    for(rot=0;rot<4;rot++)for(variant=0;variant<4;variant++){
        navigation_setup(rot,48);
        if(variant==0){level.c[ahead].kind=AM_DOOR;level.c[ahead].face[0]=AM_F_DOOR;level.c[ahead].open=1;}
        if(variant==1){level.c[ahead].feat=AM_DAMAGE;seen[1][ahead]=lay.visibility[ahead]&=~VISITED;}
        if(variant==2){level.c[ahead].kind=AM_ILLUSION;level.c[ahead].face[0]=AM_F_ILLUSION;}
        if(variant==3){level.c[party].kind=AM_DOOR;level.c[party].face[2]=AM_F_DOOR;level.c[party].open=1;}
        /* An undiscovered hidden hazard must not be disclosed by changing an otherwise open cue. */
        assert(projected_ahead_cell(&lay)==ahead);draw_navigation_cues(&frame,&lay);
        assert(cue_pixels_in_cell(ahead)>0);
    }
}
static void visible_ahead_cue_pixels_pick_the_cued_cell(void)
{
    static uint32_t cue[TW*TH];
    int rot,direction,i,visible;
    for(rot=0;rot<4;rot++)for(direction=0;direction<4;direction++){
        int ahead=cell_index(12+DX[direction],4+DY[direction]);
        navigation_setup_direction(rot,48,direction);draw_navigation_cues(&frame,&lay);memcpy(cue,pixels,sizeof cue);
        dr_fill(&frame,0,0,TW,TH,C_BG);draw_level(&frame,&lay);
        visible=0;
        for(i=0;i<TW*TH;i++)if(cue[i]!=C_BG&&pixels[i]==cue[i]){
            double x,y;am_oblique_unproject(&lay.projection,i%TW+.5,i/TW+.5,&x,&y);
            if(x>=0&&y>=0&&x<AM_W&&y<AM_H&&(int)y*AM_W+(int)x==ahead){
                mouse_x=i%TW;mouse_y=i/TW;assert(hovered(&lay)==ahead);visible++;
            }
        }
        assert(visible>0);
    }
}
int main(int argc,char **argv)
{
    assert(argc==2);
    switch(atoi(argv[1])){case 1:note_on_wall();break;case 2:party_over_wall();break;
    case 3:face_discovery_gate();break;case 4:only_drawn_feature_pixels();break;
    case 5:decoration_is_art_not_an_invisible_marker();break;case 6:fitted_zoom_in_grows();break;
    case 7:keyboard_zoom_keeps_viewport_centre();break;case 8:wheel_zoom_keeps_pointer_world_point();break;
    case 9:zoom_out_to_fit_preserves_panned_view();break;case 10:opposite_zoom_does_not_accumulate_drift();break;
    case 11:zoom_clamps_never_move_the_camera();break;case 12:below_new_fit_zoom_never_reverses_direction();break;
    case 13:first_pan_moves_from_fitted_centre();break;
    case 14:navigation_marks_only_party_and_immediate_open_cell();break;
    case 15:navigation_does_not_hint_through_unknown_or_blocked_cells();break;
    case 16:visible_ahead_cue_pixels_pick_the_cued_cell();break;default:return 2;}
    puts("PASS");return 0;
}
'''


class Interaction(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix='eob-map-interaction-')
        cls.addClassCleanup(cls.temp.cleanup)
        directory = Path(cls.temp.name)
        source = directory / 'check.c'
        source.write_text(HARNESS, encoding='utf-8')
        cls.exe = directory / ('check' + native.EXE)
        src = ROOT / 'src/automap'
        sources = [str(source)] + [str(src / name) for name in
                                  ('oblique.c', 'materials.c', 'eob12.c', 'eob3.c', 'wwfile.c', 'draw.c', 'font.c')]
        warnings = native.compile_exe(sources, str(cls.exe), ['-I' + str(src), '-Wall', '-Wextra'])
        if warnings:
            raise AssertionError(warnings)

    def check(self, case):
        result = subprocess.run([str(self.exe), str(case)], text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout.strip(), 'PASS')

    def test_note_on_wall_selects_its_cell_in_every_rotation(self):
        self.check(1)

    def test_party_glyph_wins_over_foreground_wall(self):
        self.check(2)

    def test_face_marker_needs_an_explored_adjacent_floor(self):
        self.check(3)

    def test_pit_priority_and_small_door_pixel_ownership(self):
        self.check(4)

    def test_decor_art_and_high_contrast_marker_ownership(self):
        self.check(5)

    def test_fitted_zoom_in_grows_at_wide_and_high_resolutions(self):
        self.check(6)

    def test_keyboard_zoom_keeps_viewport_centre_across_fit_thresholds(self):
        self.check(7)

    def test_wheel_zoom_keeps_world_point_under_pointer_in_every_rotation(self):
        self.check(8)

    def test_zoom_out_to_fit_does_not_recentre_a_panned_view(self):
        self.check(9)

    def test_opposite_zoom_repeated_one_hundred_times_stays_within_one_pixel(self):
        self.check(10)

    def test_minimum_and_maximum_zoom_do_not_shift_camera(self):
        self.check(11)

    def test_resize_and_rotation_below_new_fit_keep_zoom_direction(self):
        self.check(12)

    def test_first_pan_uses_fitted_centre_and_home_centres_party(self):
        self.check(13)

    def test_navigation_marks_only_party_and_immediate_open_cell_in_all_rotations(self):
        self.check(14)

    def test_navigation_cue_requires_known_unblocked_shared_faces_and_cell(self):
        self.check(15)

    def test_visible_ahead_cue_pixels_pick_the_immediate_cued_cell(self):
        self.check(16)


if __name__ == '__main__':
    unittest.main()
