/* SPDX-License-Identifier: GPL-3.0-or-later */
/* draw.c: rectangles, lines, triangles and discs into an ARGB frame, and a PNG writer (stored deflate blocks: no
   compression library needed). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "draw.h"

void dr_fill(AmFrame *f, int x, int y, int w, int h, uint32_t c)
{
    int i, j;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > f->w) w = f->w - x;
    if (y + h > f->h) h = f->h - y;
    if (w <= 0 || h <= 0) return;
    for (j = 0; j < h; j++) {
        uint32_t *row = f->px + (size_t)(y + j) * f->pitch + x;
        for (i = 0; i < w; i++)
            row[i] = c;
    }
}

static uint32_t mix(uint32_t a, uint32_t b, int alpha)
{
    uint32_t r = ((a >> 16 & 255) * (255 - alpha) + (b >> 16 & 255) * alpha) / 255;
    uint32_t g = ((a >> 8 & 255) * (255 - alpha) + (b >> 8 & 255) * alpha) / 255;
    uint32_t bl = ((a & 255) * (255 - alpha) + (b & 255) * alpha) / 255;
    return 0xFF000000u | r << 16 | g << 8 | bl;
}

void dr_blend(AmFrame *f, int x, int y, int w, int h, uint32_t c, int alpha)
{
    int i, j;
    if (x < 0) { w += x; x = 0; }
    if (y < 0) { h += y; y = 0; }
    if (x + w > f->w) w = f->w - x;
    if (y + h > f->h) h = f->h - y;
    if (w <= 0 || h <= 0) return;
    for (j = 0; j < h; j++) {
        uint32_t *row = f->px + (size_t)(y + j) * f->pitch + x;
        for (i = 0; i < w; i++)
            row[i] = mix(row[i], c, alpha);
    }
}

void dr_frame(AmFrame *f, int x, int y, int w, int h, int t, uint32_t c)
{
    dr_fill(f, x, y, w, t, c);
    dr_fill(f, x, y + h - t, w, t, c);
    dr_fill(f, x, y, t, h, c);
    dr_fill(f, x + w - t, y, t, h, c);
}

static void plot(AmFrame *f, int x, int y, uint32_t c)
{
    if (x >= 0 && y >= 0 && x < f->w && y < f->h)
        f->px[(size_t)y * f->pitch + x] = c;
}

void dr_line(AmFrame *f, int x0, int y0, int x1, int y1, uint32_t c)
{
    int dx = abs(x1 - x0), sx = x0 < x1 ? 1 : -1, dy = -abs(y1 - y0), sy = y0 < y1 ? 1 : -1, e = dx + dy;
    for (;;) {
        int e2;
        plot(f, x0, y0, c);
        if (x0 == x1 && y0 == y1)
            break;
        e2 = 2 * e;
        if (e2 >= dy) { e += dy; x0 += sx; }
        if (e2 <= dx) { e += dx; y0 += sy; }
    }
}

void dr_triangle(AmFrame *f, int x0, int y0, int x1, int y1, int x2, int y2, uint32_t c)
{
    int minx = x0, maxx = x0, miny = y0, maxy = y0, x, y;
    long area = (long)(x1 - x0) * (y2 - y0) - (long)(x2 - x0) * (y1 - y0);
    if (x1 < minx) minx = x1; if (x2 < minx) minx = x2;
    if (x1 > maxx) maxx = x1; if (x2 > maxx) maxx = x2;
    if (y1 < miny) miny = y1; if (y2 < miny) miny = y2;
    if (y1 > maxy) maxy = y1; if (y2 > maxy) maxy = y2;
    if (!area)
        return;
    if (minx < 0) minx = 0; if (maxx >= f->w) maxx = f->w - 1;
    if (miny < 0) miny = 0; if (maxy >= f->h) maxy = f->h - 1;
    for (y = miny; y <= maxy; y++)
        for (x = minx; x <= maxx; x++) {
            long w0 = (long)(x1 - x0) * (y - y0) - (long)(y1 - y0) * (x - x0);
            long w1 = (long)(x2 - x1) * (y - y1) - (long)(y2 - y1) * (x - x1);
            long w2 = (long)(x0 - x2) * (y - y2) - (long)(y0 - y2) * (x - x2);
            if ((w0 >= 0 && w1 >= 0 && w2 >= 0) || (w0 <= 0 && w1 <= 0 && w2 <= 0))
                plot(f, x, y, c);
        }
}

void dr_disc(AmFrame *f, int cx, int cy, int r, uint32_t c)
{
    int x, y;
    for (y = -r; y <= r; y++)
        for (x = -r; x <= r; x++)
            if (x * x + y * y <= r * r + r)
                plot(f, cx + x, cy + y, c);
}

/* ---- PNG ---------------------------------------------------------------------------------------------------- */
static uint32_t crc_table[256];

