/* SPDX-License-Identifier: GPL-3.0-or-later */
/* am_sdl.h: the automap in the hosts' SDL3 windows (am_sdl.c). gw x gh: the game's logical screen (320 x 200). */
#ifndef AM_SDL_H
#define AM_SDL_H

#include <SDL3/SDL.h>
#include <stdint.h>

/* an SDL key as am_key's (0: none of its keys), *mods its AMM_ modifiers */
int am_sdl_key(const SDL_KeyboardEvent *k, int *mods);
/* the full map until it is closed; the game does not run meanwhile. Key releases go to key_up (so that the game
   has no key left held), a closed window to on_quit. The renderer's logical size is gw x gh again afterwards.
   Returns the time spent, in nanoseconds (the host's clock skips it). */
uint64_t am_sdl_screen(SDL_Renderer *ren, void (*key_up)(SDL_Scancode sc), void (*on_quit)(void), int gw, int gh);
/* the side panel's logical width beside the game's gw x gh (0: the window is not wide enough, or no map) */
int am_sdl_panel_width(SDL_Renderer *ren, int gw, int gh);
/* the panel drawn at x = gw, lw logical pixels wide, at the window's own resolution */
void am_sdl_draw_panel(SDL_Renderer *ren, int gw, int gh, int lw);

#endif
