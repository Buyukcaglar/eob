/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ui.h: the launcher's drawing (ui.c) and the games' title pictures (covers.c).

   ui.c draws into an ARGB frame of any size, with no window system: rounded shapes with smooth edges, soft shadows,
   pictures scaled by area, and text set in the two faces compiled into the executable (Source Sans 3, SIL Open Font
   License 1.1, rasterised by stb_truetype; tools/port/build.py writes them and the games' icons into the assets
   file). Every result depends on the frame's pixels and the arguments only, so the scripted screens can be hashed
   (tools/frontend/launcher_ui.py). */
#ifndef EOB_UI_H
#define EOB_UI_H

#include <stdint.h>
#include "../automap/automap.h"         /* AmFrame */

/* the assets file (build/port/host/eob/fe_assets.c, generated): the fonts' files and, as PNGs, each game's icon
   (0-2) and the launcher's, the three as one picture (3) */
extern const unsigned char asset_font_regular[], asset_font_semibold[];
extern const unsigned int asset_font_regular_size, asset_font_semibold_size;
#define ASSET_ICONS 4
#define ASSET_ICON_LAUNCHER 3
extern const unsigned char *const asset_icon[ASSET_ICONS];
extern const unsigned int asset_icon_size[ASSET_ICONS];

enum { UI_REGULAR, UI_SEMIBOLD, UI_FONTS };

typedef struct UiImage {
    uint32_t *px;                       /* 0xAARRGGBB, not premultiplied */
    int w, h;
} UiImage;

/* colours are 0xAARRGGBB; every shape is blended by its alpha */
void ui_fill(AmFrame *f, int x, int y, int w, int h, uint32_t c);
void ui_gradient(AmFrame *f, int x, int y, int w, int h, uint32_t top, uint32_t bottom);    /* vertical */
void ui_round(AmFrame *f, int x, int y, int w, int h, float r, uint32_t c);                 /* a filled round box */
void ui_ring(AmFrame *f, int x, int y, int w, int h, float r, float t, uint32_t c);         /* its outline, t thick */
void ui_shadow(AmFrame *f, int x, int y, int w, int h, float r, float spread, uint32_t c);  /* a glow around it */

/* text: px is the face's em in pixels, y the top of the capital letters; UTF-8 */
int ui_text(AmFrame *f, int font, int px, int x, int y, uint32_t c, const char *s);         /* its width */
int ui_text_w(int font, int px, const char *s);
int ui_cap(int px);                                 /* the capital letters' height */
/* s cut to max_w pixels with "..." at its end (middle 0) or in its middle (1: paths); a static buffer */
const char *ui_fit(int font, int px, const char *s, int max_w, int middle);

/* pictures */
int ui_image_png(UiImage *im, const unsigned char *png, unsigned int size);     /* 1: decoded */
void ui_image_free(UiImage *im);
/* src scaled to w x h by area (smooth when smaller, whole pixels with smooth seams when larger) */
void ui_image_scale(const UiImage *src, UiImage *dst, int w, int h);
/* im at x, y in its own size, through a round box of radius r (round_bottom 0: only the upper corners), darkened by
   dim (0-255) */
void ui_image_draw(AmFrame *f, const UiImage *im, int x, int y, float r, int round_bottom, int dim);

/* ---- covers.c: a game's title picture from the player's own files ------------------------------------------- */
#define COVER_W 320
#define COVER_H 200
/* game 0-2 (EOB1's TITLE-V.CMP, EOB2's MENU.CPS, EOB3's menu from EYE.RES) of the game's folder into 320x200 opaque
   pixels; 0 when the files are not there or not as expected */
int cover_load(int game, const char *dir, uint32_t out[COVER_W * COVER_H]);

#endif
