/* SPDX-License-Identifier: GPL-3.0-or-later */
/* AESOP's graphics and text natives (GRAPHICS and GIL2VFX of the runtime, docs/99-phase5.md §4.5) on the VFX
   primitives of vfx.c, re-implemented from the runtime's observed behaviour (docs/10-aesop.md §1.1): windows and
   subwindows (panes), bitmaps, palettes with their fade and color-map tables, fades, text windows with word wrap
   and justification. Coordinates the game passes are window coordinates; the panes clip. */
#include "aesop.h"
#include "graphics.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

uint8_t gfx_screen[GFX_W * GFX_H];
uint8_t gfx_dac[768];
VWindow gfx_windows[GFX_WINDOWS];
VPane   gfx_panes[GFX_PANES];
int     gfx_active;
void  (*gfx_vblank)(void);

extern void (*release_owned_windows)(int32_t index);
static uint8_t *bitmap_buffer;               /* shape_transform's work buffer */
static int32_t window_owner[256];

/* ---- the display driver ------------------------------------------------------------------------------------ */
static void dac_read(int32_t c, uint8_t rgb[3]) { memcpy(rgb, gfx_dac + 3 * (c & 0xFF), 3); }
static void dac_write(int32_t c, const uint8_t rgb[3]) { memcpy(gfx_dac + 3 * (c & 0xFF), rgb, 3); }
static void vblank(void) { if (gfx_vblank) gfx_vblank(); }

static void driver_init(void)
{
    if (!vfx_driver.dac_read)
        vfx_driver.dac_read = dac_read;
    if (!vfx_driver.dac_write)
        vfx_driver.dac_write = dac_write;
    if (!vfx_driver.wait_vblank)
        vfx_driver.wait_vblank = vblank;
}

static void copy_rect(const VWindow *w, int32_t x0, int32_t y0, int32_t x1, int32_t y1, int to_screen)
{
    int32_t ww = w->x1 - w->x0 + 1, y, cw;
    if (!w->buffer || w->buffer == gfx_screen)
        return;                              /* window 0 is the screen itself */
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 >= GFX_W) x1 = GFX_W - 1;
    if (y1 >= GFX_H) y1 = GFX_H - 1;
    cw = x1 - x0 + 1;
    if (cw > ww)
        cw = ww;
    for (y = y0; y <= y1 && y - y0 <= w->y1 - w->y0 && cw > 0; y++) {
        uint8_t *s = gfx_screen + y * GFX_W + x0, *b = w->buffer + (y - y0) * ww;
        if (to_screen)
            memmove(s, b, (size_t)cw);
        else
            memmove(b, s, (size_t)cw);
    }
}

void gfx_window_read(const VWindow *w, int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    copy_rect(w, x0, y0, x1, y1, 0);
}

void gfx_window_refresh(const VWindow *w, int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    copy_rect(w, x0, y0, x1, y1, 1);
}

/* ---- resources ---------------------------------------------------------------------------------------------- */
static const uint8_t *res_bytes(uint32_t num)
{
    HRES h = res_handle(num);
    if (!h)
        aesop_fatal("graphics: resource %u not found", num);
    return (const uint8_t *)vm_ptr(h_addr(h), h_size(h));
}

/* ---- palettes: per region the first DAC color, the colors, and the fade and color-map tables ------------------ */
static const uint16_t first_color[5] = {0, 176, 192, 224, 176};
static const uint16_t num_colors[5] = {256, 16, 32, 32, 80};

/* The tables live where the runtime keeps them (draw_bitmap's lookaside is read 256 bytes from table - first color,
   so neighbouring tables show through for colors outside the region): one byte image of that memory. */
#define TAB_BASE 0x22bfd0u
#define TAB_END  0x22d360u
#define GRY_BASE 0x22f860u                    /* M1_gry, followed by window_owner[] */
static uint8_t tab[TAB_END - TAB_BASE];
static uint8_t m1_gry[32];
static uint8_t sums_blu[11], sums_red[9], sums_grn[11], sums_gry[9], sums_brn[7];
static const uint32_t fade_tables[5][16] = {
    {0x22c860, 0x22c960, 0x22ca60, 0x22cb60, 0x22cc60, 0x22cd60, 0x22ce60, 0x22cf60, 0x22d060, 0x22d160, 0x22d260,
     0x22bfd0, 0x22c250, 0x22c110, 0x22c390, 0},
    {0x22c7b0, 0x22c7c0, 0x22c7d0, 0x22c7e0, 0x22c7f0, 0x22c800, 0x22c810, 0x22c820, 0x22c830, 0x22c840, 0x22c850},
    {0x22c650, 0x22c670, 0x22c690, 0x22c6b0, 0x22c6d0, 0x22c6f0, 0x22c710, 0x22c730, 0x22c750, 0x22c770, 0x22c790,
     0x22f860, 0x22c4d0, 0x22c370, 0x22c0f0, 0x22c230},
    {0x22c4f0, 0x22c510, 0x22c530, 0x22c550, 0x22c570, 0x22c590, 0x22c5b0, 0x22c5d0, 0x22c5f0, 0x22c610, 0x22c630,
     0x22c490, 0x22c4b0, 0x22c350, 0x22c0d0, 0x22c210},
    {0},
};
#define F_BLU 0x22bfd0u
#define F_GRN 0x22c250u
#define F_RED 0x22c110u
#define F_GRY 0x22c390u
#define M1_BRN 0x22c230u
#define M2_BRN 0x22c210u
#define M2_GRY 0x22c490u
#define M1_GRN 0x22c370u
#define M2_GRN 0x22c350u
#define M1_BLU 0x22c0f0u
#define M2_BLU 0x22c0d0u
#define M1_WHT 0x22c4d0u
#define M2_WHT 0x22c4b0u

