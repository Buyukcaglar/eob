/* SPDX-License-Identifier: GPL-3.0-or-later */
/* VFX-compatible drawing primitives (vfx.h). Checked pixel for pixel against the original library code by
   tools/aesop/vfxtest.py. */
#include "vfx.h"

#include <math.h>
#include <stddef.h>
#include <string.h>

typedef struct { int32_t w, h, cx0, cy0, cx1, cy1; } Clip;

/* The pane clipped to its window's buffer: -1 if the window is empty, -2 if the pane is. */
static int32_t clip(const VPane *p, Clip *c, int allow_empty_window)
{
    const VWindow *w = p->window;
    c->w = w->x1 + 1 - w->x0;
    c->h = w->y1 + 1 - w->y0;
    if (allow_empty_window ? (c->w < 0 || c->h < 0) : (c->w <= 0 || c->h <= 0))
        return -1;
    c->cx0 = p->x0 > 0 ? p->x0 : 0;
    c->cy0 = p->y0 > 0 ? p->y0 : 0;
    c->cx1 = p->x1 < c->w - 1 ? p->x1 : c->w - 1;
    c->cy1 = p->y1 < c->h - 1 ? p->y1 : c->h - 1;
    if (c->cx1 < c->cx0 || c->cy1 < c->cy0)
        return -2;
    return 0;
}

int32_t vfx_pixel_write(const VPane *p, int32_t x, int32_t y, uint8_t color)
{
    Clip c;
    int32_t r = clip(p, &c, 0), old;
    uint8_t *a;
    if (r)
        return r;
    x += p->x0;
    y += p->y0;
    if (x < c.cx0 || x > c.cx1 || y < c.cy0 || y > c.cy1)
        return -3;
    a = p->window->buffer + (uint32_t)y * (uint32_t)c.w + (uint32_t)x;
    old = *a;
    *a = color;
    return old;
}

int32_t vfx_pixel_read(const VPane *p, int32_t x, int32_t y)
{
    Clip c;
    int32_t r = clip(p, &c, 0);
    if (r)
        return r;
    x += p->x0;
    y += p->y0;
    if (x < c.cx0 || x > c.cx1 || y < c.cy0 || y > c.cy1)
        return -3;
    return p->window->buffer[(uint32_t)y * (uint32_t)c.w + (uint32_t)x];
}

/* Every other pixel, the pattern shifted by one on alternate rows; the bottom row of a rectangle taller than one
   row is left out, and a row starting at its second pixel writes at least one pixel. */
int32_t vfx_rectangle_hash(const VPane *p, int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint8_t color)
{
    Clip c;
    int32_t r = clip(p, &c, 0), rows, width;
    uint8_t *row;
    if (r)
        return r;
    x0 += p->x0; y0 += p->y0; x1 += p->x0; y1 += p->y0;
    if (x0 < c.cx0) x0 = c.cx0;
    if (y0 < c.cy0) y0 = c.cy0;
    if (x1 > c.cx1) x1 = c.cx1;
    if (y1 > c.cy1) y1 = c.cy1;
    width = x1 - x0;
    if (width < 0)
        return -4;
    width++;
    rows = y1 - y0;
    if (rows < 0)
        return -4;
    row = p->window->buffer + (uint32_t)y0 * (uint32_t)c.w + (uint32_t)x0;
    for (;;) {
        uint8_t *d = row;
        int32_t n = width;
        if (rows & 1) {
            d++;
            n--;
        }
        do {
            *d = color;
            d += 2;
            n -= 2;
        } while (n > 0);
        if (--rows <= 0)
            break;
        row += c.w;
    }
    return 0;
}

int32_t vfx_pane_wipe(const VPane *p, uint8_t color)
{
    Clip c;
    int32_t r = clip(p, &c, 0), y;
    if (r)
        return r;
    for (y = c.cy0; y <= c.cy1; y++)
        memset(p->window->buffer + (uint32_t)y * (uint32_t)c.w + (uint32_t)c.cx0, color, (size_t)(c.cx1 + 1 - c.cx0));
    return 0;
}

/* The part of src (offset by sx, sy) that falls inside dst (offset by dx, dy) is copied, as memmove; with a
   color in 0..255 as fill, that part of dst is filled with it instead. */
int32_t vfx_pane_copy(const VPane *src, int32_t sx, int32_t sy, const VPane *dst, int32_t dx, int32_t dy,
                      int32_t fill)
{
    Clip a, b;
    int32_t r, ox, oy, x0, y0, x1, y1, y, w;
    if ((r = clip(src, &a, 1)))
        return r;
    if ((r = clip(dst, &b, 1)))
        return r;
    sx += src->x0; sy += src->y0;
    dx += dst->x0; dy += dst->y0;
    ox = sx - dx;                              /* source x of destination x: x + ox */
    oy = sy - dy;
    x0 = a.cx0 > b.cx0 + ox ? a.cx0 : b.cx0 + ox;
    y0 = a.cy0 > b.cy0 + oy ? a.cy0 : b.cy0 + oy;
    x1 = a.cx1 < b.cx1 + ox ? a.cx1 : b.cx1 + ox;
    y1 = a.cy1 < b.cy1 + oy ? a.cy1 : b.cy1 + oy;
    if (x1 < x0 || y1 < y0)
        return -3;
    w = x1 + 1 - x0;
    if (fill & ~0xFF) {
        if (y0 > y0 - oy) {                    /* the original walks rows downwards then; same result as memmove */
            for (y = y0; y <= y1; y++)
                memmove(dst->window->buffer + (uint32_t)(y - oy) * (uint32_t)b.w + (uint32_t)(x0 - ox),
                        src->window->buffer + (uint32_t)y * (uint32_t)a.w + (uint32_t)x0, (size_t)w);
        } else {
            for (y = y1; y >= y0; y--)
                memmove(dst->window->buffer + (uint32_t)(y - oy) * (uint32_t)b.w + (uint32_t)(x0 - ox),
                        src->window->buffer + (uint32_t)y * (uint32_t)a.w + (uint32_t)x0, (size_t)w);
        }
    } else
        for (y = y0; y <= y1; y++)
            memset(dst->window->buffer + (uint32_t)(y - oy) * (uint32_t)b.w + (uint32_t)(x0 - ox), fill, (size_t)w);
    return 0;
}

