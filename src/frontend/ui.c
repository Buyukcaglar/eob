/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ui.c: the launcher's drawing into an ARGB frame (ui.h): round boxes with smooth edges, glows, pictures scaled by
   area, and text in the two faces of the assets file, rasterised by stb_truetype (Sean Barrett's, public domain or
   MIT; tools/external/stb-*, tools/toolchain.lock) and kept per face, size and character.

   The shapes' edges come from the distance to a round box, one value per pixel. Floating point is used for that
   and for the glyphs' outlines only, with contraction off, so that a screen has the same pixels wherever it is
   drawn. */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "ui.h"

#pragma STDC FP_CONTRACT OFF

#define STB_TRUETYPE_IMPLEMENTATION
#define STBTT_STATIC
#if defined(__clang__)
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-function"
#endif
#include "stb_truetype.h"
#if defined(__clang__)
#pragma clang diagnostic pop
#endif

/* ---- pixels ---------------------------------------------------------------------------------------------------- */
/* c over *d with the coverage a (0-255) times c's own alpha */
static void blend(uint32_t *d, uint32_t c, unsigned a)
{
    unsigned sa = (c >> 24) * a, na;
    uint32_t v = *d;
    if (!sa)
        return;
    sa = (sa + (sa >> 8) + 128) >> 8;   /* /255, rounded */
    if (sa >= 255) {
        *d = c | 0xFF000000u;
        return;
    }
    na = 255 - sa;
    *d = 0xFF000000u |
         ((((c >> 16 & 255) * sa + (v >> 16 & 255) * na + 127) / 255) << 16) |
         ((((c >> 8 & 255) * sa + (v >> 8 & 255) * na + 127) / 255) << 8) |
         (((c & 255) * sa + (v & 255) * na + 127) / 255);
}

static int clip(const AmFrame *f, int *x, int *y, int *w, int *h)
{
    if (*x < 0) { *w += *x; *x = 0; }
    if (*y < 0) { *h += *y; *y = 0; }
    if (*x + *w > f->w) *w = f->w - *x;
    if (*y + *h > f->h) *h = f->h - *y;
    return *w > 0 && *h > 0;
}

void ui_fill(AmFrame *f, int x, int y, int w, int h, uint32_t c)
{
    int i, j;
    if (!clip(f, &x, &y, &w, &h))
        return;
    for (j = y; j < y + h; j++) {
        uint32_t *row = f->px + (size_t)j * f->pitch + x;
        if (c >> 24 == 255)
            for (i = 0; i < w; i++)
                row[i] = c;
        else
            for (i = 0; i < w; i++)
                blend(row + i, c, 255);
    }
}

void ui_gradient(AmFrame *f, int x, int y, int w, int h, uint32_t top, uint32_t bottom)
{
    int j, i, y0 = y, h0 = h > 1 ? h - 1 : 1;
    if (!clip(f, &x, &y, &w, &h))
        return;
    for (j = y; j < y + h; j++) {
        unsigned t = (unsigned)((j - y0) * 255 / h0), n = 255 - t;
        uint32_t c = 0xFF000000u |
                     ((((top >> 16 & 255) * n + (bottom >> 16 & 255) * t + 127) / 255) << 16) |
                     ((((top >> 8 & 255) * n + (bottom >> 8 & 255) * t + 127) / 255) << 8) |
                     (((top & 255) * n + (bottom & 255) * t + 127) / 255);
        uint32_t *row = f->px + (size_t)j * f->pitch + x;
        for (i = 0; i < w; i++)
            row[i] = c;
    }
}

/* the distance from a pixel's centre to the round box x, y, w, h of radius r: negative inside */
static float box_distance(float px, float py, float x, float y, float w, float h, float r)
{
    float qx = fabsf(px - (x + w * 0.5f)) - (w * 0.5f - r), qy = fabsf(py - (y + h * 0.5f)) - (h * 0.5f - r);
    float ox = qx > 0 ? qx : 0, oy = qy > 0 ? qy : 0, in = qx > qy ? qx : qy;
    return sqrtf(ox * ox + oy * oy) + (in < 0 ? in : 0) - r;
}

static float radius_in(int w, int h, float r)
{
    float m = (float)(w < h ? w : h) * 0.5f;
    return r < 0 ? 0 : r > m ? m : r;
}

