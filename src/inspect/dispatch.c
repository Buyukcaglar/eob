/* SPDX-License-Identifier: GPL-3.0-or-later */
/* dispatch.c: the inspector's functions in the one executable (docs/9b-phase7.md section 4.1). inspect.c (the
   Westwood programs' view, compiled with INSP_WW: ww_insp_*) and inspect3.c (the AESOP VM's, INSP_A3: a3_insp_*)
   are both linked; insp_init chooses the one each call goes to: eob3 the VM's, every other game the Westwood
   programs'. The Westwood host does not call insp_init while it runs CHGEN.EXE inside the AESOP host
   (pc_embed_run), so the VM's view stays chosen there, as in Phase 5's executable. */
#include <string.h>
#include "inspect.h"

#define DECL(n) extern __typeof__(n) ww_##n, a3_##n;
DECL(insp_init)
DECL(insp_program)
DECL(insp_refresh)
DECL(insp_pos)
DECL(insp_cell)
DECL(insp_monsters)
DECL(insp_items)
DECL(insp_party)
DECL(insp_features)
DECL(insp_visible)
DECL(insp_poll)
DECL(insp_write)
DECL(insp_member_get)
DECL(insp_member_set)
DECL(insp_identify)
DECL(insp_spells_restore)
DECL(insp_teleport)

static int vm;                          /* 1: the AESOP VM's view (eob3) */
#define PICK(n) (vm ? a3_##n : ww_##n)

void insp_init(const char *game_id)
{
    vm = game_id && !strcmp(game_id, "eob3");
    PICK(insp_init)(game_id);
}

void insp_program(const char *dos_path) { PICK(insp_program)(dos_path); }
int insp_refresh(void) { return PICK(insp_refresh)(); }
const InspPos *insp_pos(void) { return PICK(insp_pos)(); }
int insp_cell(int x, int y, InspCell *c) { return PICK(insp_cell)(x, y, c); }
int insp_monsters(InspMonster *out, int max) { return PICK(insp_monsters)(out, max); }
int insp_items(InspItem *out, int max) { return PICK(insp_items)(out, max); }
int insp_party(InspMember *out, int max) { return PICK(insp_party)(out, max); }
int insp_features(InspFeature *out, int max) { return PICK(insp_features)(out, max); }
int insp_visible(int *xs, int *ys, int max) { return PICK(insp_visible)(xs, ys, max); }
unsigned insp_poll(void) { return PICK(insp_poll)(); }
void insp_write(FILE *f, const char *mark) { PICK(insp_write)(f, mark); }
int insp_member_get(int slot, int field, int *lo, int *hi) { return PICK(insp_member_get)(slot, field, lo, hi); }
int insp_member_set(int slot, int field, int value) { return PICK(insp_member_set)(slot, field, value); }
int insp_identify(void) { return PICK(insp_identify)(); }
int insp_spells_restore(int slot) { return PICK(insp_spells_restore)(slot); }
int insp_teleport(int x, int y) { return PICK(insp_teleport)(x, y); }