/* ---- shapes ------------------------------------------------------------------------------------------------ */
static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

static const uint8_t *shape(const uint8_t *shapes, int32_t n)
{
    return shapes + rd32(shapes + 8 + 8 * (uint32_t)n);
}

uint32_t vfx_shape_bounds(const uint8_t *shapes, int32_t n) { return rd32(shape(shapes, n)); }
uint32_t vfx_shape_origin(const uint8_t *shapes, int32_t n) { return rd32(shape(shapes, n) + 4); }

uint32_t vfx_shape_resolution(const uint8_t *shapes, int32_t n)
{
    const uint8_t *s = shape(shapes, n);
    uint32_t w = rd32(s + 16) - rd32(s + 8) + 1, h = rd32(s + 20) - rd32(s + 12) + 1;
    return w << 16 | (h & 0xFFFF);
}

uint32_t vfx_shape_minxy(const uint8_t *shapes, int32_t n)
{
    const uint8_t *s = shape(shapes, n);
    return rd32(s + 8) << 16 | (rd32(s + 12) & 0xFFFF);
}

/* One row of RLE: 0 ends the row, 1 skips the next byte's count of pixels, 2n paints n pixels of the next
   byte's color, 2n+1 copies the n bytes that follow. Pixels outside [lo, hi] (buffer x) are not written. */
static const uint8_t *draw_row(const uint8_t *s, uint8_t *row, int32_t x, int32_t lo, int32_t hi,
                               const uint8_t *xlat)
{
    for (;;) {
        uint8_t b = *s++;
        int32_t n = b >> 1, i;
        if (b == 0)
            return s;
        if (b == 1) {
            x += *s++;
            continue;
        }
        if (!(b & 1)) {
            uint8_t c = xlat ? xlat[*s] : *s;
            s++;
            for (i = 0; i < n; i++, x++)
                if (x >= lo && x <= hi)
                    row[x] = c;
        } else {
            for (i = 0; i < n; i++, x++, s++)
                if (x >= lo && x <= hi)
                    row[x] = xlat ? xlat[*s] : *s;
        }
    }
}

static const uint8_t *skip_row(const uint8_t *s)
{
    for (;;) {
        uint8_t b = *s++;
        if (b == 0)
            return s;
        if (b == 1 || !(b & 1))
            s++;
        else
            s += b >> 1;
    }
}

static int32_t shape_draw(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y,
                          const uint8_t *xlat)
{
    Clip c;
    int32_t r = clip(p, &c, 0), x1, y1, x2, y2, row;
    const uint8_t *s;
    if (r)
        return r;
    x += p->x0;
    y += p->y0;
    s = shape(shapes, n);
    x1 = (int32_t)rd32(s + 8) + x;
    y1 = (int32_t)rd32(s + 12) + y;
    x2 = (int32_t)rd32(s + 16) + x;
    y2 = (int32_t)rd32(s + 20) + y;
    s += 24;
    if (x2 < x1 || y2 < y1)
        return -4;
    if ((x1 < c.cx0 && x2 < c.cx0) || (x1 > c.cx1 && x2 > c.cx1) || (y1 < c.cy0 && y2 < c.cy0) ||
        (y1 > c.cy1 && y2 > c.cy1))
        return -3;
    for (row = y1; row < c.cy0; row++)
        s = skip_row(s);
    for (; row <= y2 && row <= c.cy1; row++)
        s = draw_row(s, p->window->buffer + (uint32_t)row * (uint32_t)c.w, x1, c.cx0, c.cx1, xlat);
    return 0;
}

int32_t vfx_shape_draw(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y)
{
    return shape_draw(p, shapes, n, x, y, NULL);
}

/* VFX keeps one lookaside table, set by vfx_shape_lookaside; the translated draw passes every pixel through it
   (255 is not transparent here). */
static uint8_t lookaside_table[256];

void vfx_shape_lookaside(const uint8_t *table)
{
    memcpy(lookaside_table, table, 256);
}

int32_t vfx_shape_translate_draw(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y)
{
    return shape_draw(p, shapes, n, x, y, lookaside_table);
}

/* The rectangle the shape's pixels cover when drawn at x, y: {x0, y0, x1, y1} with x1 one past the last pixel
   and y1 the last row; mirrored about x (mirror & 1) and y (mirror & 2) as the original does, which makes the
   mirrored x0 one past its pixels instead. An empty shape gives 0x7FFFFFFF / 0x80000000 bounds, a shape without
   rows all zeros. */
int32_t vfx_shape_visible_rectangle(const uint8_t *shapes, int32_t n, int32_t x, int32_t y, int32_t mirror,
                                    int32_t rect[4])
{
    const uint8_t *s = shape(shapes, n);
    int32_t x0 = 0, y0 = 0, x1 = 0, y1 = 0, rows = (int32_t)rd32(s + 20) + 1 - (int32_t)rd32(s + 12), row, t;
    if (rows > 0) {
        x0 = y0 = 0x7FFFFFFF;
        x1 = y1 = (int32_t)0x80000000u;
        row = (int32_t)rd32(s + 12) + y;
        for (s += 24; rows > 0; rows--, row++) {
            int32_t px = (int32_t)rd32(shape(shapes, n) + 8) + x;
            for (;;) {
                uint8_t b = *s++;
                int32_t len = b >> 1;
                if (b == 0)
                    break;
                if (b == 1) {
                    px += *s++;
                    continue;
                }
                s += (b & 1) ? len : 1;
                if (x0 >= px) x0 = px;
                px += len;
                if (x1 <= px) x1 = px;
                if (y0 >= row) y0 = row;
                if (y1 <= row) y1 = row;
            }
        }
    }
    if (mirror & 1) {
        t = x + x - x0;
        x0 = x + x - x1;
        x1 = t;
    }
    if (mirror & 2) {
        t = y + y - y0;
        y0 = y + y - y1;
        y1 = t;
    }
    rect[0] = x0;
    rect[1] = y0;
    rect[2] = x1;
    rect[3] = y1;
    return 0;
}

