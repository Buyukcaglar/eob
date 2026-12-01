/* SPDX-License-Identifier: GPL-3.0-or-later */
/* sdl_chrome.c: the host window's chrome on macOS and Linux (docs/9d-phase10.md section 4.2), where win_chrome.c
   (Windows' title bar theme, system menu and About dialog) does not apply. With SDL only, so that one file serves
   both systems:

   the window's icon: the game's picture the launcher carries (fe_assets.c: asset_icon 0-2 EOB1-EOB3, 3 the
   launcher's). macOS shows the application bundle's icon in the Dock instead; the call does no harm there.

   the About box: Ctrl+F1 in the launcher and in the games (F1 alone is the games' own key; there is no system menu
   to extend as on Windows). A message box with the lines of Windows' box: the version, the authors, what the
   licences cover; "Project page" opens the repository in the browser, "Licences" shows the third parties' terms
   in short. The game waits while it is open.

   The window follows the system's theme by itself on both systems. */
#ifndef _WIN32
#include <stdio.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "../../frontend/games.h"

#ifndef PORT_VERSION
#define PORT_VERSION "0"
#endif
#define ABOUT_URL "https://github.com/Buyukcaglar/eob"

extern const unsigned char *const asset_icon[4];        /* fe_assets.c (tools/port/build.py build_assets) */
extern const unsigned int asset_icon_size[4];

static char g_game[16] = "launcher";

void chrome_set_game(const char *id)
{
    snprintf(g_game, sizeof g_game, "%s", id && id[0] ? id : "launcher");
}

/* the window's icon */
void chrome_window(SDL_Window *win)
{
    int i, n = 3;
    SDL_Surface *s;
    for (i = 0; i < GAME_N; i++)
        if (game_find(g_game) == &game_info[i])
            n = i;
    s = SDL_LoadPNG_IO(SDL_IOFromConstMem(asset_icon[n], asset_icon_size[n]), true);
    if (s) {
        SDL_SetWindowIcon(win, s);
        SDL_DestroySurface(s);
    }
}

static const char about_main[] =
    "64bit version by Onur BUYUKCAGLAR\n"
    "with Anthropic Claude AI assistance\n\n"
    "Copyright (c) 2026 Onur BUYUKCAGLAR\n"
    "GNU General Public License, version 3 or later\n\n"
    "This program is free software: you can redistribute it and/or modify it under the terms of the GNU General "
    "Public License as published by the Free Software Foundation, either version 3 of the License, or (at your "
    "option) any later version. It is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; "
    "without even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.\n\n"
    "The licence covers this port's own code (Eye of the Beholder Trilogy 64bit: the platform layer, the front end and the "
    "tools). Eye of the Beholder, Eye of the Beholder II: The Legend of Darkmoon and Eye of the Beholder III: "
    "Assault on Myth Drannor, their data and the code derived from their programs are the work of their rights "
    "holders and not part of it; the game's files come from your own copy of the game.";

static const char about_third[] =
    "Third-party components:\n\n"
    "SDL 3 (https://libsdl.org), under the zlib licence.\n\n"
    "Nuked-OPL3, Copyright (C) 2013-2020 Nuke.YKT (https://github.com/nukeykt/Nuked-OPL3), under the GNU Lesser "
    "General Public License 2.1 or later.\n\n"
    "Source Sans 3, Copyright 2010-2022 Adobe (https://github.com/adobe-fonts/source-sans), the launcher's "
    "typeface, under the SIL Open Font License 1.1.\n\n"
    "stb_truetype by Sean Barrett (https://github.com/nothings/stb), which draws it, public domain or MIT "
    "licence.\n\n"
    "The licences' full texts are in the files LICENSE and THIRD-PARTY-LICENSES that come with the program, and on "
    "the project's page.";

void chrome_about(SDL_Window *win)
{
    static const SDL_MessageBoxButtonData buttons[] = {
        {0, 2, "Licences"},
        {0, 1, "Project page"},
        {SDL_MESSAGEBOX_BUTTON_RETURNKEY_DEFAULT | SDL_MESSAGEBOX_BUTTON_ESCAPEKEY_DEFAULT, 0, "OK"},
    };
    char title[96], text[2048];
    SDL_MessageBoxData box;
    int hit = 0;
    snprintf(title, sizeof title, "About %s", game_caption(g_game));
    snprintf(text, sizeof text, "%s, version %s\n%s", game_caption(g_game), PORT_VERSION, about_main);
    for (;;) {
        memset(&box, 0, sizeof box);
        box.flags = SDL_MESSAGEBOX_INFORMATION;
        box.window = win;
        box.title = title;
        box.message = text;
        box.numbuttons = 3;
        box.buttons = buttons;
        if (!SDL_ShowMessageBox(&box, &hit) || hit == 0)
            return;
        if (hit == 1) {
            SDL_OpenURL(ABOUT_URL);
            return;
        }
        SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_INFORMATION, title, about_third, win);
    }
}

/* Ctrl+F1: the About box; 1 when the event was the chrome's (its release too), not the game's */
int chrome_key(SDL_Window *win, const SDL_Event *e)
{
    if ((e->type != SDL_EVENT_KEY_DOWN && e->type != SDL_EVENT_KEY_UP) || e->key.scancode != SDL_SCANCODE_F1 ||
        !(e->key.mod & SDL_KMOD_CTRL) || (e->key.mod & (SDL_KMOD_ALT | SDL_KMOD_SHIFT)))
        return 0;
    if (win && e->type == SDL_EVENT_KEY_DOWN && !e->key.repeat &&
        strcmp(SDL_GetCurrentVideoDriver() ? SDL_GetCurrentVideoDriver() : "", "dummy"))
        chrome_about(win);
    return 1;
}
#else
typedef int sdl_chrome_not_for_windows;
#endif