static uint8_t tab_byte(uint32_t a)
{
    if (a >= TAB_BASE && a < TAB_END)
        return tab[a - TAB_BASE];
    if (a >= GRY_BASE && a < GRY_BASE + 32)
        return m1_gry[a - GRY_BASE];
    if (a >= GRY_BASE + 32 && a < GRY_BASE + 32 + sizeof window_owner) {
        uint32_t o = a - GRY_BASE - 32;
        return (uint8_t)((uint32_t)window_owner[o / 4] >> (8 * (o % 4)));
    }
    return 0;
}

static void tab_set(uint32_t a, uint8_t v)
{
    if (a >= TAB_BASE && a < TAB_END)
        tab[a - TAB_BASE] = v;
    else if (a >= GRY_BASE && a < GRY_BASE + 32)
        m1_gry[a - GRY_BASE] = v;
}

/* the index of the sum nearest to s (the first of equals) */
static int nearest(int s, const uint8_t *sums, int n)
{
    int k, best = 0, d, bd = 0x7FFF;
    for (k = 0; k < n; k++) {
        d = s - sums[k];
        if (d < 0)
            d = -d;
        if (d < bd) {
            bd = d;
            best = k;
        }
    }
    return best;
}

/* set_palette(region, resource): the region's 11 fade tables, its DAC colors, and from region 0's palette the
   sums of the color ramps the color maps (F_ for region 0, M1_/M2_ for regions 2 and 3) are matched against. */
static uint32_t n_set_palette(int32_t argc, const uint32_t *a)
{
    uint32_t region = a[0], i, l;
    const uint8_t *p = res_bytes(a[1]);
    uint32_t count = p[0] | p[1] << 8;
    const uint8_t *rgb = p + (p[2] | p[3] << 8);
    (void)argc;
    if (region <= 3)
        for (l = 0; l < 11; l++) {
            const uint8_t *src = p + (p[4 + 2 * l] | p[5 + 2 * l] << 8);
            for (i = 0; i < count; i++)
                tab_set(fade_tables[region][l] + i, (uint8_t)(src[i] + (uint8_t)first_color[region]));
        }
    for (i = 0; i < count; i++) {
        if (vfx_driver.dac_write)
            vfx_driver.dac_write((int32_t)(first_color[region] + i), rgb + 3 * i);
        if (!(i & 15) && vfx_driver.wait_vblank)
            vfx_driver.wait_vblank();
    }
    if (region == 0) {
        for (i = 0; i < 11; i++) sums_blu[i] = (uint8_t)(rgb[0xff + 3 * i] + rgb[0x100 + 3 * i] + rgb[0x101 + 3 * i]);
        for (i = 0; i < 9; i++)  sums_red[i] = (uint8_t)(rgb[0x66 + 3 * i] + rgb[0x67 + 3 * i] + rgb[0x68 + 3 * i]);
        for (i = 0; i < 11; i++) sums_grn[i] = (uint8_t)(rgb[0x150 + 3 * i] + rgb[0x151 + 3 * i] + rgb[0x152 + 3 * i]);
        for (i = 0; i < 9; i++)  sums_gry[i] = (uint8_t)(rgb[0x135 + 3 * i] + rgb[0x136 + 3 * i] + rgb[0x137 + 3 * i]);
        for (i = 0; i < 7; i++)  sums_brn[i] = (uint8_t)(rgb[0x1c2 + 3 * i] + rgb[0x1c3 + 3 * i] + rgb[0x1c4 + 3 * i]);
        for (i = 0; i < num_colors[0]; i++) {
            const int8_t *c = (const int8_t *)rgb + 3 * i;
            int s = c[0] + c[1] + c[2];
            tab_set(F_BLU + i, (uint8_t)(0x55 + nearest(s, sums_blu, 11)));
            tab_set(F_GRN + i, (uint8_t)(0x70 + nearest(s, sums_grn, 11)));
            tab_set(F_RED + i, (uint8_t)(0x22 + nearest(s, sums_red, 9)));
            tab_set(F_GRY + i, (uint8_t)(0x67 + nearest(s, sums_gry, 9)));
        }
    } else if (region == 2 || region == 3) {
        int m1 = region == 2;
        for (i = 0; i < num_colors[region]; i++) {
            const int8_t *c = (const int8_t *)rgb + 3 * i;
            int s = c[0] + c[1] + c[2];
            tab_set((m1 ? M1_BRN : M2_BRN) + i, (uint8_t)(0x96 + nearest(s, sums_brn, 7)));
            tab_set((m1 ? GRY_BASE : M2_GRY) + i, (uint8_t)(0x67 + nearest(s, sums_gry, 9)));
            tab_set((m1 ? M1_GRN : M2_GRN) + i, (uint8_t)(0x70 + nearest(s, sums_grn, 11)));
            tab_set((m1 ? M1_BLU : M2_BLU) + i, (uint8_t)(0x55 + nearest(s, sums_blu, 11)));
            tab_set((m1 ? M1_WHT : M2_WHT) + i, 0x0b);
        }
    }
    return 0;
}

static uint32_t n_read_palette(int32_t argc, const uint32_t *a)
{
    uint8_t c[3] = {0, 0, 0};
    (void)argc;
    if (vfx_driver.dac_read)
        vfx_driver.dac_read((int32_t)a[0], c);
    return (uint32_t)((int8_t)c[0] << 12 | (int8_t)c[1] << 6 | (int8_t)c[2]);
}

static uint32_t n_write_palette(int32_t argc, const uint32_t *a)
{
    uint8_t c[3];
    (void)argc;
    c[0] = (uint8_t)(a[1] >> 12);
    c[1] = (uint8_t)(a[1] >> 6 & 0x3F);
    c[2] = (uint8_t)(a[1] & 0x3F);
    if (vfx_driver.dac_write)
        vfx_driver.dac_write((int32_t)a[0], c);
    return 0;
}