/* ---- shape_transform ---------------------------------------------------------------------------------------- */
/* round(65536 * cos(i / 10 degrees)), i = 0..900: equal to the table in the library. */
static int32_t cos_table[901];

static void sin_cos(int32_t a, int32_t *c, int32_t *s)
{
    int32_t b;
    if (!cos_table[0]) {
        int i;
        for (i = 0; i <= 900; i++)
            cos_table[i] = (int32_t)floor(65536.0 * cos(i * 3.14159265358979323846 / 1800.0) + 0.5);
    }
    if (a < 0)
        do
            a += 3600;
        while (a < 0);
    while (a > 3600)
        a -= 3600;
    if (a <= 1800) {
        if (a <= 900) {
            *c = cos_table[a];
            *s = cos_table[900 - a];
        } else {
            b = 1800 - a;
            *c = -cos_table[b];
            *s = cos_table[900 - b];
        }
    } else {
        b = 3600 - a;
        if (b <= 900) {
            *c = cos_table[b];
            *s = -cos_table[900 - b];
        } else {
            b = 1800 - b;
            *c = -cos_table[b];
            *s = -cos_table[900 - b];
        }
    }
}

static int32_t fixmul(int32_t a, int32_t b) { return (int32_t)(((int64_t)a * b + 0x8000) >> 16); }

/* The corner (px, py) of the shape rotated by rot (tenths of degrees) and scaled (16.16) around org. */
static void rotate_point(int32_t px, int32_t py, int32_t ox, int32_t oy, int32_t rot, int32_t xs, int32_t ys,
                         int32_t *rx, int32_t *ry)
{
    int32_t c, s, bx, by;
    sin_cos(rot, &c, &s);
    bx = (int32_t)(((int64_t)(int32_t)((uint32_t)(px - ox) << 16) * xs + 0x8000) >> 32);
    by = (int32_t)(((int64_t)(int32_t)((uint32_t)(py - oy) << 16) * ys + 0x8000) >> 32);
    *rx = fixmul(bx, c) - fixmul(by, s) + ox;
    *ry = fixmul(by, c) + fixmul(bx, s) + oy;
}

/* An edge's step per scanline: (int16)d / n as 16.16, as the library's idiv computes it. */
static int32_t edge_div(int32_t d, int32_t n)
{
    int64_t q = ((int64_t)(int16_t)d * 65536 * 65536) / (int32_t)((uint32_t)n << 16);
    return (int32_t)q;
}

/* A 16.16 difference over a span of n pixels, as 16.16. */
static int32_t span_div(int32_t d, int32_t n)
{
    return (int32_t)(((int64_t)d * 65536) / (int32_t)((uint32_t)n << 16));
}

static int32_t advance(int32_t c, int32_t slope)
{
    return (int32_t)(((int64_t)(int32_t)((uint32_t)c << 16) * slope) >> 16);
}

typedef struct { int32_t x, y, pad, u, v; } TVert;

typedef struct {
    TVert *start;               /* the vertex the current edge starts from */
    TVert *cur;                 /* and the one it ends at, where the next edge starts */
    int32_t count;              /* scanlines left on the edge */
    int32_t dx, du, dv;         /* steps per scanline, 16.16 */
} Edge;

/* Takes the next edge (dir -1: the left chain, backwards; +1: the right chain); with skip, edges above the
   window and flat edges are passed over, as at the start of the scan. */
static int edge_next(Edge *e, TVert *v, int dir, int skip, int32_t *x, int32_t *u, int32_t *w)
{
    int guard = 0;
    for (;;) {
        TVert *a = e->cur, *b = a + dir;
        int32_t dy;
        if (b < v)
            b = v + 3;
        else if (b > v + 3)
            b = v;
        e->start = a;
        e->cur = b;
        dy = b->y - a->y;
        if (skip) {
            if ((a->y < 0 && b->y <= 0) || dy == 0) {
                if (++guard > 8)
                    return 0;                   /* the original would loop forever here */
                continue;
            }
        } else if (dy == 0)
            dy = 1;
        e->count = dy;
        e->dx = edge_div(b->x - a->x, dy);
        e->du = edge_div(b->u - a->u, dy);
        e->dv = edge_div(b->v - a->v, dy);
        *x = (int32_t)((uint32_t)a->x << 16) + 0x8000;
        *u = (int32_t)((uint32_t)a->u << 16) + 0x8000;
        *w = (int32_t)((uint32_t)a->v << 16) + 0x8000;
        return 1;
    }
}

/* Draws the shape scaled (16.16, negative mirrors) and rotated (tenths of degrees) about its origin: the shape is
   first drawn into buffer (its resolution's width * height bytes; with VFX_TRANSFORM_KEEP the buffer already
   holds it, with VFX_TRANSFORM_LOOKASIDE the lookaside table applies), then its rectangle is mapped as a polygon
   with 255 transparent. Note that this one clips against the window's own x0..y1 as well as the pane, and
   places x, y relative to that clip rectangle's corner. Returns 0 (the original returns whatever its registers
   held). */
