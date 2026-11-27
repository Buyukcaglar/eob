/* SPDX-License-Identifier: GPL-3.0-or-later */
/* winstate.h: what the four windows (the launcher's and each game's) share: Alt+Enter for full screen, and the
   window's place and size kept in eob.ini from one start to the next (winstate.c). */
#ifndef EOB_WINSTATE_H
#define EOB_WINSTATE_H

#include <stddef.h>
#include <SDL3/SDL.h>

/* Alt+Enter: the key's press changes the window between full screen and windowed. 1 when the event is that key's
   (press, repeat or release) and so not the game's. */
int winstate_key(SDL_Window *win, const SDL_Event *e);

/* a window made hidden gets the place and size of text ("x,y,w,h" or "x,y,w,h,max", eob.ini's window=; a width of 0
   keeps the size it was made with) when that is still on a display, and is then shown */
void winstate_restore(SDL_Window *win, const char *text);

/* the window's place and size as such a text; full screen and maximized are left first, so that the numbers are the
   window's own */
void winstate_capture(SDL_Window *win, char *out, size_t cap);

/* from now on the window's place goes to eob.ini of settings_dir (NULL: the executable's), section "launcher" or a
   game's id, when the program ends: winstate_save, or by itself at exit */
void winstate_track(SDL_Window *win, const char *settings_dir, const char *section);
void winstate_save(void);

#endif