static uint32_t n_wait_vertical_retrace(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (vfx_driver.wait_vblank)
        vfx_driver.wait_vblank();
    return 0;
}

/* ---- windows and panes -------------------------------------------------------------------------------------- */
static VPane *pane(uint32_t i)
{
    if (i >= GFX_PANES)
        aesop_fatal("graphics: window %d out of range", (int32_t)i);
    return &gfx_panes[i];
}

static int32_t assign_window(int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    int32_t i;
    for (i = 0; i < GFX_WINDOWS; i++)
        if (!gfx_windows[i].buffer) {
            VWindow *w = &gfx_windows[i];
            w->buffer = (uint8_t *)calloc((size_t)((x1 - x0 + 1) * (y1 - y0 + 1)), 1);
            w->x0 = x0; w->y0 = y0; w->x1 = x1; w->y1 = y1;
            gfx_panes[i].window = w;
            gfx_panes[i].x0 = x0; gfx_panes[i].y0 = y0; gfx_panes[i].x1 = x1; gfx_panes[i].y1 = y1;
            return i;
        }
    aesop_fatal("Couldn't assign window; increase MAX_WINDOWS");
    return -1;
}

static void release_window(uint32_t i)
{
    if (i < GFX_WINDOWS && gfx_windows[i].buffer) {
        if (gfx_windows[i].buffer != gfx_screen)
            free(gfx_windows[i].buffer);
        gfx_windows[i].buffer = NULL;
    }
    pane(i)->window = NULL;
}

static int32_t assign_subwindow(uint32_t parent, int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    int32_t i;
    for (i = GFX_WINDOWS; i < GFX_PANES; i++)
        if (!gfx_panes[i].window) {
            gfx_panes[i].window = parent < GFX_WINDOWS ? &gfx_windows[parent] : pane(parent)->window;
            gfx_panes[i].x0 = x0; gfx_panes[i].y0 = y0; gfx_panes[i].x1 = x1; gfx_panes[i].y1 = y1;
            return i;
        }
    aesop_fatal("Couldn't assign subwindow");
    return -1;
}

static void set_owner(int32_t w, int32_t owner)
{
    if (w >= 0 && w < 256)
        window_owner[w] = owner;
}

static void release_owned(int32_t owner)
{
    int32_t i;
    for (i = 2; i < 256; i++)
        if (owner == -1 ? window_owner[i] != -1 && window_owner[i] < NUM_ENTITIES : window_owner[i] == owner) {
            window_owner[i] = -1;
            release_window((uint32_t)i);
        }
}

static int pane_rect(uint32_t wnd, int32_t *x1, int32_t *y1, int32_t *x2, int32_t *y2)
{
    const VPane *p = wnd < GFX_PANES ? &gfx_panes[wnd] : NULL;
    int used = p && p->window;
    *x1 = used ? p->x0 : 0;
    *y1 = used ? p->y0 : 0;
    *x2 = used ? p->x1 : 0;
    *y2 = used ? p->y1 : 0;
    return 1;
}

/* text windows */
#define TEXT_WINDOWS 32
#define TXTBUF 2400                           /* the runtime's text buffer; a longer text overwrites its guard */
typedef struct {
    uint32_t window;
    int32_t htab, vtab;
    HRES font;                                /* resource handle, HNONE before text_style */
    int32_t justify;
    uint8_t lookaside[256];
} TextWindow;
static TextWindow tw[TEXT_WINDOWS];
static int32_t tw_refresh[TEXT_WINDOWS];
static char txtbuf[TXTBUF + 256];
static size_t txtlen;

static void graphics_reset(void)
{
    uint32_t i;
    for (i = 0; i < GFX_WINDOWS; i++)
        if (gfx_windows[i].buffer && gfx_windows[i].buffer != gfx_screen)
            free(gfx_windows[i].buffer);
    memset(gfx_windows, 0, sizeof gfx_windows);
    memset(gfx_panes, 0, sizeof gfx_panes);
    memset(gfx_screen, 0, sizeof gfx_screen);
    memset(gfx_dac, 0, sizeof gfx_dac);
    memset(tab, 0, sizeof tab);
    memset(m1_gry, 0, sizeof m1_gry);
    memset(window_owner, 0, sizeof window_owner);
    memset(tw, 0, sizeof tw);
    memset(tw_refresh, 0, sizeof tw_refresh);
    free(bitmap_buffer);
    bitmap_buffer = NULL;
    gfx_active = 0;
    txtlen = 0;
    txtbuf[0] = 0;
}

/* init_graphics: window 0 is the screen, window 1 the full-screen page; text windows reset. */
static uint32_t n_init_graphics(int32_t argc, const uint32_t *a)
{
    int i, c;
    (void)argc; (void)a;
    driver_init();
    gfx_active = 1;
    free(bitmap_buffer);
    bitmap_buffer = (uint8_t *)calloc(0xFA00, 1);
    gfx_windows[0].buffer = gfx_screen;
    gfx_windows[0].x0 = 0; gfx_windows[0].y0 = 0; gfx_windows[0].x1 = GFX_W - 1; gfx_windows[0].y1 = GFX_H - 1;
    gfx_panes[0].window = &gfx_windows[0];
    gfx_panes[0].x0 = 0; gfx_panes[0].y0 = 0; gfx_panes[0].x1 = GFX_W - 1; gfx_panes[0].y1 = GFX_H - 1;
    assign_window(0, 0, GFX_W - 1, GFX_H - 1);
    for (i = 0; i < 256; i++)
        window_owner[i] = -1;
    vfx_pane_wipe(&gfx_panes[1], 0);
    for (i = 0; i < TEXT_WINDOWS; i++) {
        memset(&tw[i], 0, sizeof tw[i]);
        tw[i].font = HNONE;
        for (c = 0; c < 256; c++)
            tw[i].lookaside[c] = (uint8_t)c;
        tw_refresh[i] = -1;
    }
    return 0;
}

