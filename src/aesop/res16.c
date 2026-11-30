/* SPDX-License-Identifier: GPL-3.0-or-later */
/* res16.c: the retail AESOP/16 EYE.RES as the AESOP/32 runtime reads it (docs/10-aesop.md section 4.3a).

   Retail EOB3 1.1 (the 1995 compilation CD, docs/01-sources-and-versions.md section 7) keeps its pictures and
   fonts in GIL's formats; GOG's file is the same data converted by the community tool DAESOP 0.85 (public domain,
   _references/aesop/DAESOP_0_85.zip), which the AESOP/32 runtime and this port read. The two converters below write
   what DAESOP writes: checked byte for byte against all 312 bitmaps and 3 fonts of GOG's file. res_open (vm.c) then
   serves the converted copies, DAESOP's four-byte change to the "menu" class (a 16-bit pointer test), and GOG's
   one-byte change to "camp" (the manual's word always passes, docs/10-aesop.md section 4.3), so that a retail file
   plays as GOG's does. A file already converted is left as it is: each step needs the original bytes.

   GIL bitmap: u32 size (= the resource's), u16 shapes, u32 offset per shape; a shape: u16 width, u16 height, then
   rows: u8 y (0xFF ends the shape), then segments {u8 x, u8 last (0x80 on a row's last), u8 width, u8 bytes} of
   packets (bit 0: 0 = copy (n>>1)+1 bytes, 1 = fill (n>>1)+1 pixels with the next byte).
   VFX shape: "1.10", u32 shapes, {u32 offset, u32 colors (0)} per shape; a shape: u16 bounds y, x (height-1,
   width-1), u16 origin y, x (0), i32 xmin, ymin, xmax, ymax, then tokens: 0 ends a row, 1 n skips n pixels,
   n*2 v a run of n pixels v, n*2+1 and n bytes a string (n at most 127; DAESOP splits longer ones into 63s, and
   skips over 255 into 127s).
   GIL font: u16 characters, u16 height, 4 zero bytes, 256 bytes, then at 0x108 a u16 offset per character to
   {u16 columns, columns*height bytes}. VFX font: "2.\0\0", u32 characters, height, background (0), u32 offset per
   character to {u32 columns, the same bytes}. */
#include "res16.h"

#include <stdlib.h>
#include <string.h>

static uint32_t rd16(const uint8_t *p) { return (uint32_t)(p[0] | p[1] << 8); }
static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

typedef struct { uint8_t *b; uint32_t n, cap; int bad; } Buf;

static void put(Buf *o, const uint8_t *p, uint32_t n)
{
    if (o->bad)
        return;
    if (o->n + n > o->cap) {
        uint32_t cap = o->cap ? o->cap : 4096;
        uint8_t *b;
        while (cap < o->n + n)
            cap *= 2;
        if (!(b = (uint8_t *)realloc(o->b, cap))) {
            o->bad = 1;
            return;
        }
        o->b = b;
        o->cap = cap;
    }
    if (p)
        memcpy(o->b + o->n, p, n);
    else
        memset(o->b + o->n, 0, n);
    o->n += n;
}

static void put8(Buf *o, uint32_t v) { uint8_t b = (uint8_t)v; put(o, &b, 1); }
static void put16(Buf *o, uint32_t v) { uint8_t b[2] = {(uint8_t)v, (uint8_t)(v >> 8)}; put(o, b, 2); }
static void put32(Buf *o, uint32_t v)
{
    uint8_t b[4] = {(uint8_t)v, (uint8_t)(v >> 8), (uint8_t)(v >> 16), (uint8_t)(v >> 24)};
    put(o, b, 4);
}
static void set32(Buf *o, uint32_t at, uint32_t v)
{
    if (!o->bad && at + 4 <= o->n) {
        o->b[at] = (uint8_t)v;
        o->b[at + 1] = (uint8_t)(v >> 8);
        o->b[at + 2] = (uint8_t)(v >> 16);
        o->b[at + 3] = (uint8_t)(v >> 24);
    }
}

int res16_is_gil_bitmap(const uint8_t *d, uint32_t n)
{
    return d && n >= 6 && rd32(d) == n && memcmp(d, "1.10", 4) != 0;
}

/* the empty rows up to y, then a skip to x on it */
static void skip_to(Buf *o, uint32_t *fx, uint32_t *fy, uint32_t x, uint32_t y)
{
    uint32_t k;
    while (*fy < y) {
        put8(o, 0);
        *fx = 0;
        (*fy)++;
    }
    if (x <= *fx)
        return;
    k = x - *fx;
    while (k > 255) {
        put8(o, 1);
        put8(o, 127);
        *fx += 127;
        k -= 127;
    }
    put8(o, 1);
    put8(o, k);
    *fx += k;
}

