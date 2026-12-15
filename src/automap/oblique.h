/* SPDX-License-Identifier: GPL-3.0-or-later */
#ifndef AUTOMAP_OBLIQUE_H
#define AUTOMAP_OBLIQUE_H

#include "automap.h"
#include "model.h"
#include "materials.h"

typedef struct AmOblique {
    double ox, oy, s;
    /* Clockwise quarter turns around (16,16), before projection:
       0: x,y; 1: 32-y,x; 2: 32-x,32-y; 3: y,32-x.
       Screen position is origin + s * (rotated_x + .35*rotated_y, .72*rotated_y-z). */
    int rotation;
} AmOblique;

void am_oblique_project(const AmOblique *p, double x, double y, double z, double *sx, double *sy);
void am_oblique_unproject(const AmOblique *p, double sx, double sy, double *x, double *y);
/* Screen-space bounds of the complete 32x32 level, with conservative .8-cell vertical padding. */
void am_oblique_bounds(const AmOblique *p, double *minx, double *miny, double *maxx, double *maxy);

/* seen is the effective discovery record: bit 0 seen, bits 1..4 known N/E/S/W faces, bit 5 visited.
   floor_mask is supplied by the caller after applying illusion/layer rules; discovery is still checked here.
   Restrained walls keep the central .20..80 of known floor cells unobscured by terrain in every rotation.
   Semantic icons are drawn by the caller after terrain. NULL materials uses plain coloured cutaway planes. */
void am_oblique_draw(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                     const uint8_t seen[AM_W * AM_H], const uint8_t floor_mask[AM_W * AM_H],
                     const AmMaterials *materials, int high_contrast);
/* Split passes let ground cues stay beneath walls. draw is exactly ground followed by walls. */
void am_oblique_draw_ground(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                            const uint8_t seen[AM_W * AM_H], const uint8_t floor_mask[AM_W * AM_H],
                            const AmMaterials *materials, int high_contrast);
void am_oblique_draw_walls(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                           const uint8_t seen[AM_W * AM_H], const uint8_t floor_mask[AM_W * AM_H],
                           const AmMaterials *materials, int high_contrast);
/* Same surface order, texel coordinates and transparency as draw. Returns owning cell, or -1.
   face receives 0..3 for a wall/cap, -1 for a floor. Pixel coordinates address pixel centres, as draw does. */
int am_oblique_pick(const AmOblique *p, const AmLevel *lv,
                    const uint8_t seen[AM_W * AM_H], const uint8_t floor_mask[AM_W * AM_H],
                    const AmMaterials *materials, int high_contrast, int px, int py, int *face);

#endif