int32_t vfx_shape_transform(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y,
                            uint8_t *buffer, int32_t rot, int32_t xscale, int32_t yscale, int32_t flags)
{
    VWindow tw;
    VPane tp;
    TVert v[4];
    Edge le, re;
    uint32_t res, mxy;
    int32_t wm1, hm1, ox, oy, offx, offy, W, cw, ch, cxl, cyl, tww, k, miny, maxy, rows, t;
    int32_t lx, lu, lv, rx, ru, rv, du_s = 0, dv_s = 0, tab[4] = {0, 0, 0, 0};
    uint32_t all = 0xF;
    uint8_t *base, *dst;
    TVert *top = v;
    const VWindow *win = p->window;
    static const int8_t corner[4][2] = {{0, 0}, {1, 0}, {1, 1}, {0, 1}};

    if (xscale == 0x10000 && yscale == 0x10000 && rot == 0)
        return shape_draw(p, shapes, n, x, y, (flags & VFX_TRANSFORM_LOOKASIDE) ? lookaside_table : NULL);
    res = vfx_shape_resolution(shapes, n);
    wm1 = (int32_t)(res >> 16) - 1;
    hm1 = (int32_t)(res & 0xFFFF) - 1;
    tw.buffer = buffer;
    tw.x0 = tw.y0 = 0;
    tw.x1 = wm1;
    tw.y1 = hm1;
    tp.window = &tw;
    tp.x0 = tp.y0 = 0;
    tp.x1 = wm1;
    tp.y1 = hm1;
    mxy = vfx_shape_minxy(shapes, n);
    oy = -(int32_t)(int16_t)(mxy & 0xFFFF);
    ox = -((int32_t)mxy >> 16);
    if (!(flags & VFX_TRANSFORM_KEEP)) {
        vfx_pane_wipe(&tp, 0xFF);
        shape_draw(&tp, shapes, n, ox, oy, (flags & VFX_TRANSFORM_LOOKASIDE) ? lookaside_table : NULL);
    }
    offx = x - ox;
    offy = y - oy;
    for (k = 0; k < 4; k++) {
        int32_t px = corner[k][0] ? wm1 : 0, py = corner[k][1] ? hm1 : 0, rx_, ry_;
        rotate_point(px, py, ox, oy, rot, xscale, yscale, &rx_, &ry_);
        v[k].x = rx_ + offx;
        v[k].y = ry_ + offy;
        v[k].pad = 0;
        v[k].u = px;
        v[k].v = py;
    }
    W = win->x1 - win->x0 + 1;
    cxl = win->x0 > p->x0 ? win->x0 : p->x0;
    cw = (win->x1 < p->x1 ? win->x1 : p->x1) - cxl;
    if (cw < 0)
        return 0;
    cyl = win->y0 > p->y0 ? win->y0 : p->y0;
    ch = (win->y1 < p->y1 ? win->y1 : p->y1) - cyl;
    if (ch < 0)
        return 0;
    base = win->buffer + (uint32_t)cyl * (uint32_t)W + (uint32_t)cxl;
    tww = wm1 + 1;

    miny = 0x7FFF;
    maxy = -0x8000;
    for (k = 0; k < 4; k++) {
        uint32_t code = ((uint32_t)v[k].x >> 31) << 3 | ((uint32_t)(cw - v[k].x) >> 31) << 2 |
                        ((uint32_t)v[k].y >> 31) << 1 | ((uint32_t)(ch - v[k].y) >> 31);
        if (v[k].y <= miny) {
            miny = v[k].y;
            top = &v[k];
        }
        if (v[k].y >= maxy)
            maxy = v[k].y;
        all &= code;
    }
    if (all || maxy == miny)
        return 0;
    le.cur = re.cur = top;
    {
        if (!edge_next(&le, v, -1, 1, &lx, &lu, &lv) || !edge_next(&re, v, 1, 1, &rx, &ru, &rv))
            return 0;
        rows = ch - miny;
        t = maxy - ch;
        if (t <= 0)
            rows += t;
        if (-miny > 0) {
            int32_t c;
            rows -= -miny;
            miny = 0;
            c = 0 - le.start->y;
            le.count -= c;
            lx += advance(c, le.dx);
            lu += advance(c, le.du);
            lv += advance(c, le.dv);
            c = 0 - re.start->y;
            re.count -= c;
            rx += advance(c, re.dx);
            ru += advance(c, re.du);
            rv += advance(c, re.dv);
        }
    }
    dst = base + (uint32_t)miny * (uint32_t)W;
    for (;;) {
        int32_t ax = lx, bx = rx, cu = lu, du_ = ru, sv = lv, dv_ = rv, xl, xr, LU, count, i;
        if (!(bx > ax)) {
            t = ax; ax = bx; bx = t;
            t = cu; cu = du_; du_ = t;
            t = sv; sv = dv_; dv_ = t;
        }
        xl = ax >> 16;
        xr = bx >> 16;
        if (xl <= cw && xr >= 0) {
            const uint8_t *src;
            uint8_t *d;
            uint32_t ue, ua, ve, va;
            LU = cu;
            if (xr - xl) {
                int32_t span = xr - xl, ip, cs, ip2, vc, prod, c;
                uint32_t frac, frac2;
                du_s = span_div(du_ - cu, span);
                frac = (uint32_t)du_s & 0xFFFF;
                ip = (int32_t)(((uint32_t)du_s >> 16) & 0xFFFF);
                cs = 1;
                if (ip & 0x8000) {
                    ip |= (int32_t)0xFFFF0000u;
                    cs = -1;
                    ip += frac != 0;
                }
                cs += ip;
                dv_s = span_div(dv_ - sv, span);
                frac2 = (uint32_t)dv_s & 0xFFFF;
                ip2 = (int32_t)(((uint32_t)dv_s >> 16) & 0xFFFF);
                vc = tww;
                if (ip2 & 0x8000) {
                    vc = -tww;
                    ip2 += frac2 != 0;
                }
                prod = (int16_t)(uint16_t)((uint32_t)(int16_t)tww * (uint32_t)(int16_t)ip2);
                tab[0] = ip + prod;
                tab[1] = tab[0] + vc;
                tab[2] = cs + prod;
                tab[3] = tab[2] + vc;
                c = 0 - xl;
                if (c > 0) {
                    xl += c;
                    LU += advance(c, du_s);
                    sv += advance(c, dv_s);
                }
                t = xr - cw;
                if (t > 0)
                    xr -= t;
            }
            src = buffer + ((uint32_t)sv >> 16) * (uint32_t)tww + ((uint32_t)LU >> 16);
            d = dst + xl;
            count = xr - xl;
            ue = (uint32_t)LU;
            ua = (uint32_t)du_s;
            if ((int32_t)ua < 0) {
                ua = 0u - ua;
                ue = ~ue;
            }
            ua <<= 16;
            ue <<= 16;
            ve = (uint32_t)sv;
            va = (uint32_t)dv_s;
            if ((int32_t)va < 0) {
                va = 0u - va;
                ve = ~ve;
            }
            va <<= 16;
            ve <<= 16;
            for (i = 0; i <= count; i++) {
                uint32_t nu = ue + ua, nv = ve + va;
                int idx = (nu < ue) << 1 | (nv < ve);
                if (*src != 0xFF)
                    d[i] = *src;
                ue = nu;
                ve = nv;
                src += tab[idx];
            }
        }
        dst += W;
        if (--rows < 0)
            return 0;
        if (rows == 0) {
            lx += le.dx; lu += le.du; lv += le.dv;
            rx += re.dx; ru += re.du; rv += re.dv;
            continue;
        }
        if (--le.count == 0)
            edge_next(&le, v, -1, 0, &lx, &lu, &lv);
        else {
            lx += le.dx; lu += le.du; lv += le.dv;
        }
        if (--re.count == 0)
            edge_next(&re, v, 1, 0, &rx, &ru, &rv);
        else {
            rx += re.dx; ru += re.du; rv += re.dv;
        }
    }
}