uint8_t *res16_bitmap(const uint8_t *d, uint32_t n, uint32_t *out_n)
{
    Buf o = {0};
    uint32_t shapes, s;
    if (!res16_is_gil_bitmap(d, n) || 6 + 4 * (shapes = rd16(d + 4)) > n)
        return NULL;
    put(&o, (const uint8_t *)"1.10", 4);
    put32(&o, shapes);
    put(&o, NULL, 8 * shapes);
    for (s = 0; s < shapes; s++) {
        uint32_t pos = rd32(d + 6 + 4 * s), w, h, fx = 0, fy = 0;
        set32(&o, 8 + 8 * s, o.n);
        if (pos + 4 > n)
            goto fail;
        w = rd16(d + pos);
        h = rd16(d + pos + 2);
        if (!w || !h)
            goto fail;
        pos += 4;
        put16(&o, h - 1);
        put16(&o, w - 1);
        put16(&o, 0);
        put16(&o, 0);
        put32(&o, 0);
        put32(&o, 0);
        put32(&o, w - 1);
        put32(&o, h - 1);
        for (;;) {
            uint32_t y;
            if (pos >= n)
                goto fail;
            if ((y = d[pos]) == 0xFF) {
                skip_to(&o, &fx, &fy, 0, h);
                break;
            }
            if (y >= h || y < fy)
                goto fail;
            pos++;
            for (;;) {
                uint32_t x, last;
                int32_t width;
                if (pos + 4 > n)
                    goto fail;
                x = d[pos];
                last = d[pos + 1];
                width = d[pos + 2];
                pos += 4;
                while (width > 0) {
                    uint32_t mode, amount;
                    if (pos >= n)
                        goto fail;
                    mode = d[pos] & 1;
                    amount = (d[pos] >> 1) + 1u;
                    pos++;
                    skip_to(&o, &fx, &fy, x, y);
                    if (mode == 0) {           /* copy: strings of at most 127 */
                        uint32_t a = amount, q = pos;
                        if (pos + amount > n)
                            goto fail;
                        while (a > 127) {
                            put8(&o, 2 * 63 + 1);
                            put(&o, d + q, 63);
                            q += 63;
                            a -= 63;
                        }
                        put8(&o, 2 * a + 1);
                        put(&o, d + q, a);
                        pos += amount;
                    } else {                    /* fill: runs of at most 127 */
                        uint32_t a = amount, v;
                        if (pos >= n)
                            goto fail;
                        v = d[pos++];
                        while (a > 127) {
                            put8(&o, 2 * 63);
                            put8(&o, v);
                            a -= 63;
                        }
                        put8(&o, 2 * a);
                        put8(&o, v);
                    }
                    fx += amount;
                    x += amount;
                    width -= (int32_t)amount;
                }
                if (width != 0)
                    goto fail;
                if (last == 0x80)
                    break;
            }
        }
    }
    if (o.bad)
        goto fail;
    *out_n = o.n;
    return o.b;
fail:
    free(o.b);
    return NULL;
}

int res16_is_gil_font(const uint8_t *d, uint32_t n)
{
    return d && n >= 0x108 && memcmp(d, "2.", 2) != 0 && !d[4] && !d[5] && !d[6] && !d[7] && rd16(d) &&
           rd16(d) <= 256 && rd16(d + 2) && rd16(d + 2) <= 50 && 0x108 + 2 * rd16(d) <= n;
}

uint8_t *res16_font(const uint8_t *d, uint32_t n, uint32_t *out_n)
{
    Buf o = {0};
    uint32_t count, height, c;
    if (!res16_is_gil_font(d, n))
        return NULL;
    count = rd16(d);
    height = rd16(d + 2);
    put(&o, (const uint8_t *)"2.\0\0", 4);
    put32(&o, count);
    put32(&o, height);
    put32(&o, 0);
    put(&o, NULL, 4 * count);
    for (c = 0; c < count; c++) {
        uint32_t at = rd16(d + 0x108 + 2 * c), cols;
        if (at + 2 > n || at + 2 + (cols = rd16(d + at)) * height > n) {
            free(o.b);
            return NULL;
        }
        set32(&o, 16 + 4 * c, o.n);
        put32(&o, cols);
        put(&o, d + at + 2, cols * height);
    }
    if (o.bad) {
        free(o.b);
        return NULL;
    }
    *out_n = o.n;
    return o.b;
}

/* ---- the dictionaries of the file's bytes --------------------------------------------------------------- */
int res16_dict_each(const uint8_t *d, uint32_t n, int (*fn)(const char *tag, const char *def, void *ctx), void *ctx)
{
    uint32_t hsize, i;
    if (!d || n < 2)
        return 0;
    hsize = rd16(d);
    if (2 + 4 * hsize > n)
        return 0;
    for (i = 0; i < hsize; i++) {
        uint32_t p = rd32(d + 2 + 4 * i);
        if (!p)
            continue;
        while (p + 2 <= n) {
            uint32_t tl = rd16(d + p), dl;
            const char *tag, *def;
            p += 2;
            if (!tl || p + tl + 2 > n)
                break;
            tag = (const char *)d + p;
            p += tl;
            dl = rd16(d + p);
            p += 2;
            if (p + dl > n)
                break;
            def = dl ? (const char *)d + p : "";
            p += dl;
            if (memchr(tag, 0, tl) && (!dl || memchr(def, 0, dl)) && fn(tag, def, ctx))
                return 1;
        }
    }
    return 0;
}
