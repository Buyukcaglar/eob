/* SPDX-License-Identifier: GPL-3.0-or-later */
/* test_phase8.c: the host's Phase 8 pieces without a window or a game (docs/9c-phase8.md E3, E4, E7), built and run
   by tests/unit/test_frontend.py. eob.ini's rows read by src/frontend/settings.c; the player's keys
   (src/platform/host/keymap.c); the picture's scaling and filters (present.c) drawn by SDL's software renderer into a
   surface of the window's size; the flash limit of no_flash. Prints one line per check and exits 1 if one fails.

   Usage: test_phase8 DIR    (a scratch folder: its eob.ini is written here) */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "frontend.h"
#include "present.h"
#include "keymap.h"

static int failed;

static void check(int ok, const char *what)
{
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok)
        failed = 1;
}

/* the 320x200 test picture: a 1-pixel checkerboard of white and black, so scaling and filters show in the pixels */
static SDL_Texture *picture(SDL_Renderer *ren)
{
    static uint32_t px[320 * 200];
    SDL_Texture *t = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, 320, 200);
    int x, y;
    for (y = 0; y < 200; y++)
        for (x = 0; x < 320; x++)
            px[y * 320 + x] = (x + y) & 1 ? 0xFFFFFFFFu : 0xFF000000u;
    SDL_UpdateTexture(t, NULL, px, 320 * 4);
    return t;
}

/* the picture's bounding box in the surface (the pixels that are not the black border, which the checkerboard's
   white pixels mark), and the share of grey pixels (neither black nor white: smoothing) and of the rows inside the
   box without a full white pixel (scanlines: their 96/255 black over the picture's lines) */
typedef struct { int x0, y0, x1, y1; double grey, dark_rows; } Shot;

static Shot draw(int w, int h, const char *mode, const char *filter)
{
    SDL_Surface *s = SDL_CreateSurface(w, h, SDL_PIXELFORMAT_XRGB8888);
    SDL_Renderer *ren = SDL_CreateSoftwareRenderer(s);
    SDL_Texture *tex = picture(ren);
    SDL_FRect dst;
    Shot r = {w, h, -1, -1, 0, 0};
    long grey = 0, n = 0, dark = 0, rows = 0;
    int x, y;
    present_set(mode, filter);
    present_layout(ren, tex, 320, 200, 0, &dst);
    SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
    SDL_RenderClear(ren);
    present_picture(ren, tex, &dst, 200);
    SDL_RenderPresent(ren);
    for (y = 0; y < h; y++)
        for (x = 0; x < w; x++) {
            uint32_t p = ((uint32_t *)((uint8_t *)s->pixels + y * s->pitch))[x] & 0xFFFFFF;
            if (p) {
                if (x < r.x0) r.x0 = x;
                if (y < r.y0) r.y0 = y;
                if (x > r.x1) r.x1 = x;
                if (y > r.y1) r.y1 = y;
            }
        }
    for (y = r.y0; y <= r.y1; y++) {
        long bright = 0;
        for (x = r.x0; x <= r.x1; x++) {
            uint32_t p = ((uint32_t *)((uint8_t *)s->pixels + y * s->pitch))[x] & 0xFF;
            if (p != 0 && p != 0xFF)
                grey++;
            if (p == 0xFF)
                bright++;
            n++;
        }
        rows++;
        if (bright == 0)
            dark++;
    }
    r.grey = n ? (double)grey / n : 0;
    r.dark_rows = rows ? (double)dark / rows : 0;
    SDL_DestroyTexture(tex);
    SDL_DestroyRenderer(ren);
    SDL_DestroySurface(s);
    return r;
}

