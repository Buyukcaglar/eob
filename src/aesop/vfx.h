/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The 8-bit drawing primitives AESOP's graphics natives use (the subset of the 386FX VFX library that INTERP.EXE
   links, docs/99-phase5.md §4.5), re-implemented from their observed behaviour so that pixels equal the
   original's. A window is a byte buffer of (x1-x0+1) * (y1-y0+1) pixels; a pane is a rectangle in the window's
   buffer coordinates (0,0 = the buffer's first pixel), clipped to the buffer. Return values follow VFX: 0, or -1
   (empty window), -2 (empty pane), -3 (nothing visible), -4 (empty rectangle). */
#ifndef VFX_H
#define VFX_H

#include <stdint.h>

typedef struct { uint8_t *buffer; int32_t x0, y0, x1, y1; } VWindow;
typedef struct { VWindow *window; int32_t x0, y0, x1, y1; } VPane;
typedef struct { uint8_t r, g, b; } VRGB;

int32_t vfx_pixel_write(const VPane *p, int32_t x, int32_t y, uint8_t color);
int32_t vfx_pixel_read(const VPane *p, int32_t x, int32_t y);
int32_t vfx_rectangle_hash(const VPane *p, int32_t x0, int32_t y0, int32_t x1, int32_t y1, uint8_t color);
int32_t vfx_pane_wipe(const VPane *p, uint8_t color);
#define VFX_NO_COLOR (-1)
int32_t vfx_pane_copy(const VPane *src, int32_t sx, int32_t sy, const VPane *dst, int32_t dx, int32_t dy,
                      int32_t fill);
#define VFX_SCROLL_WRAP 1
int32_t vfx_pane_scroll(const VPane *p, int32_t dx, int32_t dy, int32_t mode, int32_t background, uint8_t *buffer);
#define VFX_LINE_DRAW 0
#define VFX_LINE_TRANSLATE 1
int32_t vfx_line_draw(const VPane *p, int32_t x0, int32_t y0, int32_t x1, int32_t y1, int32_t mode, intptr_t parm);

/* Shape tables ("1.10"): u32 version, u32 count, {u32 shape offset, u32 colors offset}[count]; a shape:
   u32 bounds (width << 16 | height), u32 origin, i32 xmin, ymin, xmax, ymax, then one RLE line per row. */
uint32_t vfx_shape_bounds(const uint8_t *shapes, int32_t n);
uint32_t vfx_shape_origin(const uint8_t *shapes, int32_t n);
uint32_t vfx_shape_resolution(const uint8_t *shapes, int32_t n);
uint32_t vfx_shape_minxy(const uint8_t *shapes, int32_t n);
int32_t vfx_shape_draw(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y);
void    vfx_shape_lookaside(const uint8_t *table);
int32_t vfx_shape_translate_draw(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y);
#define VFX_TRANSFORM_LOOKASIDE 1
#define VFX_TRANSFORM_KEEP      2
int32_t vfx_shape_transform(const VPane *p, const uint8_t *shapes, int32_t n, int32_t x, int32_t y,
                            uint8_t *buffer, int32_t rot, int32_t xscale, int32_t yscale, int32_t flags);
int32_t vfx_shape_visible_rectangle(const uint8_t *shapes, int32_t n, int32_t x, int32_t y, int32_t mirror,
                                    int32_t rect[4]);

/* Fonts ("2."): u32 version, char_count, char_height, font_background, u32 offsets[char_count] ... */
int32_t vfx_character_width(const uint8_t *font, int32_t ch);
int32_t vfx_character_draw(const VPane *p, int32_t x, int32_t y, const uint8_t *font, int32_t ch,
                           const uint8_t *lookaside);

int32_t vfx_color_scan(const VPane *p, uint32_t *colors);

/* The display driver's palette and retrace functions the fades call (any may be NULL). */
typedef struct {
    void (*dac_read)(int32_t color, uint8_t rgb[3]);
    void (*dac_write)(int32_t color, const uint8_t rgb[3]);
    void (*wait_vblank)(void);
} VDriver;
extern VDriver vfx_driver;
void vfx_pixel_fade(const VPane *src, const VPane *dst, int32_t intervals);
void vfx_window_fade(const VWindow *win, const uint8_t *target, int32_t intervals);

#endif