static unsigned coverage(float d)       /* 0-255 of a pixel whose centre is d outside the edge */
{
    float a = 0.5f - d;
    return a <= 0 ? 0 : a >= 1 ? 255 : (unsigned)(a * 255.0f + 0.5f);
}

void ui_round(AmFrame *f, int x, int y, int w, int h, float r, uint32_t c)
{
    int cx = x, cy = y, cw = w, ch = h, i, j, band;
    if (w <= 0 || h <= 0 || !clip(f, &cx, &cy, &cw, &ch))
        return;
    r = radius_in(w, h, r);
    band = (int)r + 1;
    for (j = cy; j < cy + ch; j++) {
        uint32_t *row = f->px + (size_t)j * f->pitch;
        int corner_row = j < y + band || j >= y + h - band;
        for (i = cx; i < cx + cw; i++)
            if (corner_row && (i < x + band || i >= x + w - band))
                blend(row + i, c, coverage(box_distance(i + 0.5f, j + 0.5f, (float)x, (float)y, (float)w, (float)h, r)));
            else
                blend(row + i, c, 255);
    }
}

void ui_ring(AmFrame *f, int x, int y, int w, int h, float r, float t, uint32_t c)
{
    int cx = x, cy = y, cw = w, ch = h, i, j, edge;
    if (w <= 0 || h <= 0 || !clip(f, &cx, &cy, &cw, &ch))
        return;
    r = radius_in(w, h, r);
    edge = (int)(r > t ? r : t) + 2;
    for (j = cy; j < cy + ch; j++) {
        uint32_t *row = f->px + (size_t)j * f->pitch;
        int near_y = j < y + edge || j >= y + h - edge;
        for (i = cx; i < cx + cw; i++) {
            float d;
            unsigned a, b;
            if (!near_y && i >= x + edge && i < x + w - edge) {
                i = x + w - edge - 1;   /* the middle of the row is empty */
                continue;
            }
            d = box_distance(i + 0.5f, j + 0.5f, (float)x, (float)y, (float)w, (float)h, r);
            a = coverage(d);
            b = coverage(d + t);        /* the box t further in */
            if (a > b)
                blend(row + i, c, a - b);
        }
    }
}

void ui_shadow(AmFrame *f, int x, int y, int w, int h, float r, float spread, uint32_t c)
{
    int s = (int)spread + 1, cx = x - s, cy = y - s, cw = w + 2 * s, ch = h + 2 * s, i, j;
    if (w <= 0 || h <= 0 || spread <= 0 || !clip(f, &cx, &cy, &cw, &ch))
        return;
    r = radius_in(w, h, r);
    for (j = cy; j < cy + ch; j++) {
        uint32_t *row = f->px + (size_t)j * f->pitch;
        for (i = cx; i < cx + cw; i++) {
            float d = box_distance(i + 0.5f, j + 0.5f, (float)x, (float)y, (float)w, (float)h, r), a;
            if (d <= 0 || d >= spread)
                continue;               /* under the box, or beyond the glow */
            a = 1.0f - d / spread;
            blend(row + i, c, (unsigned)(a * a * 255.0f + 0.5f));
        }
    }
}

/* ---- text ---------------------------------------------------------------------------------------------------- */
typedef struct Glyph {
    uint32_t key;                       /* face << 30 | px << 21 | character, + 1; 0 empty */
    int w, h, ox, oy, glyph;
    float advance;
    unsigned char *bits;
} Glyph;
#define GLYPHS 4096                     /* a power of two */
static Glyph glyphs[GLYPHS];
static int nglyphs;
static stbtt_fontinfo faces[UI_FONTS];
static int faces_ready;

static void faces_init(void)
{
    if (faces_ready)
        return;
    faces_ready = 1;
    if (!stbtt_InitFont(&faces[UI_REGULAR], asset_font_regular, 0) ||
        !stbtt_InitFont(&faces[UI_SEMIBOLD], asset_font_semibold, 0))
        faces_ready = -1;
}