static uint32_t n_shutdown_graphics(int32_t argc, const uint32_t *a)
{
    uint32_t i;
    (void)argc; (void)a;
    if (gfx_active) {
        gfx_active = 0;
        for (i = 0; i < GFX_WINDOWS; i++)
            release_window(i);
        free(bitmap_buffer);
        bitmap_buffer = NULL;
    }
    return 0;
}

static uint32_t n_assign_window(int32_t argc, const uint32_t *a)
{
    int32_t w = assign_window((int32_t)a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4]);
    (void)argc;
    set_owner(w, (int32_t)a[0]);
    return (uint32_t)w;
}

static uint32_t n_assign_subwindow(int32_t argc, const uint32_t *a)
{
    int32_t w = assign_subwindow(a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4], (int32_t)a[5]);
    (void)argc;
    set_owner(w, (int32_t)a[0]);
    return (uint32_t)w;
}

static uint32_t n_release_window(int32_t argc, const uint32_t *a)
{
    (void)argc;
    release_window(a[0]);
    set_owner((int32_t)a[0], -1);
    return 0;
}

int32_t gfx_coord(uint32_t w, int k)
{
    const VPane *p = pane(w);
    if (!p->window)
        return 0;
    return k == 0 ? p->x0 : k == 1 ? p->x1 : k == 2 ? p->y0 : p->y1;
}

static uint32_t get_coord(uint32_t w, int k) { return (uint32_t)gfx_coord(w, k); }

static uint32_t n_get_x1(int32_t argc, const uint32_t *a) { (void)argc; return get_coord(a[0], 0); }
static uint32_t n_get_x2(int32_t argc, const uint32_t *a) { (void)argc; return get_coord(a[0], 1); }
static uint32_t n_get_y1(int32_t argc, const uint32_t *a) { (void)argc; return get_coord(a[0], 2); }
static uint32_t n_get_y2(int32_t argc, const uint32_t *a) { (void)argc; return get_coord(a[0], 3); }
static uint32_t n_set_x1(int32_t argc, const uint32_t *a) { (void)argc; pane(a[0])->x0 = (int32_t)a[1]; return 0; }
static uint32_t n_set_x2(int32_t argc, const uint32_t *a) { (void)argc; pane(a[0])->x1 = (int32_t)a[1]; return 0; }
static uint32_t n_set_y1(int32_t argc, const uint32_t *a) { (void)argc; pane(a[0])->y0 = (int32_t)a[1]; return 0; }
static uint32_t n_set_y2(int32_t argc, const uint32_t *a) { (void)argc; pane(a[0])->y1 = (int32_t)a[1]; return 0; }

static uint32_t n_wipe_window(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (gfx_active)
        vfx_pane_wipe(pane(a[0]), (uint8_t)a[1]);
    return 0;
}

static uint32_t n_refresh_window(int32_t argc, const uint32_t *a)
{
    (void)argc;
    mouse_pane_refresh(pane(a[0]), pane(a[1]));
    return 0;
}

/* ---- dots, lines, rectangles -------------------------------------------------------------------------------- */
static uint32_t last_page;
static int32_t last_x, last_y;

void gfx_draw_line(uint32_t page, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t color)
{
    const VPane *p = pane(page);
    if (gfx_active)
        vfx_line_draw(p, x1 - p->x0, y1 - p->y0, x2 - p->x0, y2 - p->y0, VFX_LINE_DRAW, (intptr_t)color);
}

void gfx_draw_dot(uint32_t page, int32_t x, int32_t y, uint32_t color)
{
    const VPane *p = pane(page);
    if (gfx_active)
        vfx_pixel_write(p, x - p->x0, y - p->y0, (uint8_t)color);
}

int32_t gfx_read_dot(uint32_t page, int32_t x, int32_t y)
{
    const VPane *p = pane(page);
    return gfx_active ? vfx_pixel_read(p, x - p->x0, y - p->y0) : 0;
}

static uint32_t n_draw_dot(int32_t argc, const uint32_t *a)
{
    const VPane *p = pane(a[0]);
    (void)argc;
    last_page = a[0];
    last_x = (int32_t)a[1];
    last_y = (int32_t)a[2];
    if (gfx_active)
        vfx_pixel_write(p, (int32_t)a[1] - p->x0, (int32_t)a[2] - p->y0, (uint8_t)a[3]);
    return 0;
}

static uint32_t n_draw_line(int32_t argc, const uint32_t *a)
{
    (void)argc;
    last_page = a[0];
    last_x = (int32_t)a[3];
    last_y = (int32_t)a[4];
    gfx_draw_line(a[0], (int32_t)a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4], a[5]);
    return 0;
}

static uint32_t n_line_to(int32_t argc, const uint32_t *a)
{
    int32_t i;
    for (i = 0; i < argc; i += 3) {
        gfx_draw_line(last_page, last_x, last_y, (int32_t)a[i], (int32_t)a[i + 1], a[i + 2]);
        last_x = (int32_t)a[i];
        last_y = (int32_t)a[i + 1];
    }
    return 0;
}

void gfx_draw_rect(uint32_t page, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t color)
{
    const VPane *p = pane(page);
    intptr_t c = (intptr_t)color;
    x1 -= p->x0; y1 -= p->y0; x2 -= p->x0; y2 -= p->y0;
    if (gfx_active) {
        vfx_line_draw(p, x1, y1, x2, y1, VFX_LINE_DRAW, c);
        vfx_line_draw(p, x2, y1, x2, y2, VFX_LINE_DRAW, c);
        vfx_line_draw(p, x2, y2, x1, y2, VFX_LINE_DRAW, c);
        vfx_line_draw(p, x1, y2, x1, y1, VFX_LINE_DRAW, c);
    }
}