static void presentation(void)
{
    Shot s;
    char what[160];
    /* a 1000x700 window: fit and integer leave borders, aspect is 4:3, fill takes it all */
    s = draw(1000, 700, "fit", "sharp");
    snprintf(what, sizeof what, "E3 fit: square pixels, letterboxed (%d,%d)-(%d,%d)", s.x0, s.y0, s.x1, s.y1);
    check(s.x0 == 0 && s.x1 == 999 && s.y1 - s.y0 + 1 == 625 && s.grey < 0.01, what);
    s = draw(1000, 700, "integer", "sharp");
    snprintf(what, sizeof what, "E3 integer: 3x, 960x600 centred (%d,%d)-(%d,%d)", s.x0, s.y0, s.x1, s.y1);
    check(s.x1 - s.x0 + 1 == 960 && s.y1 - s.y0 + 1 == 600 && s.x0 == 20 && s.y0 == 50, what);
    s = draw(1000, 700, "aspect", "sharp");
    snprintf(what, sizeof what, "E3 aspect: 4:3 (%d,%d)-(%d,%d)", s.x0, s.y0, s.x1, s.y1);
    check(abs((s.x1 - s.x0 + 1) * 3 - (s.y1 - s.y0 + 1) * 4) <= 8 && s.y0 == 0 && s.y1 == 699, what);
    s = draw(1000, 700, "fill", "sharp");
    snprintf(what, sizeof what, "E3 fill: the whole window (%d,%d)-(%d,%d)", s.x0, s.y0, s.x1, s.y1);
    check(s.x0 == 0 && s.y0 == 0 && s.x1 == 999 && s.y1 == 699, what);
    s = draw(960, 600, "integer", "smooth");
    snprintf(what, sizeof what, "E3 smooth: blended pixels (%.0f%% grey)", s.grey * 100);
    check(s.grey > 0.2, what);
    s = draw(960, 600, "integer", "sharp");
    snprintf(what, sizeof what, "E3 sharp: no blended pixels (%.2f%% grey)", s.grey * 100);
    check(s.grey < 0.01, what);
    s = draw(960, 600, "integer", "scanlines");
    snprintf(what, sizeof what, "E3 scanlines: dark rows between the lines (%.0f%%)", s.dark_rows * 100);
    check(s.dark_rows > 0.25 && s.dark_rows < 0.6, what);
}

static void keys_and_settings(const char *dir)
{
    char path[1100];
    FILE *f;
    Settings st;
    GameSettings *g;
    snprintf(path, sizeof path, "%s/eob.ini", dir);
    f = fopen(path, "w");
    if (!f) {
        check(0, "eob.ini written");
        return;
    }
    fprintf(f, "[eob1]\nkey.W=Up\nkey.F5=quicksave\nspeed=150\nno_flash=1\nhigh_contrast=1\n"
               "scale_mode=aspect\nfilter=scanlines\n[eob2]\nspeed=500\n");
    fclose(f);
    settings_load(&st, dir);
    g = settings_game(&st, "eob1");
    check(g && g->speed == 150 && g->no_flash && g->high_contrast, "E7 speed=150, no_flash, high_contrast read");
    check(g && !strcmp(g->scale_mode, "aspect") && !strcmp(g->filter, "scanlines"), "E3 scale_mode, filter read");
    check(settings_game(&st, "eob2")->speed == 100, "E7 speed out of 50-200: 100");
    keymap_init(g);
    check(keymap_apply(SDL_SCANCODE_W) == SDL_SCANCODE_UP, "E4 key.W=Up: W is the game's Up");
    check(keymap_apply(SDL_SCANCODE_F5) == KEYMAP_QUICKSAVE, "E4 key.F5=quicksave: F5 quick-saves");
    check(keymap_apply(SDL_SCANCODE_F12) == SDL_SCANCODE_F12, "E4 F12 is a key again when another quick-saves");
    check(keymap_apply(SDL_SCANCODE_A) == SDL_SCANCODE_A, "E4 other keys unchanged");
    keymap_init(settings_game(&st, "eob2"));
    check(keymap_apply(SDL_SCANCODE_F12) == KEYMAP_QUICKSAVE, "E5 F12 quick-saves by default");
    settings_set_key(g, "w", "");                /* the launcher's clear: names compare without case */
    keymap_init(g);
    check(g->nkeys == 1 && keymap_apply(SDL_SCANCODE_W) == SDL_SCANCODE_W, "E4 a key's row removed (launcher)");
}

static void flash(void)
{
    uint32_t pal[256];
    int i;
    present_set_flash(1);
    for (i = 0; i < 256; i++)
        pal[i] = 0xFF101010u;
    present_palette(pal);
    for (i = 0; i < 256; i++)
        pal[i] = 0xFFFFFFFFu;                   /* a flash: everything white at once */
    present_palette(pal);
    check(pal[0] == 0xFF282828u, "E7 no_flash: a flash rises by 24 a frame");
    for (i = 0; i < 256; i++)
        pal[i] = 0xFF000000u;
    present_palette(pal);
    check(pal[0] == 0xFF000000u, "E7 no_flash: darkening is free");
    present_set_flash(0);
    for (i = 0; i < 256; i++)
        pal[i] = 0xFFFFFFFFu;
    present_palette(pal);
    check(pal[0] == 0xFFFFFFFFu, "E7 off: the palette as the game sets it");
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: test_phase8 DIR\n");
        return 2;
    }
    presentation();
    keys_and_settings(argv[1]);
    flash();
    return failed;
}
