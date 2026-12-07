/* SPDX-License-Identifier: GPL-3.0-or-later */
/* allattack.h: EOB1's and EOB2's ALL ATTACK button and key (allattack.c) */
#ifndef EOB_ALLATTACK_H
#define EOB_ALLATTACK_H
#include <stdint.h>
#include "../pc/pcapi.h"

void aa_init(const char *game, int on); /* on: the setting on (eob.ini all_attack), played by hand; EOB1/EOB2 */
/* at the dungeon's input (hooks.tsv id 1, a safe point): the attack asked for, made by the game's own code */
void aa_turn(void *(*call)(const char *name), const PcRule *rules);
/* the picture: the button drawn into idx (320 x 200, palette rgb) while the play screen is shown */
void aa_overlay(uint8_t *idx, const uint8_t rgb[256][3]);
/* the mouse (game pixels, button bits 1 left 2 right): the buttons the game sees */
int aa_mouse(int x, int y, int buttons);
/* Space (down 1, up 0): 1 when the button took it (the game does not see it) */
int aa_space(int down, int repeat);

#endif
