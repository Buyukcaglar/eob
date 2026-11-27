/* SPDX-License-Identifier: GPL-3.0-or-later */
/* keymap.c: the player's keys (keymap.h). */
#include <string.h>
#include "keymap.h"

static int map[SDL_SCANCODE_COUNT];

void keymap_init(const GameSettings *g)
{
    int i, quick = 0;
    for (i = 0; i < SDL_SCANCODE_COUNT; i++)
        map[i] = i;
    for (i = 0; g && i < g->nkeys; i++) {
        SDL_Scancode from = SDL_GetScancodeFromName(g->keys[i].from);
        if (from == SDL_SCANCODE_UNKNOWN)
            continue;
        if (!SDL_strcasecmp(g->keys[i].to, "quicksave")) {
            map[from] = KEYMAP_QUICKSAVE;
            quick = 1;
        } else {
            SDL_Scancode to = SDL_GetScancodeFromName(g->keys[i].to);
            if (to != SDL_SCANCODE_UNKNOWN)
                map[from] = to;
        }
    }
    if (!quick && map[SDL_SCANCODE_F12] == SDL_SCANCODE_F12)
        map[SDL_SCANCODE_F12] = KEYMAP_QUICKSAVE;
}

int keymap_apply(SDL_Scancode sc)
{
    return sc >= 0 && sc < SDL_SCANCODE_COUNT ? map[sc] : (int)sc;
}
