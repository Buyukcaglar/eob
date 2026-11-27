/* SPDX-License-Identifier: GPL-3.0-or-later */
/* draw.h: the automap's drawing into an ARGB frame (draw.c, font.c) and its PNG writer, no window system needed. */
#ifndef AUTOMAP_DRAW_H
#define AUTOMAP_DRAW_H

#include <stdint.h>
#include "automap.h"

void dr_fill(AmFrame *f, int x, int y, int w, int h, uint32_t c);           /* clipped */
void dr_blend(AmFrame *f, int x, int y, int w, int h, uint32_t c, int alpha);  /* alpha 0-255 */
void dr_frame(AmFrame *f, int x, int y, int w, int h, int t, uint32_t c);   /* an outline t pixels thick */
void dr_line(AmFrame *f, int x0, int y0, int x1, int y1, uint32_t c);
void dr_triangle(AmFrame *f, int x0, int y0, int x1, int y1, int x2, int y2, uint32_t c);  /* filled */
void dr_disc(AmFrame *f, int cx, int cy, int r, uint32_t c);
int dr_text(AmFrame *f, int x, int y, int scale, uint32_t color, const char *s);   /* its width */
#define DR_TEXT_W(s, scale) ((int)(6 * (scale) * (int)strlen(s)))
int dr_write_png(const char *path, const uint32_t *px, int w, int h, int pitch);   /* 0 on success */

#endif