static uint32_t n_draw_rectangle(int32_t argc, const uint32_t *a)
{
    (void)argc;
    gfx_draw_rect(a[0], (int32_t)a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4], a[5]);
    return 0;
}

/* fill_rect: a pane of the page's window over the rectangle (not clipped to the page's pane) */
static void fill_rect(uint32_t page, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t color)
{
    VPane t;
    if (!gfx_active)
        return;
    t.window = pane(page)->window;
    t.x0 = x1; t.y0 = y1; t.x1 = x2; t.y1 = y2;
    if (t.window)
        vfx_pane_wipe(&t, (uint8_t)color);
}

static uint32_t n_fill_rectangle(int32_t argc, const uint32_t *a)
{
    (void)argc;
    fill_rect(a[0], (int32_t)a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4], a[5]);
    return 0;
}

static uint32_t n_hash_rectangle(int32_t argc, const uint32_t *a)
{
    const VPane *p = pane(a[0]);
    (void)argc;
    if (gfx_active)
        vfx_rectangle_hash(p, (int32_t)a[1] - p->x0, (int32_t)a[2] - p->y0, (int32_t)a[3] - p->x0,
                           (int32_t)a[4] - p->y0, (uint8_t)a[5]);
    return 0;
}

/* ---- bitmaps ------------------------------------------------------------------------------------------------ */
static uint32_t n_get_bitmap_height(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)(int32_t)(int16_t)vfx_shape_bounds(res_bytes(a[0]), (int32_t)a[1]);
}

static int32_t fixed_mul(int32_t x, int32_t y) { return (int32_t)(((int64_t)x * y + 0x8000) >> 16); }

/* GIL's draw_bitmap: plain, or scaled about the shape's center, mirrored, through a color lookaside. */
static void draw_bitmap(uint32_t page, int32_t x, int32_t y, uint32_t flip, uint32_t scale, const uint8_t *look,
                        const uint8_t *shapes, int32_t n)
{
    const VPane *p = pane(page);
    int32_t xs, ys, flags = 0;
    uint32_t b;
    if (!gfx_active)
        return;
    x -= p->x0;
    y -= p->y0;
    if (!scale && !flip) {
        vfx_shape_draw(p, shapes, n, x, y);
        return;
    }
    xs = ys = scale ? (int32_t)(scale << 8) : 0x10000;
    if (xs != 0x10000 || ys != 0x10000) {
        int32_t dx, dy;
        b = vfx_shape_bounds(shapes, n);
        dx = fixed_mul((int32_t)(b & 0xFFFF0000u), 0x10000 - xs);
        dy = fixed_mul((int32_t)(b << 16), 0x10000 - ys);
        if (flip & 1)
            dx = -dx;
        if (flip & 2)
            dy = -dy;
        x += dx >> 17;
        y += dy >> 17;
    }
    b = vfx_shape_bounds(shapes, n);
    switch (flip) {
    case 1: xs = -xs; x += (int32_t)b >> 16; break;
    case 2: ys = -ys; y += (int16_t)b; break;
    case 3: ys = -ys; x += ((int32_t)b >> 16) - 1; y += (int16_t)b - 1; xs = -xs; break;
    default: break;
    }
    if (look && scale) {
        vfx_shape_lookaside(look);
        flags = VFX_TRANSFORM_LOOKASIDE;
    }
    vfx_shape_transform(p, shapes, n, x, y, bitmap_buffer, 0, xs, ys, flags);
}

/* draw_bitmap(page, table, number, x, y, scale, flip, fade_table, fade_level): the fade levels above 10 are the
   color maps, which need the transform path */
static uint32_t n_draw_bitmap(int32_t argc, const uint32_t *a)
{
    uint32_t scale = a[5], ft = a[7], fl = a[8], addr;
    uint8_t look[256];
    int i, have = 0;
    (void)argc;
    if (fl > 10 && !scale)
        scale = 0x100;
    if (ft < 5 && fl < 16) {
        addr = fade_tables[ft][fl] - first_color[ft];
        if (addr) {
            for (i = 0; i < 256; i++)
                look[i] = tab_byte(addr + (uint32_t)i);
            have = 1;
        }
    }
    draw_bitmap(a[0], (int32_t)a[3], (int32_t)a[4], a[6], scale, have ? look : NULL, res_bytes(a[1]), (int32_t)a[2]);
    return 0;
}

/* visible_bitmap_rect(x, y, flip, table, number, rect): the drawn pixels' rectangle (16-bit x1,y1,x2,y2), clipped
   to the screen; nonzero when not empty */
static uint32_t n_visible_bitmap_rect(int32_t argc, const uint32_t *a)
{
    const uint8_t *shapes = res_bytes(a[3]);
    int32_t r[4], w = 0, h = 0;
    uint32_t flip = a[2];
    int16_t o[4];
    uint8_t *dst;
    int k;
    (void)argc;
    vfx_shape_visible_rectangle(shapes, (int32_t)a[4], (int32_t)a[0], (int32_t)a[1], (int32_t)flip, r);
    if (flip) {
        uint32_t b = vfx_shape_bounds(shapes, (int32_t)a[4]);
        h = (int16_t)b;
        w = (int32_t)b >> 16;
    }
    o[0] = (int16_t)(flip & 1 ? r[0] + w : r[0]);
    o[2] = (int16_t)(flip & 1 ? r[2] + w : r[2]);
    o[1] = (int16_t)(flip & 2 ? r[1] + h : r[1]);
    o[3] = (int16_t)(flip & 2 ? r[3] + h : r[3]);
    if (o[0] <= gfx_panes[0].x0) o[0] = (int16_t)gfx_panes[0].x0;
    if (o[1] <= gfx_panes[0].y0) o[1] = (int16_t)gfx_panes[0].y0;
    if (o[2] >= gfx_panes[0].x1) o[2] = (int16_t)gfx_panes[0].x1;
    if (o[3] >= gfx_panes[0].y1) o[3] = (int16_t)gfx_panes[0].y1;
    dst = (uint8_t *)vm_ptr(a[5], 8);
    for (k = 0; k < 4; k++) {
        dst[2 * k] = (uint8_t)o[k];
        dst[2 * k + 1] = (uint8_t)((uint16_t)o[k] >> 8);
    }
    return o[2] >= o[0] && o[1] <= o[3];
}

