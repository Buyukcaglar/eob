/* SPDX-License-Identifier: GPL-3.0-or-later */
/* winstate.c: Alt+Enter and the remembered window (winstate.h), for the launcher and the three games.

   The place is one line of eob.ini, window=x,y,w,h[,max], in the window's section ([launcher], [eob1], [eob2],
   [eob3]; the character generator EOB3 starts draws in EOB3's window). It is written when the program ends: the
   settings are read again first, so that what another process (the launcher, while a game ran) wrote stays. A run
   driven by a script or without a real screen neither reads nor writes it (the callers do not track then, and the
   dummy video driver is refused here). Full screen is not remembered: the game's Full screen setting decides how
   it starts, Alt+Enter changes it until it ends. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "winstate.h"
#include "../../frontend/frontend.h"

#ifndef _WIN32
int chrome_key(SDL_Window *win, const SDL_Event *e);    /* sdl_chrome.c: Ctrl+F1, the About box */
#endif

int winstate_key(SDL_Window *win, const SDL_Event *e)
{
#ifndef _WIN32
    if (chrome_key(win, e))             /* macOS, Linux: the About box has no menu entry, it has this key */
        return 1;
#endif
    if ((e->type != SDL_EVENT_KEY_DOWN && e->type != SDL_EVENT_KEY_UP) || !(e->key.mod & SDL_KMOD_ALT) ||
        (e->key.scancode != SDL_SCANCODE_RETURN && e->key.scancode != SDL_SCANCODE_KP_ENTER))
        return 0;
    if (win && e->type == SDL_EVENT_KEY_DOWN && !e->key.repeat)
        SDL_SetWindowFullscreen(win, !(SDL_GetWindowFlags(win) & SDL_WINDOW_FULLSCREEN));
    return 1;
}

/* a strip of the window's top (where its title bar is) lies on some display */
static int on_a_display(int x, int y, int w)
{
    int n = 0, i, ok = 0;
    SDL_DisplayID *d = SDL_GetDisplays(&n);
    SDL_Rect top, r, both;
    top.x = x;
    top.y = y;
    top.w = w;
    top.h = 32;
    for (i = 0; d && i < n; i++)
        if (SDL_GetDisplayUsableBounds(d[i], &r) && SDL_GetRectIntersection(&top, &r, &both) && both.w >= 96 &&
            both.h >= 16)
            ok = 1;
    SDL_free(d);
    return ok;
}

void winstate_restore(SDL_Window *win, const char *text)
{
    int x, y, w, h, max = 0, n = text ? sscanf(text, "%d,%d,%d,%d,%d", &x, &y, &w, &h, &max) : 0;
    if (n >= 4) {
        int cw, ch;
        SDL_GetWindowSize(win, &cw, &ch);
        if (w < 160 || h < 100 || w > 16384 || h > 16384) {     /* no size kept: the one it was made with */
            w = cw;
            h = ch;
        }
        if (on_a_display(x, y, w)) {
            SDL_SetWindowSize(win, w, h);
            SDL_SetWindowPosition(win, x, y);
            if (max == 1)
                SDL_MaximizeWindow(win);
        }
    }
    SDL_ShowWindow(win);
}

void winstate_capture(SDL_Window *win, char *out, size_t cap)
{
    SDL_WindowFlags f = SDL_GetWindowFlags(win);
    int x, y, w, h, max;
    if (f & SDL_WINDOW_FULLSCREEN) {
        SDL_SetWindowFullscreen(win, false);
        SDL_SyncWindow(win);
        f = SDL_GetWindowFlags(win);
    }
    max = (f & SDL_WINDOW_MAXIMIZED) != 0;
    if (f & (SDL_WINDOW_MAXIMIZED | SDL_WINDOW_MINIMIZED)) {
        SDL_RestoreWindow(win);
        SDL_SyncWindow(win);
        if (SDL_GetWindowFlags(win) & SDL_WINDOW_MAXIMIZED) {  /* it was minimized from maximized */
            max = 1;
            SDL_RestoreWindow(win);
            SDL_SyncWindow(win);
        }
    }
    SDL_GetWindowPosition(win, &x, &y);
    SDL_GetWindowSize(win, &w, &h);
    snprintf(out, cap, "%d,%d,%d,%d,%d", x, y, w, h, max);
}

static SDL_Window *tracked;
static char tracked_dir[SET_PATH], tracked_section[16];
static int tracked_dir_given, hooked;

void winstate_save(void)
{
    static Settings set;                /* large */
    SDL_Window *win = tracked;
    char text[sizeof set.launcher_window];
    GameSettings *g;
    if (!win)
        return;
    tracked = NULL;                     /* once */
    if (!SDL_WasInit(SDL_INIT_VIDEO))
        return;
    winstate_capture(win, text, sizeof text);
    settings_load(&set, tracked_dir_given ? tracked_dir : NULL);
    if (!strcmp(tracked_section, "launcher"))
        snprintf(set.launcher_window, sizeof set.launcher_window, "%s", text);
    else if ((g = settings_game(&set, tracked_section)) != NULL)
        snprintf(g->window, sizeof g->window, "%s", text);
    else
        return;
    settings_save(&set);
}

void winstate_track(SDL_Window *win, const char *settings_dir, const char *section)
{
    const char *drv = SDL_GetCurrentVideoDriver();
    if (!win || (drv && (!strcmp(drv, "dummy") || !strcmp(drv, "offscreen"))))
        return;
    tracked = win;
    tracked_dir_given = settings_dir != NULL;
    snprintf(tracked_dir, sizeof tracked_dir, "%s", settings_dir ? settings_dir : "");
    snprintf(tracked_section, sizeof tracked_section, "%s", section);
    if (!hooked) {
        hooked = 1;
        atexit(winstate_save);
    }
}