/* Scrolls the pane's contents by dx, dy. Without VFX_SCROLL_WRAP the uncovered part is filled with background
   (and the whole pane when the shift is at least its size); with it the contents rotate, through buffer (the
   pane's width * height bytes; without a buffer the size needed is returned). The pane's own size is used
   unclipped, as the original does. */
int32_t vfx_pane_scroll(const VPane *p, int32_t dx, int32_t dy, int32_t mode, int32_t background, uint8_t *buffer)
{
    int32_t w = p->x1 + 1 - p->x0, h = p->y1 + 1 - p->y0, fill;
    VWindow tw;
    VPane tp;
    const VPane *src;
    static const int8_t off[8][2] = {{1, 1}, {1, 0}, {1, -1}, {0, 1}, {0, -1}, {-1, 1}, {-1, 0}, {-1, -1}};
    int i;
    if (w <= 0 || h <= 0)
        return -2;
    if (mode != VFX_SCROLL_WRAP) {
        if ((dx < 0 ? -dx : dx) >= w || (dy < 0 ? -dy : dy) >= h)
            return vfx_pane_wipe(p, (uint8_t)background);
        src = p;
        fill = background;
    } else {
        if (!buffer)
            return (int32_t)((uint32_t)w * (uint32_t)h);
        tw.buffer = buffer;
        tw.x0 = tw.y0 = 0;
        tw.x1 = w - 1;
        tw.y1 = h - 1;
        tp.window = &tw;
        tp.x0 = tp.y0 = 0;
        tp.x1 = w - 1;
        tp.y1 = h - 1;
        vfx_pane_copy(p, 0, 0, &tp, 0, 0, -1);
        dx %= w;
        dy %= h;
        src = &tp;
        fill = -1;
    }
    if (dx | dy) {
        vfx_pane_copy(src, 0, 0, p, dx, dy, -1);
        for (i = 0; i < 8; i++)
            vfx_pane_copy(src, off[i][0] * w, off[i][1] * h, p, dx, dy, fill);
    }
    return 0;
}

/* ---- lines --------------------------------------------------------------------------------------------------- */
/* Fixed-point helpers of the clipper: the slope is the minor axis' step per major-axis pixel as a 0.32 fraction. */
static uint32_t mulr(uint32_t t, uint32_t slope) { return (uint32_t)(((uint64_t)t * slope + 0x80000000u) >> 32); }

static uint32_t div_up(uint32_t t, uint32_t slope)      /* the original's  dec edx / div / cmp edx,1 / sbb eax,-1 */
{
    uint64_t n = (uint64_t)(uint32_t)(t - 1) << 32 | 0x80000000u;
    return (uint32_t)(n / slope) + (n % slope != 0);
}

static uint32_t div_down(uint32_t t, uint32_t slope)    /* div / cmp edx,1 / sbb eax,0 */
{
    uint64_t n = (uint64_t)t << 32 | 0x80000000u;
    return (uint32_t)(n / slope) - (n % slope == 0);
}

static int32_t neg_if(uint32_t v, uint32_t s) { return (int32_t)((v ^ s) - s); }
static uint32_t sign_bit(int32_t a, int32_t b) { return ((uint32_t)a - (uint32_t)b) >> 31; }

static void plot(uint8_t *d, int32_t mode, intptr_t parm)
{
    *d = mode == VFX_LINE_TRANSLATE ? ((const uint8_t *)parm)[*d] : (uint8_t)parm;
}

/* A line from x0,y0 to x1,y1 (pane coordinates), clipped by the original's iterative Cohen-Sutherland clipper so
   that the same pixels are set. Mode VFX_LINE_DRAW paints color parm; VFX_LINE_TRANSLATE passes the pixels
   through the table at parm (an address). Returns 0 or 1 (the line was clipped) for sloped lines, 2 when nothing
   is visible, and -1 / -2 for an empty window / pane. The original returns stack garbage for horizontal and
   vertical lines that are visible; this returns 0. */
