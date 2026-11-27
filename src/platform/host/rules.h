/* SPDX-License-Identifier: GPL-3.0-or-later */
/* rules.h: EOB1's game rules (docs/9c-phase8.md section 4.2): the Unofficial Patch 1.9.2's changes, taken from the
   player's copy of it. levels: LEVEL1-4.MAZ and LEVEL9.MAZ of its PAKs; items: its ITEM.DAT; npcs: the bytes of the
   recruitable NPCs' records (npcPresets) that differ; spellnames: the spells' names that differ. */
#ifndef RULES_H
#define RULES_H
#include <stddef.h>
#include <stdint.h>
#include "../pc/pcapi.h"

/* rules: eob.ini's rules= (comma-separated); 0 when none or ready, -1 with msg when the patch is not there */
int rules_init(const char *rules, const char *gamedir, const char *patchdir, char *msg, size_t cap);
int rules_active(void);
/* pc_on_open: a PAK of the game with the rules' members from the patch's */
void rules_open(const char *name, uint8_t **data, uint32_t *size);
/* a program library loaded: its dt_rules variables (EOB.EXE) changed before it runs */
void rules_program(const char *dos_path, const PcRule *table);
int rules_changed(void);                /* how many members, names and bytes the rules changed (the tests) */
#endif