static const Glyph *glyph_of(int font, int px, uint32_t ch)
{
    uint32_t key = ((uint32_t)font << 30 | (uint32_t)(px & 511) << 21 | (ch & 0x1FFFFF)) + 1, i;
    Glyph *g;
    float scale;
    int adv, lsb;
    for (i = (key * 2654435761u) >> 20 & (GLYPHS - 1);; i = (i + 1) & (GLYPHS - 1)) {
        g = &glyphs[i];
        if (g->key == key)
            return g;
        if (!g->key)
            break;
    }
    if (nglyphs >= GLYPHS * 3 / 4) {    /* full (sizes of many window sizes): start again */
        for (i = 0; i < GLYPHS; i++)
            free(glyphs[i].bits);
        memset(glyphs, 0, sizeof glyphs);
        nglyphs = 0;
        return glyph_of(font, px, ch);
    }
    scale = stbtt_ScaleForMappingEmToPixels(&faces[font], (float)px);
    g->key = key;
    g->glyph = stbtt_FindGlyphIndex(&faces[font], (int)ch);
    stbtt_GetGlyphHMetrics(&faces[font], g->glyph, &adv, &lsb);
    g->advance = (float)adv * scale;
    g->bits = stbtt_GetGlyphBitmap(&faces[font], scale, scale, g->glyph, &g->w, &g->h, &g->ox, &g->oy);
    if (!g->bits)
        g->w = g->h = 0;
    nglyphs++;
    return g;
}

/* the next character of UTF-8 text; bytes that are not UTF-8 count as Latin-1 */
static uint32_t next_char(const char **s)
{
    const unsigned char *p = (const unsigned char *)*s;
    uint32_t c = *p++;
    int n = c >= 0xF0 ? 3 : c >= 0xE0 ? 2 : c >= 0xC0 ? 1 : 0, i;
    if (n) {
        uint32_t v = c & (0x3Fu >> n);
        for (i = 0; i < n && (p[i] & 0xC0) == 0x80; i++)
            v = v << 6 | (p[i] & 0x3Fu);
        if (i == n) {
            c = v;
            p += n;
        }
    }
    *s = (const char *)p;
    return c;
}

int ui_cap(int px)
{
    return (px * 66 + 50) / 100;        /* Source Sans 3's capitals are 0.66 em high */
}

static int text_run(AmFrame *f, int font, int px, int x, int y, uint32_t c, const char *s)
{
    float pen = 0;                      /* the glyphs' own advances: no pair kerning */
    int base = y + ui_cap(px);
    faces_init();
    if (faces_ready < 0 || px < 4)
        return 0;
    while (*s) {
        const Glyph *g = glyph_of(font, px, next_char(&s));
        int gx, gy, i, j;
        if (f && g->bits) {
            gx = x + (int)floorf(pen + 0.5f) + g->ox;
            gy = base + g->oy;
            for (j = 0; j < g->h; j++) {
                if (gy + j < 0 || gy + j >= f->h)
                    continue;
                for (i = 0; i < g->w; i++)
                    if (gx + i >= 0 && gx + i < f->w && g->bits[j * g->w + i])
                        blend(f->px + (size_t)(gy + j) * f->pitch + gx + i, c, g->bits[j * g->w + i]);
            }
        }
        pen += g->advance;
    }
    return (int)ceilf(pen);
}

int ui_text(AmFrame *f, int font, int px, int x, int y, uint32_t c, const char *s)
{
    return text_run(f, font, px, x, y, c, s);
}

int ui_text_w(int font, int px, const char *s)
{
    return text_run(NULL, font, px, 0, 0, 0, s);
}

const char *ui_fit(int font, int px, const char *s, int max_w, int middle)
{
    static char bufs[8][512];
    static int k;
    char *b = bufs[k++ & 7];
    const char *starts[512];
    int n = 0, keep, head, tail;
    const char *p = s;
    if (ui_text_w(font, px, s) <= max_w)
        return s;
    while (*p && n < 511) {             /* where each character starts */
        starts[n++] = p;
        next_char(&p);
    }
    starts[n] = p;
    for (keep = n - 1; keep > 0; keep--) {
        head = middle ? keep / 3 : keep;
        tail = keep - head;
        snprintf(b, 512, "%.*s\xE2\x80\xA6%s", (int)(starts[head] - s), s, starts[n - tail]);
        if (ui_text_w(font, px, b) <= max_w)
            return b;
    }
    return "\xE2\x80\xA6";
}

/* ---- pictures ------------------------------------------------------------------------------------------------ */
int ui_image_png(UiImage *im, const unsigned char *png, unsigned int size)
{
    SDL_Surface *s = SDL_LoadPNG_IO(SDL_IOFromConstMem(png, size), true), *c;
    int y;
    memset(im, 0, sizeof *im);
    if (!s)
        return 0;
    c = SDL_ConvertSurface(s, SDL_PIXELFORMAT_ARGB8888);
    SDL_DestroySurface(s);
    if (!c)
        return 0;
    im->w = c->w;
    im->h = c->h;
    im->px = (uint32_t *)malloc((size_t)c->w * c->h * 4);
    if (im->px)
        for (y = 0; y < c->h; y++)
            memcpy(im->px + (size_t)y * c->w, (const uint8_t *)c->pixels + (size_t)y * c->pitch, (size_t)c->w * 4);
    SDL_DestroySurface(c);
    return im->px != NULL;
}