int32_t vfx_line_draw(const VPane *p, int32_t x0, int32_t y0, int32_t x1, int32_t y1, int32_t mode, intptr_t parm)
{
    const VWindow *win = p->window;
    int32_t W = win->x1 + 1 - win->x0, H = win->y1 + 1 - win->y0, cx0, cy0, cx1, cy1;
    int32_t DX, DY, adx, ady, X0, Y0, X1, Y1, step, n;
    uint32_t sx, sy, sgn, nsgn, slope, clipped = 0;
    uint8_t *d;
    if (W <= 0 || H <= 0)
        return -1;
    x0 += p->x0; x1 += p->x0;
    y0 += p->y0; y1 += p->y0;
    cx0 = p->x0 > 0 ? p->x0 : 0;
    cy0 = p->y0 > 0 ? p->y0 : 0;
    cx1 = p->x1 < W - 1 ? p->x1 : W - 1;
    cy1 = p->y1 < H - 1 ? p->y1 : H - 1;
    if (cx1 < cx0 || cy1 < cy0)
        return -2;
    DX = x1 - x0; sx = DX < 0 ? 0xFFFFFFFFu : 0; adx = DX < 0 ? -DX : DX;
    DY = y1 - y0; sy = DY < 0 ? 0xFFFFFFFFu : 0; ady = DY < 0 ? -DY : DY;
    if (DX == 0 || DY == 0) {
        int32_t lo, hi;
        if (DX == 0) {
            if (x0 < cx0 || x0 > cx1 || (y0 > y1 ? y0 : y1) < cy0 || (y0 < y1 ? y0 : y1) > cy1)
                return 2;
            lo = y0 < cy0 ? cy0 : y0; Y0 = lo > cy1 ? cy1 : lo;
            hi = y1 < cy0 ? cy0 : y1; Y1 = hi > cy1 ? cy1 : hi;
            X0 = x0;
            step = (int32_t)(((uint32_t)W ^ sy) - sy);
            n = (Y1 > Y0 ? Y1 - Y0 : Y0 - Y1) + 1;
        } else {
            if (y0 < cy0 || y0 > cy1 || (x0 > x1 ? x0 : x1) < cx0 || (x0 < x1 ? x0 : x1) > cx1)
                return 2;
            lo = x0 < cx0 ? cx0 : x0; X0 = lo > cx1 ? cx1 : lo;
            hi = x1 < cx0 ? cx0 : x1; X1 = hi > cx1 ? cx1 : hi;
            Y0 = y0;
            step = (int32_t)((sx + 1) | sx);
            n = (X1 > X0 ? X1 - X0 : X0 - X1) + 1;
        }
        for (d = win->buffer + (uint32_t)(Y0 * W + X0); n > 0; n--, d += step)
            plot(d, mode, parm);
        return 0;
    }
    sgn = sx ^ sy;
    nsgn = ~sgn;
    slope = adx == ady ? 0xFFFFFFFFu : adx < ady ? (uint32_t)(((uint64_t)(uint32_t)adx << 32) / (uint32_t)ady)
                                                 : (uint32_t)(((uint64_t)(uint32_t)ady << 32) / (uint32_t)adx);
    X0 = x0; Y0 = y0; X1 = x1; Y1 = y1;
    for (;;) {
        uint32_t dl = sign_bit(X0, cx0) << 3 | sign_bit(cx1, X0) << 2 | sign_bit(Y0, cy0) << 1 | sign_bit(cy1, Y0);
        uint32_t dh = sign_bit(X1, cx0) << 3 | sign_bit(cx1, X1) << 2 | sign_bit(Y1, cy0) << 1 | sign_bit(cy1, Y1);
        clipped |= dl | dh;
        if (!(dl | dh))
            break;
        if (dl & dh)
            return 2;
        if (adx >= ady) {                                   /* x major */
            if (dl & 8)      { X0 = cx0; Y0 = y0 + neg_if(mulr((uint32_t)(cx0 - x0), slope), sgn); }
            else if (dl & 4) { X0 = cx1; Y0 = y0 + neg_if(mulr((uint32_t)(x0 - cx1), slope), nsgn); }
            else if (dl & 2) { Y0 = cy0; X0 = x0 + neg_if(div_up((uint32_t)(cy0 - y0), slope), sgn); }
            else if (dl & 1) { Y0 = cy1; X0 = x0 + neg_if(div_up((uint32_t)(y0 - cy1), slope), nsgn); }
            else if (dh & 8) { X1 = cx0; Y1 = y0 + neg_if(mulr((uint32_t)(x0 - cx0), slope), nsgn); }
            else if (dh & 4) { X1 = cx1; Y1 = y0 + neg_if(mulr((uint32_t)(cx1 - x0), slope), sgn); }
            else if (dh & 2) { Y1 = cy0; X1 = x0 + neg_if(div_down((uint32_t)(y0 - cy0), slope), nsgn); }
            else             { Y1 = cy1; X1 = x0 + neg_if(div_down((uint32_t)(cy1 - y0), slope), sgn); }
        } else {                                            /* y major */
            if (dl & 8)      { X0 = cx0; Y0 = y0 + neg_if(div_up((uint32_t)(cx0 - x0), slope), sgn); }
            else if (dl & 4) { X0 = cx1; Y0 = y0 + neg_if(div_up((uint32_t)(x0 - cx1), slope), nsgn); }
            else if (dl & 2) { Y0 = cy0; X0 = x0 + neg_if(mulr((uint32_t)(cy0 - y0), slope), sgn); }
            else if (dl & 1) { Y0 = cy1; X0 = x0 + neg_if(mulr((uint32_t)(y0 - cy1), slope), nsgn); }
            else if (dh & 8) { X1 = cx0; Y1 = y0 + neg_if(div_down((uint32_t)(x0 - cx0), slope), nsgn); }
            else if (dh & 4) { X1 = cx1; Y1 = y0 + neg_if(div_down((uint32_t)(cx1 - x0), slope), sgn); }
            else if (dh & 2) { Y1 = cy0; X1 = x0 + neg_if(mulr((uint32_t)(y0 - cy0), slope), nsgn); }
            else             { Y1 = cy1; X1 = x0 + neg_if(mulr((uint32_t)(cy1 - y0), slope), sgn); }
        }
    }
    d = win->buffer + (uint32_t)(Y0 * W + X0);
    step = (int32_t)(((uint32_t)W ^ sy) - sy);
    if (adx == ady) {
        step += (int32_t)((sx + 1) | sx);
        for (n = (X1 > X0 ? X1 - X0 : X0 - X1) + 1; n > 0; n--, d += step)
            plot(d, mode, parm);
    } else if (adx > ady) {
        uint32_t frac = (uint32_t)(X0 > x0 ? X0 - x0 : x0 - X0) * slope + 0x80000000u, f;
        for (n = (X1 > X0 ? X1 - X0 : X0 - X1) + 1; n > 0; n--) {
            plot(d, mode, parm);
            d += sx ? -1 : 1;
            f = frac + slope;
            if (f < frac)
                d += step;
            frac = f;
        }
    } else {
        uint32_t frac = (uint32_t)(Y0 > y0 ? Y0 - y0 : y0 - Y0) * slope + 0x80000000u, f;
        for (n = (Y1 > Y0 ? Y1 - Y0 : Y0 - Y1) + 1; n > 0; n--) {
            plot(d, mode, parm);
            d += step;
            f = frac + slope;
            if (f < frac)
                d += sx ? -1 : 1;
            frac = f;
        }
    }
    return clipped != 0;
}