/* ---- fades -------------------------------------------------------------------------------------------------- */
static uint32_t n_pixel_fade(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (gfx_active)
        vfx_pixel_fade(pane(a[0]), pane(a[1]), (int32_t)a[2]);
    return 0;
}

/* color_fade(src, dst): the screen shows src in one color (dst's first pixel's), then fades in */
static uint32_t n_color_fade(int32_t argc, const uint32_t *a)
{
    static uint32_t colors[256];
    uint8_t pal[768], c[3];
    const VPane *src = pane(a[0]), *dst = pane(a[1]);
    int32_t n, i;
    (void)argc;
    if (!gfx_active)
        return 0;
    n = vfx_color_scan(src, colors);
    for (i = 0; i < 256; i++)
        vfx_driver.dac_read(i, pal + 3 * i);
    memcpy(c, pal + 3 * dst->window->buffer[0], 3);
    for (i = 0; i < n; i++)
        vfx_driver.dac_write((int32_t)colors[i], c);
    vfx_pane_copy(src, 0, 0, dst, 0, 0, VFX_NO_COLOR);
    gfx_window_refresh(&gfx_windows[0], 0, 0, GFX_W - 1, GFX_H - 1);
    vfx_window_fade(dst->window, pal, 20);
    return 0;
}

/* light_fade(page, color): fade every DAC entry to one color */
static uint32_t n_light_fade(int32_t argc, const uint32_t *a)
{
    uint8_t pal[768], c[3];
    int i;
    (void)argc;
    if (!gfx_active)
        return 0;
    vfx_driver.dac_read((int32_t)a[1], c);
    for (i = 0; i < 256; i++)
        memcpy(pal + 3 * i, c, 3);
    vfx_window_fade(pane(a[0])->window, pal, 20);
    return 0;
}

/* ---- text --------------------------------------------------------------------------------------------------- */
static TextWindow *twin(uint32_t i)
{
    if (i >= TEXT_WINDOWS)
        aesop_fatal("graphics: text window %d out of range", (int32_t)i);
    return &tw[i];
}

static const uint8_t *font_of(const TextWindow *t)
{
    if (t->font == HNONE || !t->font)
        aesop_fatal("graphics: text window without a font");
    return (const uint8_t *)vm_ptr(h_addr(t->font), h_size(t->font));
}

static int32_t font_u32(const uint8_t *f, int o) { return (int32_t)(f[o] | f[o + 1] << 8 | f[o + 2] << 16 | (uint32_t)f[o + 3] << 24); }

static uint32_t n_text_window(int32_t argc, const uint32_t *a) { (void)argc; twin(a[0])->window = a[1]; return 0; }

static uint32_t n_text_style(int32_t argc, const uint32_t *a)
{
    TextWindow *t = twin(a[0]);
    (void)argc;
    t->justify = (int32_t)a[2];
    t->font = res_handle(a[1]);
    t->lookaside[(uint8_t)font_u32(font_of(t), 0xc)] = 0xFF;
    return 0;
}

static uint32_t n_text_xy(int32_t argc, const uint32_t *a)
{
    TextWindow *t = twin(a[0]);
    (void)argc;
    t->htab = (int32_t)a[1];
    t->vtab = (int32_t)a[2];
    return 0;
}

static uint32_t n_get_text_x(int32_t argc, const uint32_t *a) { (void)argc; return (uint32_t)twin(a[0])->htab; }
static uint32_t n_get_text_y(int32_t argc, const uint32_t *a) { (void)argc; return (uint32_t)twin(a[0])->vtab; }

static uint32_t n_home(int32_t argc, const uint32_t *a)
{
    TextWindow *t = twin(a[0]);
    const VPane *p;
    (void)argc;
    if (!gfx_active)
        return 0;
    p = pane(t->window);
    vfx_pane_wipe(p, (uint8_t)font_u32(font_of(t), 0xc));
    t->htab = p->x0;
    t->vtab = p->y0;
    return 0;
}

static uint32_t n_text_color(int32_t argc, const uint32_t *a)
{
    (void)argc;
    twin(a[0])->lookaside[(uint8_t)a[1]] = (uint8_t)a[2];
    return 0;
}

static uint32_t n_text_refresh_window(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (a[0] < TEXT_WINDOWS)
        tw_refresh[a[0]] = (int32_t)a[1];
    return 0;
}

static uint32_t n_char_width(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)vfx_character_width(font_of(twin(a[0])), (int32_t)a[1]);
}

static uint32_t n_font_height(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)font_u32(font_of(twin(a[0])), 8);
}

/* GIL2VFX's cout: newline scrolls the pane up a line when the next line would not fit */
static void cout(TextWindow *t, const uint8_t *font, uint8_t c)
{
    const VPane *p = pane(t->window);
    int32_t fh = font_u32(font, 8);
    if (c == '\n') {
        t->htab = p->x0;
        if ((t->vtab - p->y0) + fh + fh > p->y1 - p->y0)
            vfx_pane_scroll(p, 0, -fh, 0, font_u32(font, 0xc), NULL);
        else
            t->vtab += fh;
    } else if (c == '\r')
        t->htab = p->x0;
    else
        t->htab += vfx_character_draw(p, t->htab - p->x0, t->vtab - p->y0, font, c, t->lookaside);
}

/* GIL2VFXA's print_buffer: the text in lines broken at the last space that fits, justified left (0), right (1),
   centered (2) or both (3, not the paragraph's last line); `skip` lines are only measured */
