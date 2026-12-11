/* SPDX-License-Identifier: GPL-3.0-or-later */
/* keymap.c: the player's keys (keymap.h). */
#include <string.h>
#include "keymap.h"

static int map[SDL_SCANCODE_COUNT];
static int held[SDL_SCANCODE_COUNT];    /* what a key held down gave at its press, plus 1 (0: not held) */

void keymap_init(const GameSettings *g)
{
    int i, quick = 0;
    for (i = 0; i < SDL_SCANCODE_COUNT; i++)
        map[i] = i;
    memset(held, 0, sizeof held);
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

/* the keys that type text: letters, digits, punctuation and Space (the keypad's keys and the grey ones do not) */
int keymap_typing(SDL_Scancode sc)
{
    return (sc >= SDL_SCANCODE_A && sc <= SDL_SCANCODE_0) || (sc >= SDL_SCANCODE_SPACE && sc <= SDL_SCANCODE_SLASH);
}

int keymap_event(SDL_Scancode sc, int down, int in_play)
{
    int to;
    if (sc < 0 || sc >= SDL_SCANCODE_COUNT)
        return (int)sc;
    if (!down) {                        /* the release of what the press gave */
        to = held[sc] ? held[sc] - 1 : map[sc];
        held[sc] = 0;
        return to;
    }
    if (held[sc])                       /* the key repeats: as it was pressed */
        return held[sc] - 1;
    to = map[sc];
    if (to != (int)sc && keymap_typing(sc) && !in_play)
        to = (int)sc;                   /* a name or a save's title being typed: the key's own letter */
    held[sc] = to + 1;
    return to;
}