/* ---- fonts --------------------------------------------------------------------------------------------------- */
/* A character: u32 width, then height rows of width bytes. */
static const uint8_t *character(const uint8_t *font, int32_t ch)
{
    return font + rd32(font + 16 + 4 * (uint32_t)ch);
}

int32_t vfx_character_width(const uint8_t *font, int32_t ch)
{
    return (int32_t)rd32(character(font, ch));
}

/* Unlike the other primitives, the clip rectangle here is the pane intersected with the window's own x0..x1 and
   y0..y1. Without a lookaside table the bytes are copied as they are; with one they are translated and 255 is
   left transparent. Returns the character's width. */
int32_t vfx_character_draw(const VPane *p, int32_t x, int32_t y, const uint8_t *font, int32_t ch,
                           const uint8_t *lookaside)
{
    const VWindow *w = p->window;
    const uint8_t *s = character(font, ch);
    int32_t cx0 = p->x0 > w->x0 ? p->x0 : w->x0, cx1 = p->x1 < w->x1 ? p->x1 : w->x1;
    int32_t cy0 = p->y0 > w->y0 ? p->y0 : w->y0, cy1 = p->y1 < w->y1 ? p->y1 : w->y1;
    int32_t width = (int32_t)rd32(s), cols = width, rows = (int32_t)rd32(font + 8), d, stride, i;
    uint8_t *dst;
    if (width == 0)
        return 0;
    s += 4;
    x += p->x0;
    y += p->y0;
    if ((d = cx1 + 1 - cols - x) < 0 && (cols += d) <= 0)
        return width;
    if ((d = x - cx0) < 0) {
        if ((cols += d) <= 0)
            return width;
        s -= d;
        x -= d;
    }
    if ((d = cy1 + 1 - rows - y) < 0 && (rows += d) <= 0)
        return width;
    if ((d = y - cy0) < 0) {
        if ((rows += d) <= 0)
            return width;
        y -= d;
        s -= d * width;
    }
    stride = w->x1 + 1 - w->x0;
    dst = w->buffer + (uint32_t)(stride * y + x);
    for (; rows > 0; rows--, s += width, dst += stride)
        if (!lookaside)
            memcpy(dst, s, (size_t)cols);
        else
            for (i = 0; i < cols; i++)
                if (lookaside[s[i]] != 0xFF)
                    dst[i] = lookaside[s[i]];
    return width;
}

/* ---- palette fades and the dissolve ---------------------------------------------------------------------- */
VDriver vfx_driver;

/* The library's scratch area, which pixel_fade, window_fade and color_scan share; window_fade depends on what an
   earlier call left in it, so it is kept the same way here (offsets as in the library). */
static uint8_t scratch[0xD00];
#define SCR_CUR  0x000      /* window_fade: the current palette;          pixel_fade: source row pointers */
#define SCR_LIST 0x300      /* window_fade: the colors in the window */
#define SCR_DIFF 0x400      /* window_fade: per channel |current - target| */
#define SCR_DIR  0x700      /* color_scan, window_fade: seen flags, then step directions; pixel_fade: dest rows */
#define SCR_ACC  0xA00      /* window_fade: per channel error accumulators */

static void wait_vblank(void)
{
    if (vfx_driver.wait_vblank)
        vfx_driver.wait_vblank();
}

/* Unique colors in the pane (unclipped), each row from right to left, rows from the top; returns the count and
   stores them in colors when given. */
int32_t vfx_color_scan(const VPane *p, uint32_t *colors)
{
    const VWindow *w = p->window;
    int32_t cols = p->x1 - p->x0, rows = p->y1 - p->y0, W = w->x1 - w->x0 + 1, x, count = 0;
    const uint8_t *row = w->buffer + (uint32_t)(p->y0 * W + p->x0);
    memset(scratch + SCR_DIR, 0, 256);
    for (; rows >= 0; rows--, row += W)
        for (x = cols; x >= 0; x--) {
            uint8_t c = row[x];
            if (!scratch[SCR_DIR + c]) {
                scratch[SCR_DIR + c] |= 1;
                count++;
                if (colors)
                    *colors++ = c;
            }
        }
    return count;
}