static void print_buffer(TextWindow *t, int32_t skip)
{
    const VPane *p = pane(t->window);
    const uint8_t *font = font_of(t);
    const uint8_t *buf = (const uint8_t *)txtbuf;
    int32_t px0 = p->x0, px1 = p->x1, pending = skip, count = skip - 1;
    uint32_t pos = 0, start, end, i;
    for (;;) {
        int32_t avail, wsum, x;
        start = pos;
        i = pos;
        if (buf[i])
            for (;;) {
                uint8_t c = buf[i++];
                if (!c || c == '\n')
                    break;
                if (c == ' ') {
                    i--;
                    break;
                }
            }
        end = i;
        x = t->htab;
        for (i = pos;;) {
            uint8_t c = buf[i];
            if (!c || c == '\n') {
                end = ++i;
                break;
            }
            if (c == ' ')
                end = i;
            i++;
            x += vfx_character_width(font, c);
            if (x > px1 + 1)
                break;
        }
        avail = px1 - t->htab + 1;
        wsum = 0;
        for (i = start; i != end; i++)
            wsum += vfx_character_width(font, buf[i]);
        if (pending && count) {
            count--;
            pos = end;
            if (!buf[end - 1])
                return;
        } else {
            switch (t->justify) {
            case 1:
                t->htab = (uint32_t)wsum <= (uint32_t)avail && buf[start] ? px1 - wsum + 1 : px0;
                break;
            case 2:
                if ((uint32_t)avail > (uint32_t)wsum && buf[start])
                    t->htab += (int32_t)(((uint32_t)(avail - wsum) + 1) >> 1);
                break;
            case 3:
                if ((uint32_t)wsum < (uint32_t)avail && buf[end - 1] && buf[end - 1] != '\n') {
                    uint32_t spaces = 0, q, r;
                    while (buf[start] == ' ') {
                        cout(t, font, ' ');
                        wsum -= vfx_character_width(font, ' ');
                        start++;
                    }
                    while (buf[start] != ' ') {
                        cout(t, font, buf[start]);
                        wsum -= vfx_character_width(font, buf[start]);
                        start++;
                    }
                    x = px1 - t->htab + 1 - wsum;
                    for (i = start; i < end; i++)
                        spaces += buf[i] == ' ';
                    if (spaces && spaces < 256) {
                        q = ((uint32_t)x & 0xFFFF) / spaces;
                        r = ((uint32_t)x & 0xFFFF) % spaces;
                        if (q > 255)
                            aesop_fatal("print_buffer: justification overflow");
                        for (i = start; i < end && buf[i]; i++) {
                            cout(t, font, buf[i]);
                            if (buf[i] == ' ') {
                                t->htab += (int32_t)q;
                                if (r) {
                                    t->htab++;
                                    r--;
                                }
                            }
                        }
                        start = end;
                    }
                }
                break;
            default:
                break;
            }
            for (i = start; i < end && buf[i]; i++)
                cout(t, font, buf[i]);
            pos = end;
            if (!buf[end - 1])
                return;
            if (buf[end - 1] == '\n')
                continue;
            cout(t, font, '\n');
        }
        while (buf[pos] == ' ')
            pos++;
    }
}

static void tb_add(const char *s, size_t n)
{
    if (txtlen + n >= TXTBUF)
        aesop_fatal("Text buffer overflow");
    memcpy(txtbuf + txtlen, s, n);
    txtlen += n;
    txtbuf[txtlen] = 0;
}

static void tb_str(const char *s) { tb_add(s, strlen(s)); }

static void w_ultoa(uint32_t v, char *out, unsigned radix)
{
    char tmp[40];
    int n = 0;
    do {
        tmp[n++] = "0123456789abcdefghijklmnopqrstuvwxyz"[v % radix];
        v /= radix;
    } while (v);
    while (n)
        *out++ = tmp[--n];
    *out = 0;
}

static void w_ltoa(int32_t v, char *out, unsigned radix)
{
    if (radix == 10 && v < 0) {
        *out++ = '-';
        w_ultoa(0u - (uint32_t)v, out, radix);
    } else
        w_ultoa((uint32_t)v, out, radix);
}

static const uint8_t text_colors[10] = {1, 2, 3, 4, 6, 10, 11, 11, 11, 0};

/* vsprint: the format's text into the buffer (%c %s(string resource) %d %u %x %X %a(text), %0..%9 set color 15),
   then printed and the window refreshed */
static void vsprint(uint32_t twi, const char *fmt, const uint32_t *va, int32_t nva)
{
    TextWindow *t = twin(twi);
    char num[40];
    int32_t k = 0;
#define NEXT() (k < nva ? va[k++] : (k++, 0u))
    txtlen = 0;
    txtbuf[0] = 0;
    for (;;) {
        char c = *fmt++, f;
        if (!c)
            break;
        if (c != '%') {
            tb_add(&c, 1);
            continue;
        }
        f = *fmt++;
        switch (f) {
        case 'c': { char ch = (char)NEXT(); tb_add(&ch, 1); break; }
        case 'd': w_ltoa((int32_t)NEXT(), num, 10); tb_str(num); break;
        case 'u': w_ultoa(NEXT(), num, 10); tb_str(num); break;
        case 'x': case 'X': w_ltoa((int32_t)NEXT(), num, 16); tb_str(num); break;
        case 's': {
            HRES h = res_handle(NEXT());
            const char *s = h ? (const char *)vm_ptr(h_addr(h), h_size(h)) : NULL;
            if (!s || s[0] != 'S' || s[1] != ':')
                aesop_fatal("String resource required by vsprint()");
            tb_str(s + 2);
            break;
        }
        case 'a': {
            const char *s = vm_str(NEXT());
            for (; *s; s++)
                if (s[0] == '%' && s[1] == '%')
                    tb_add(s++, 1);
                else
                    tb_add(s, 1);
            break;
        }
        default:
            if (f >= '0' && f <= '9')
                t->lookaside[15] = text_colors[f - '0'];
            else if (!f)
                fmt--;
            break;
        }
    }
#undef NEXT
    if (gfx_active)
        print_buffer(t, 0);
    if (tw_refresh[twi] != -1)
        mouse_pane_refresh(pane(t->window), pane((uint32_t)tw_refresh[twi]));
}