void ui_image_free(UiImage *im)
{
    free(im->px);
    memset(im, 0, sizeof *im);
}

/* the source pixels a destination pixel covers, in 1/256 of a source pixel: from, to (exclusive) */
static void span(int i, int src, int dst, uint32_t *from, uint32_t *to)
{
    *from = (uint32_t)(((uint64_t)i * src * 256) / dst);
    *to = (uint32_t)(((uint64_t)(i + 1) * src * 256) / dst);
    if (*to <= *from)
        *to = *from + 1;
}

void ui_image_scale(const UiImage *src, UiImage *dst, int w, int h)
{
    int x, y;
    ui_image_free(dst);
    if (!src->px || w <= 0 || h <= 0 || !(dst->px = (uint32_t *)malloc((size_t)w * h * 4)))
        return;
    dst->w = w;
    dst->h = h;
    for (y = 0; y < h; y++) {
        uint32_t y0, y1;
        span(y, src->h, h, &y0, &y1);
        for (x = 0; x < w; x++) {
            uint32_t x0, x1, sy, sx;
            uint64_t a = 0, r = 0, g = 0, b = 0, area = 0;
            span(x, src->w, w, &x0, &x1);
            for (sy = y0 >> 8; sy <= (y1 - 1) >> 8 && sy < (uint32_t)src->h; sy++) {
                uint32_t wy = (sy + 1) * 256 < y1 ? (sy + 1) * 256 : y1;
                wy -= sy * 256 > y0 ? sy * 256 : y0;
                for (sx = x0 >> 8; sx <= (x1 - 1) >> 8 && sx < (uint32_t)src->w; sx++) {
                    uint32_t wx = (sx + 1) * 256 < x1 ? (sx + 1) * 256 : x1, p = src->px[(size_t)sy * src->w + sx];
                    uint64_t wgt, pa;
                    wx -= sx * 256 > x0 ? sx * 256 : x0;
                    wgt = (uint64_t)wx * wy;
                    pa = (p >> 24) * wgt;       /* colours weighted by their alpha */
                    area += wgt;
                    a += pa;
                    r += (p >> 16 & 255) * pa;
                    g += (p >> 8 & 255) * pa;
                    b += (p & 255) * pa;
                }
            }
            if (!a || !area)
                dst->px[(size_t)y * w + x] = 0;
            else
                dst->px[(size_t)y * w + x] = (uint32_t)((a + area / 2) / area) << 24 |
                                             (uint32_t)((r + a / 2) / a) << 16 | (uint32_t)((g + a / 2) / a) << 8 |
                                             (uint32_t)((b + a / 2) / a);
        }
    }
}

void ui_image_draw(AmFrame *f, const UiImage *im, int x, int y, float r, int round_bottom, int dim)
{
    int i, j, band, bh;
    if (!im->px)
        return;
    r = radius_in(im->w, im->h, r);
    band = (int)r + 1;
    bh = round_bottom ? im->h : im->h + band + 1;   /* the box the corners are cut from */
    for (j = 0; j < im->h; j++) {
        int fy = y + j, corner_row = r > 0 && (j < band || (round_bottom && j >= im->h - band));
        if (fy < 0 || fy >= f->h)
            continue;
        for (i = 0; i < im->w; i++) {
            int fx = x + i;
            uint32_t p = im->px[(size_t)j * im->w + i];
            unsigned a = 255;
            if (fx < 0 || fx >= f->w)
                continue;
            if (corner_row && (i < band || i >= im->w - band))
                a = coverage(box_distance(i + 0.5f, j + 0.5f, 0, 0, (float)im->w, (float)bh, r));
            if (dim) {
                unsigned n = 255 - (unsigned)dim;
                p = (p & 0xFF000000u) | ((p >> 16 & 255) * n / 255) << 16 | ((p >> 8 & 255) * n / 255) << 8 |
                    ((p & 255) * n / 255);
            }
            blend(f->px + (size_t)fy * f->pitch + fx, p, a);
        }
    }
}