/* Maximal-length Galois LFSR taps by register width, as the library has them (above 16 bits the upper half sits
   at bit 32 of the 64-bit register, as in the library). */
static const uint64_t lfsr_taps[33] = {
    0x0, 0x0, 0x3, 0x6, 0xc, 0x14, 0x30, 0x60, 0xb8, 0x110, 0x240, 0x500, 0xca0, 0x1b00, 0x3500, 0x6000, 0xb400,
    0x100002000ull, 0x200000400ull, 0x700002000ull, 0x900000000ull, 0x1400000000ull, 0x3000000000ull,
    0x4200000000ull, 0xd800000000ull, 0x12000000000ull, 0x38800000000ull, 0x72000000000ull, 0x90000000000ull,
    0x140000000000ull, 0x328000000000ull, 0x480000000000ull, 0xa30000000000ull};

/* Copies src to dst pixel by pixel in an LFSR's pseudo-random order, waiting for the vertical retrace after
   every (pixels / intervals) pixels. Both panes are used unclipped. */
void vfx_pixel_fade(const VPane *src, const VPane *dst, int32_t intervals)
{
    int32_t sw = src->x1 - src->x0 + 1, sh = src->y1 - src->y0 + 1;
    int32_t dw = dst->x1 - dst->x0 + 1, dh = dst->y1 - dst->y0 + 1;
    int32_t sW = src->window->x1 - src->window->x0 + 1, dW = dst->window->x1 - dst->window->x0 + 1;
    uint32_t h = (uint32_t)(sh < dh ? sh : dh), w = (uint32_t)(sw < dw ? sw : dw), total = w * h, per, left, t;
    uint32_t ybits = 0, bits, mask = 0, x = 0, y = 0;
    uint64_t state = 1, taps;
    const uint8_t *sb = src->window->buffer + (uint32_t)(src->y0 * sW + src->x0);
    uint8_t *db = dst->window->buffer + (uint32_t)(dst->y0 * dW + dst->x0);
    per = left = total / (uint32_t)intervals;
    t = h;
    do {
        ybits++;
        mask = mask << 1 | 1;
        t >>= 1;
    } while (t);
    bits = ybits;
    t = w;
    do {
        bits++;
        t >>= 1;
    } while (t);
    taps = bits <= 32 ? lfsr_taps[bits] : 0;
    for (;;) {
        db[y * (uint32_t)dW + x] = sb[y * (uint32_t)sW + x];
        if (--total == 0)
            return;
        if (--left == 0) {
            wait_vblank();
            left = per;
        }
        do {
            int out = (int)(state & 1);
            state >>= 1;
            if (out)
                state ^= taps;
            x = (uint32_t)(state >> ybits);
            y = (uint32_t)state & mask;
        } while (x >= w || y >= h);
    }
}

/* Fades the palette entries of the colors in the window (all of its pixels) to target (6-bit RGB triples) in
   steps spread over intervals vertical retraces: each channel moves by one in the right direction whenever its
   error accumulator passes the largest difference. The palette is read and written through vfx_driver. */
void vfx_window_fade(const VWindow *win, const uint8_t *target, int32_t intervals)
{
    int32_t n = (win->x1 - win->x0 + 1) * (win->y1 - win->y0 + 1), last = -1, i, ch;
    const uint8_t *px = win->buffer;
    uint8_t max = 0;
    uint32_t step, frac;
    memset(scratch + SCR_DIR, 0, 256);
    for (; n > 0; n--) {
        uint8_t c = *px++;
        if (!scratch[SCR_DIR + c]) {
            scratch[SCR_DIR + c] |= 1;
            scratch[SCR_LIST + (uint32_t)(last + 1)] = c;
            last++;
            if (vfx_driver.dac_read)
                vfx_driver.dac_read(c, scratch + SCR_CUR + 3 * c);
        }
    }
    for (i = last; i >= 0; i--) {
        uint32_t c3 = 3u * scratch[SCR_LIST + i];
        for (ch = 0; ch < 3; ch++) {
            uint8_t cur = scratch[SCR_CUR + c3 + ch], tg = target[c3 + ch], d;
            int8_t dir = -1;
            d = (uint8_t)(cur - tg);
            if ((int8_t)cur < (int8_t)tg) {
                dir = 1;
                d = (uint8_t)(0 - d);
            }
            scratch[SCR_DIR + c3 + ch] = (uint8_t)dir;
            scratch[SCR_DIFF + c3 + ch] = d;
            if ((int8_t)d > (int8_t)max)
                max = d;
        }
    }
    if (last > 0)
        memset(scratch + SCR_ACC, max >> 1, (size_t)last);
    if (!max)
        return;
    step = (uint32_t)(((uint64_t)(uint32_t)intervals << 16) / max);
    frac = 0x8000;
    for (n = max; n > 0; n--) {
        for (i = last; i >= 0; i--) {
            uint8_t c = scratch[SCR_LIST + i];
            uint32_t c3 = 3u * c;
            for (ch = 2; ch >= 0; ch--) {
                uint8_t acc = (uint8_t)(scratch[SCR_ACC + c3 + ch] + scratch[SCR_DIFF + c3 + ch]);
                if ((int8_t)acc >= (int8_t)max) {
                    acc = (uint8_t)(acc - max);
                    scratch[SCR_CUR + c3 + ch] = (uint8_t)(scratch[SCR_CUR + c3 + ch] + scratch[SCR_DIR + c3 + ch]);
                }
                scratch[SCR_ACC + c3 + ch] = acc;
            }
            if (vfx_driver.dac_write)
                vfx_driver.dac_write(c, scratch + SCR_CUR + c3);
        }
        frac += step;
        if ((int16_t)(frac >> 16) >= 1) {
            do {
                wait_vblank();
                frac -= 0x10000;
            } while (frac >> 16);
        }
    }
}
