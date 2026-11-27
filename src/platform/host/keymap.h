/* SPDX-License-Identifier: GPL-3.0-or-later */
/* keymap.h: the player's keys (docs/9c-phase8.md section 4.5): eob.ini's key.<host key>=<game key> rows of the
   game's section, SDL key names on both sides; the game key "quicksave" is the host's quick-save (E5, F12 when no
   row names it). Applied before the PC's keyboard (EOB1, EOB2) or the VM's (EOB3). */
#ifndef KEYMAP_H
#define KEYMAP_H
#include <SDL3/SDL.h>
#include "../../frontend/frontend.h"

#define KEYMAP_QUICKSAVE (-2)
void keymap_init(const GameSettings *g);
/* the game's scancode for the player's, or KEYMAP_QUICKSAVE */
int keymap_apply(SDL_Scancode sc);
#endif
