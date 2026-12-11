/* SPDX-License-Identifier: GPL-3.0-or-later */
/* keymap.h: the player's keys (docs/9c-phase8.md section 4.5; the key schemes, GitHub issue #3): the rows of the
   game's key scheme in eob.ini (settings.c: the templates Original and WASD, or the player's own [keys.N]),
   key.<host key>=<game key>, SDL key names on both sides; the game key "quicksave" is the host's quick-save (E5,
   F12 when no row names it). Applied before the PC's keyboard (EOB1, EOB2) or the VM's (EOB3). A row of a key that
   types text (W of WASD) applies only while the game is at its dungeon's input, so that the characters' names and
   the saves' titles can still be typed with it. */
#ifndef KEYMAP_H
#define KEYMAP_H
#include <SDL3/SDL.h>
#include "../../frontend/frontend.h"

#define KEYMAP_QUICKSAVE (-2)
void keymap_init(const GameSettings *g);
/* the game's scancode for the player's, or KEYMAP_QUICKSAVE, whatever the game is at */
int keymap_apply(SDL_Scancode sc);
/* 1: the key types text (letters, digits, punctuation, Space) */
int keymap_typing(SDL_Scancode sc);
/* a key's press (down 1, a repeat too) or release: the game's key for it, or KEYMAP_QUICKSAVE. in_play: the game is
   at its dungeon's input, where the typing keys' rows apply. A release (and a repeat) gives what the press gave,
   so a key is never left down in the game. */
int keymap_event(SDL_Scancode sc, int down, int in_play);
#endif