/* print(tw, string resource, ...) */
static uint32_t n_print(int32_t argc, const uint32_t *a)
{
    HRES h = res_handle(a[1]);
    const char *s = h ? (const char *)vm_ptr(h_addr(h), h_size(h)) : NULL;
    if (!s || s[0] != 'S' || s[1] != ':')
        aesop_fatal("String resource required by print()");
    vsprint(a[0], s + 2, a + 2, argc - 2);
    return 0;
}

/* sprint(tw, string, ...) */
static uint32_t n_sprint(int32_t argc, const uint32_t *a)
{
    vsprint(a[0], vm_str(a[1]), a + 2, argc - 2);
    return 0;
}

static uint32_t n_crout(int32_t argc, const uint32_t *a)
{
    (void)argc;
    vsprint(a[0], "\n", NULL, 0);
    return 0;
}

/* dprint(format, ...): text window 0 in color 6 */
static uint32_t n_dprint(int32_t argc, const uint32_t *a)
{
    tw[0].lookaside[15] = 6;
    tw[0].lookaside[0] = 0xFF;
    vsprint(0, vm_str(a[0]), a + 1, argc - 1);
    return 0;
}

static uint32_t n_aprint(int32_t argc, const uint32_t *a)
{
    (void)argc;
    fputs(vm_str(a[0]), stdout);
    return 0;
}

/* solid_bar_graph(x0,y0,x1,y1, lb, tr, bk, good, fair, poor, value, min, crit, max) on page 1 */
static uint32_t n_solid_bar_graph(int32_t argc, const uint32_t *a)
{
    int32_t x0 = (int32_t)a[0], y0 = (int32_t)a[1], x1 = (int32_t)a[2], y1 = (int32_t)a[3];
    int32_t val = (int32_t)a[10], mn = (int32_t)a[11], crit = (int32_t)a[12], mx = (int32_t)a[13];
    int32_t l = x0 + 1, r = x1 - 1, pos;
    uint32_t color;
    (void)argc;
    gfx_draw_line(1, x0, y0, x0, y1, a[4]);
    gfx_draw_line(1, x0, y1, x1, y1, a[4]);
    gfx_draw_line(1, x1, y1 - 1, x1, y0, a[5]);
    gfx_draw_line(1, x1, y0, x0 + 1, y0, a[5]);
    if (val > mx)
        val = mx;
    else if (val < mn)
        val = mn;
    if (mx == mn)
        aesop_fatal("solid_bar_graph: empty range");
    pos = l + (int32_t)((uint32_t)(val - mn) * (uint32_t)(r - l)) / (mx - mn);
    if (pos != r)
        fill_rect(1, pos, y0 + 1, r, y1 - 1, a[6]);
    color = val <= crit ? a[9] : (3 * val >= mx ? a[7] : a[8]);
    if (val != mn && pos == l)
        pos = l + 1;
    if (pos != l)
        fill_rect(1, l, y0 + 1, pos, y1 - 1, color);
    return 0;
}

void graphics_register(void)
{
    aesop_on_reset(graphics_reset);
    release_owned_windows = release_owned;
    window_rect = pane_rect;
    native_register("init_graphics", n_init_graphics);
    native_register("shutdown_graphics", n_shutdown_graphics);
    native_register("draw_dot", n_draw_dot);
    native_register("draw_line", n_draw_line);
    native_register("line_to", n_line_to);
    native_register("draw_rectangle", n_draw_rectangle);
    native_register("fill_rectangle", n_fill_rectangle);
    native_register("hash_rectangle", n_hash_rectangle);
    native_register("get_bitmap_height", n_get_bitmap_height);
    native_register("draw_bitmap", n_draw_bitmap);
    native_register("visible_bitmap_rect", n_visible_bitmap_rect);
    native_register("set_palette", n_set_palette);
    native_register("refresh_window", n_refresh_window);
    native_register("wipe_window", n_wipe_window);
    native_register("wait_vertical_retrace", n_wait_vertical_retrace);
    native_register("read_palette", n_read_palette);
    native_register("write_palette", n_write_palette);
    native_register("pixel_fade", n_pixel_fade);
    native_register("color_fade", n_color_fade);
    native_register("light_fade", n_light_fade);
    native_register("assign_window", n_assign_window);
    native_register("assign_subwindow", n_assign_subwindow);
    native_register("release_window", n_release_window);
    native_register("get_x1", n_get_x1);
    native_register("get_x2", n_get_x2);
    native_register("get_y1", n_get_y1);
    native_register("get_y2", n_get_y2);
    native_register("set_x1", n_set_x1);
    native_register("set_x2", n_set_x2);
    native_register("set_y1", n_set_y1);
    native_register("set_y2", n_set_y2);
    native_register("text_window", n_text_window);
    native_register("text_style", n_text_style);
    native_register("text_xy", n_text_xy);
    native_register("text_color", n_text_color);
    native_register("text_refresh_window", n_text_refresh_window);
    native_register("get_text_x", n_get_text_x);
    native_register("get_text_y", n_get_text_y);
    native_register("home", n_home);
    native_register("print", n_print);
    native_register("sprint", n_sprint);
    native_register("dprint", n_dprint);
    native_register("aprint", n_aprint);
    native_register("crout", n_crout);
    native_register("char_width", n_char_width);
    native_register("font_height", n_font_height);
    native_register("solid_bar_graph", n_solid_bar_graph);
}
