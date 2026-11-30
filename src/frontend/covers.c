/* SPDX-License-Identifier: GPL-3.0-or-later */
/* covers.c: each game's title picture for the launcher's cards, read from the player's own game folder when the
   launcher runs (nothing of it is in the executable or the repository):

   EOB1  TITLE-V.CMP (a CPS picture inside EOBDATA1.PAK) with the colours of TITLE-V.COL;
   EOB2  MENU.CPS, which carries its colours, with the main menu's five lines written into its empty box as the
         game writes them (START.EXE's mainMenu and simpleMenu_setup: the 8x8 characters of the folder's FONT8.FNT
         at 80,108, a line every 8 pixels, colour 15 with the shadow of colour 12, the first line chosen in
         colour 6); without the font the box stays empty;
   EOB3  the main menu as the game draws it: EYE.RES's "Backdrop" (190), then "Menu shapes" (188) over it, in the
         colours of "Title palette" (334); the ordinals are those of the supported EYE.RES files (GOG's and the
         retail 1.1, whose bitmaps src/aesop/res16.c converts; detect.c checks their hashes), and a file that does
         not fit them gives no picture.

   A picture is 320x200 colour numbers and 256 colours of 6 bits each, as on the VGA. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../aesop/res16.h"
#include "ui.h"
#include "../automap/wwfile.h"
#include "../aesop/vfx.h"

#define NPIX (COVER_W * COVER_H)

static void to_argb(const uint8_t *idx, const uint8_t *dac, uint32_t *out)
{
    uint32_t pal[256];
    int i;
    for (i = 0; i < 256; i++) {
        uint32_t r = dac[3 * i] & 63, g = dac[3 * i + 1] & 63, b = dac[3 * i + 2] & 63;
        pal[i] = 0xFF000000u | (r << 2 | r >> 4) << 16 | (g << 2 | g >> 4) << 8 | (b << 2 | b >> 4);
    }
    for (i = 0; i < NPIX; i++)
        out[i] = pal[idx[i]];
}

/* s at x, y in colour c with a font of 8x8 characters: a u16 size, 128 u16 offsets of the characters' eight rows
   (the leftmost pixel in bit 7), the height and the width at 0x102 */
static void font8_text(uint8_t *idx, const uint8_t *font, uint32_t fsize, const char *s, int x, int y, uint8_t c)
{
    for (; *s; s++, x += 8) {
        uint32_t ch = (uint8_t)*s, off;
        int row, bit;
        if (ch > 127 || (off = (uint32_t)(font[2 + 2 * ch] | font[3 + 2 * ch] << 8)) + 8 > fsize)
            continue;
        for (row = 0; row < 8; row++)
            for (bit = 0; bit < 8; bit++)
                if ((font[off + row] & (0x80 >> bit)) && x + bit >= 0 && x + bit < COVER_W && y + row >= 0 &&
                    y + row < COVER_H)
                    idx[(y + row) * COVER_W + x + bit] = c;
    }
}

/* EOB2's main menu in the box of MENU.CPS */
static void eob2_menu(const char *dir, uint8_t *idx)
{
    static const char *const lines[5] = {"LOAD GAME IN PROGRESS", "START A NEW PARTY", "TRANSFER EOB I PARTY",
                                         "RUN INTRODUCTION", "EXIT TO DOS"};
    uint32_t fsize = 0;
    uint8_t *font = ww_read(dir, "FONT8.FNT", &fsize);
    int i;
    if (font && fsize >= 0x104 && font[0x102] == 8 && font[0x103] == 8)
        for (i = 0; i < 5; i++) {
            int x = 80, y = 108 + 8 * i;
            font8_text(idx, font, fsize, lines[i], x - 1, y, 12);       /* printShadedText */
            font8_text(idx, font, fsize, lines[i], x, y + 1, 12);
            font8_text(idx, font, fsize, lines[i], x - 1, y + 1, 12);
            font8_text(idx, font, fsize, lines[i], x, y, i ? 15 : 6);
        }
    free(font);
}

/* a CPS picture of the folder (or of EOB1's archives); its colours from the picture itself or from pal_name; over
   (or NULL) draws on the picture's colour numbers first */
static int cps_cover(const char *dir, const char *name, const char *pal_name,
                     void (*over)(const char *dir, uint8_t *idx), uint32_t *out)
{
    uint32_t size = 0, usize = 0, psize = 0;
    uint8_t *b = ww_read(dir, name, &size), *px = NULL, *pal = NULL;
    int ok = 0;
    if (b && size >= 10 && (px = ww_cps(b, size, &usize)) != NULL && usize >= NPIX) {
        uint32_t own = (uint32_t)(b[8] | b[9] << 8);
        if (over)
            over(dir, px);
        if (own >= 768 && 10 + own <= size) {
            to_argb(px, b + 10, out);
            ok = 1;
        } else if (pal_name && (pal = ww_read(dir, pal_name, &psize)) != NULL && psize >= 768) {
            to_argb(px, pal, out);
            ok = 1;
        }
    }
    free(pal);
    free(px);
    free(b);
    return ok;
}

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }

