/* SPDX-License-Identifier: GPL-3.0-or-later */
/* present.h: the game's picture in the window, for both hosts (docs/9c-phase8.md section 4.4): the scaling
   (fit: square pixels, as large as the window allows; integer: the largest whole factor; aspect: 4:3 as on a CRT;
   fill: the whole window) and the filter (sharp, smooth, scanlines). */
#ifndef PRESENT_H
#define PRESENT_H
#include <SDL3/SDL.h>

void present_set(const char *scale_mode, const char *filter);
/* no_flash: the palette's sudden brightenings (the flashes of hits and spells) held to a dimmer change (E7) */
void present_set_flash(int no_flash);
/* the palette as shown: pal (ARGB) after the flash limit */
void present_palette(uint32_t pal[256]);
/* the logical size for a gw x gh picture with a panel lw wide beside it; *dst the picture's rectangle */
void present_layout(SDL_Renderer *ren, SDL_Texture *tex, int gw, int gh, int lw, SDL_FRect *dst);
/* the picture's height in logical units (gh, or 6/5 of it in the aspect mode): the panel's height */
int present_height(int gh);
/* the picture, then the scanlines over it */
void present_picture(SDL_Renderer *ren, SDL_Texture *tex, const SDL_FRect *dst, int gh);
/* a window position as the game's pixel, clamped to gw x gh */
void present_mouse(SDL_Renderer *ren, float wx, float wy, int gw, int gh, int *x, int *y);
#endif
