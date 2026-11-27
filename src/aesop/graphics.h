/* SPDX-License-Identifier: GPL-3.0-or-later */
/* AESOP's graphics, text and mouse-pointer natives (GRAPHICS, GIL2VFX, MOUSE and the pointer half of INTRFACE,
   docs/99-phase5.md §4.5), on the VFX primitives of vfx.c. Re-implemented from the runtime's observed behaviour
   (docs/10-aesop.md §1.1) so that the screen and the palette equal the original's. The screen is window 0: a
   320x200 byte buffer the host shows through the palette. */
#ifndef AESOP_GRAPHICS_H
#define AESOP_GRAPHICS_H

#include <stdint.h>
#include "vfx.h"

#ifdef __cplusplus
extern "C" {
#endif

#define GFX_W 320
#define GFX_H 200
#define GFX_WINDOWS 50                 /* windows 0..49 own a buffer; 50..299 are subwindows (panes) */
#define GFX_PANES 300

extern uint8_t gfx_screen[GFX_W * GFX_H];   /* VRAM: window 0's buffer, the mouse pointer drawn in */
extern uint8_t gfx_dac[768];                /* the VGA DAC (6-bit RGB) */
extern VWindow gfx_windows[GFX_WINDOWS];
extern VPane   gfx_panes[GFX_PANES];
extern int     gfx_active;                  /* init_graphics ran (GIL2VFX's active flag) */

/* The display driver's screen copies (VFX_window_read / VFX_window_refresh): the window's buffer, laid out at its
   own size, to or from the screen rectangle (x0,y0)-(x1,y1). */
void gfx_window_read(const VWindow *w, int32_t x0, int32_t y0, int32_t x1, int32_t y1);
void gfx_window_refresh(const VWindow *w, int32_t x0, int32_t y0, int32_t x1, int32_t y1);

/* GIL's primitives in window coordinates (what the natives draw with), for the games' own natives. */
void    gfx_draw_dot(uint32_t page, int32_t x, int32_t y, uint32_t color);
int32_t gfx_read_dot(uint32_t page, int32_t x, int32_t y);
void    gfx_draw_line(uint32_t page, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t color);
void    gfx_draw_rect(uint32_t page, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t color);
int32_t gfx_coord(uint32_t page, int k);     /* 0 x1, 1 x2, 2 y1, 3 y2 */

/* The host's retrace (fades and set_palette wait for it); NULL: no wait. */
extern void (*gfx_vblank)(void);

/* MOUSE (mouse.c) */
void mouse_pane_refresh(const VPane *src, const VPane *dst);
void mouse_hw_move(int32_t x, int32_t y);   /* the pointer moved (screen pixels): events, pointer redrawn */
void mouse_hw_position(int32_t *x, int32_t *y);
extern int mouse_visible;                   /* >= 0: the pointer shows */
void mouse_show(void);                      /* show_mouse / hide_mouse */
void mouse_hide(void);

void graphics_register(void);
void mouse_register(void);

#ifdef __cplusplus
}
#endif
#endif