/* entry num of an AESOP resource file: directory blocks of 128 entries chained from the header's offset 24, each
   with its entries' flags at +4 and offsets at +132; an entry is a 12-byte header (its size at +8) and the data */
static const uint8_t *res_entry(const uint8_t *res, uint32_t len, uint32_t num, uint32_t *size)
{
    uint32_t next = len >= 36 ? le32(res + 24) : 0, base = 0, guard = 0;
    while (next && next + 644 <= len && guard++ < 4096) {
        if (num < base + 128) {
            uint32_t i = num - base, off = (res[next + 4 + i] & 1) ? 0 : le32(res + next + 132 + 4 * i);
            if (!off || off + 12 > len || (le32(res + off + 4) & 0x10000000u))
                return NULL;
            *size = le32(res + off + 8);
            return *size <= len - off - 12 ? res + off + 12 : NULL;
        }
        base += 128;
        next = le32(res + next);
    }
    return NULL;
}

/* a shape table of one 320x200 shape at 0,0 (src/aesop/vfx.c's format), whose rows end inside the entry */
static int full_screen_shape(const uint8_t *t, uint32_t size)
{
    uint32_t off;
    const uint8_t *s;
    if (!t || size < 16 + 24 || le32(t + 4) < 1 || (off = le32(t + 8)) > size - 24)
        return 0;
    s = t + off;
    return le32(s + 8) == 0 && le32(s + 12) == 0 && le32(s + 16) == COVER_W - 1 && le32(s + 20) == COVER_H - 1;
}

/* the rows of a shape, walked as vfx.c's draw does: 1 when all COVER_H rows end inside the entry */
static int rows_inside(const uint8_t *t, uint32_t size)
{
    const uint8_t *s = t + le32(t + 8) + 24, *end = t + size;
    int row;
    for (row = 0; row < COVER_H; row++)
        for (;;) {
            uint8_t b;
            if (s >= end)
                return 0;
            b = *s++;
            if (b == 0)
                break;
            s += (b == 1 || !(b & 1)) ? 1 : b >> 1;
        }
    return s <= end;
}

static int eob3_cover(const char *dir, uint32_t *out)
{
    static uint8_t idx[NPIX];
    char path[1100];
    FILE *f;
    long n;
    uint8_t *res = NULL;
    uint32_t len, bs = 0, ms = 0, ps = 0;
    const uint8_t *back, *menu, *pal;
    uint8_t *conv_back = NULL, *conv_menu = NULL;
    int ok = 0;
    snprintf(path, sizeof path, "%s/EYE.RES", dir);
    if (!(f = fopen(path, "rb")))
        return 0;
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    if (n > 36 && n < (64L << 20) && (res = (uint8_t *)malloc((size_t)n)) != NULL &&
        fread(res, 1, (size_t)n, f) == (size_t)n) {
        len = (uint32_t)n;
        back = res_entry(res, len, 190, &bs);
        menu = res_entry(res, len, 188, &ms);
        pal = res_entry(res, len, 334, &ps);
        /* the retail AESOP/16 file keeps them in GIL's form (src/aesop/res16.c) */
        if (res16_is_gil_bitmap(back, bs) && (conv_back = res16_bitmap(back, bs, &bs)) != NULL)
            back = conv_back;
        if (res16_is_gil_bitmap(menu, ms) && (conv_menu = res16_bitmap(menu, ms, &ms)) != NULL)
            menu = conv_menu;
        if (full_screen_shape(back, bs) && rows_inside(back, bs) && full_screen_shape(menu, ms) &&
            rows_inside(menu, ms) && pal && ps >= 4) {
            uint32_t count = (uint32_t)(pal[0] | pal[1] << 8), rgb = (uint32_t)(pal[2] | pal[3] << 8);
            if (count == 256 && rgb <= ps && ps - rgb >= 768) {
                VWindow w;
                VPane p;
                w.buffer = idx;
                w.x0 = w.y0 = 0;
                w.x1 = COVER_W - 1;
                w.y1 = COVER_H - 1;
                p.window = &w;
                p.x0 = p.y0 = 0;
                p.x1 = COVER_W - 1;
                p.y1 = COVER_H - 1;
                memset(idx, 0, sizeof idx);
                vfx_shape_draw(&p, back, 0, 0, 0);
                vfx_shape_draw(&p, menu, 0, 0, 0);
                to_argb(idx, pal + rgb, out);
                ok = 1;
            }
        }
    }
    free(conv_back);
    free(conv_menu);
    free(res);
    fclose(f);
    return ok;
}

int cover_load(int game, const char *dir, uint32_t out[COVER_W * COVER_H])
{
    if (!dir || !dir[0])
        return 0;
    switch (game) {
    case 0: return cps_cover(dir, "TITLE-V.CMP", "TITLE-V.COL", NULL, out);
    case 1: return cps_cover(dir, "MENU.CPS", NULL, eob2_menu, out);
    case 2: return eob3_cover(dir, out);
    default: return 0;
    }
}