static uint32_t crc(uint32_t c, const uint8_t *b, size_t n)
{
    size_t i;
    if (!crc_table[1]) {
        uint32_t k, v;
        for (k = 0; k < 256; k++) {
            int j;
            for (v = k, j = 0; j < 8; j++)
                v = v & 1 ? 0xEDB88320u ^ v >> 1 : v >> 1;
            crc_table[k] = v;
        }
    }
    for (i = 0; i < n; i++)
        c = crc_table[(c ^ b[i]) & 255] ^ c >> 8;
    return c;
}

static void be32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16); p[2] = (uint8_t)(v >> 8); p[3] = (uint8_t)v;
}

static int chunk(FILE *f, const char *type, const uint8_t *data, uint32_t n)
{
    uint8_t h[8], t[4];
    uint32_t c;
    be32(h, n);
    memcpy(h + 4, type, 4);
    c = crc(0xFFFFFFFFu, h + 4, 4);
    c = crc(c, data, n) ^ 0xFFFFFFFFu;
    be32(t, c);
    return fwrite(h, 1, 8, f) == 8 && (!n || fwrite(data, 1, n, f) == n) && fwrite(t, 1, 4, f) == 4;
}

int dr_write_png(const char *path, const uint32_t *px, int w, int h, int pitch)
{
    static const uint8_t sig[8] = { 0x89, 'P', 'N', 'G', 13, 10, 26, 10 };
    uint8_t ihdr[13];
    size_t raw_n = (size_t)h * (1 + 3 * (size_t)w), nblocks = (raw_n + 65534) / 65535, zn, i, p = 0;
    uint8_t *raw = (uint8_t *)malloc(raw_n), *z;
    uint32_t a = 1, b = 0;
    FILE *f;
    int y, x, ok;
    if (!raw)
        return -1;
    for (y = 0; y < h; y++) {
        raw[p++] = 0;
        for (x = 0; x < w; x++) {
            uint32_t c = px[(size_t)y * pitch + x];
            raw[p++] = (uint8_t)(c >> 16);
            raw[p++] = (uint8_t)(c >> 8);
            raw[p++] = (uint8_t)c;
        }
    }
    zn = 2 + raw_n + 5 * (nblocks ? nblocks : 1) + 4;
    if (!(z = (uint8_t *)malloc(zn))) {
        free(raw);
        return -1;
    }
    p = 0;
    z[p++] = 0x78;
    z[p++] = 0x01;
    for (i = 0; i < raw_n || (!raw_n && !i); i += 65535) {
        size_t n = raw_n - i > 65535 ? 65535 : raw_n - i;
        z[p++] = (uint8_t)(i + n >= raw_n);
        z[p++] = (uint8_t)n;
        z[p++] = (uint8_t)(n >> 8);
        z[p++] = (uint8_t)~n;
        z[p++] = (uint8_t)(~n >> 8);
        memcpy(z + p, raw + i, n);
        p += n;
        if (!raw_n)
            break;
    }
    for (i = 0; i < raw_n; i++) {
        a = (a + raw[i]) % 65521;
        b = (b + a) % 65521;
    }
    be32(z + p, b << 16 | a);
    p += 4;
    be32(ihdr, (uint32_t)w);
    be32(ihdr + 4, (uint32_t)h);
    ihdr[8] = 8;                                /* 8 bits, RGB, deflate, no filter, no interlace */
    ihdr[9] = 2;
    ihdr[10] = ihdr[11] = ihdr[12] = 0;
    f = fopen(path, "wb");
    ok = f && fwrite(sig, 1, 8, f) == 8 && chunk(f, "IHDR", ihdr, 13) && chunk(f, "IDAT", z, (uint32_t)p) &&
         chunk(f, "IEND", NULL, 0);
    if (f && fclose(f))
        ok = 0;
    free(raw);
    free(z);
    return ok ? 0 : -1;
}
