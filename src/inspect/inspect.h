/* SPDX-License-Identifier: GPL-3.0-or-later */
/* inspect.h: a read-only view of the running game's state (docs/9a-phase6.md section 4.1): where the party is, the
   level's map, the monsters, the items on the floor, the characters. The same plain structs for the three games;
   the automap (src/automap/) reads only these.

   EOB1 and EOB2 (inspect.c): the program library of Phase 4 hands the host its game-state variables (the digest's
   and the inspector's, derived/port/<game>/sched.tsv kinds state and inspect) in the original's layout, with their
   names (PcApi set_inspect);
   the views are read from those bytes by the records' offsets of derived/dec/<game>/include/types.h. The same
   bytes, read from the oracle's memory, give tools/inspect/views.py's views: tools/inspect/check.py holds the two
   to each other at every mark of the replays (exit criterion A1). EOB3 (WP2) reads the AESOP VM by export names. */
#ifndef INSPECT_H
#define INSPECT_H

#include <stdio.h>
#include <stdint.h>

/* The one executable (docs/9b-phase7.md section 4.1) links both views: inspect.c is compiled with INSP_WW and
   inspect3.c with INSP_A3, each under its own prefix; src/inspect/dispatch.c defines the insp_ functions and passes
   each call to the view insp_init chose (eob3: the VM's, else the Westwood programs'). */
#if defined INSP_WW || defined INSP_A3
#ifdef INSP_WW
#define INSP_NS(n) ww_##n
#else
#define INSP_NS(n) a3_##n
#endif
#define insp_init INSP_NS(insp_init)
#define insp_program INSP_NS(insp_program)
#define insp_refresh INSP_NS(insp_refresh)
#define insp_pos INSP_NS(insp_pos)
#define insp_cell INSP_NS(insp_cell)
#define insp_monsters INSP_NS(insp_monsters)
#define insp_items INSP_NS(insp_items)
#define insp_party INSP_NS(insp_party)
#define insp_features INSP_NS(insp_features)
#define insp_visible INSP_NS(insp_visible)
#define insp_poll INSP_NS(insp_poll)
#define insp_write INSP_NS(insp_write)
#define insp_member_get INSP_NS(insp_member_get)
#define insp_member_set INSP_NS(insp_member_set)
#define insp_identify INSP_NS(insp_identify)
#define insp_spells_restore INSP_NS(insp_spells_restore)
#define insp_teleport INSP_NS(insp_teleport)
#endif

#define INSP_MAP_W 32
#define INSP_MAP_H 32

typedef struct InspPos {
    int valid;                          /* 0: no game (a menu, the intro, between programs) */
    char program[16];                   /* the program running: eob, start, intro ... */
    int level, sub;                     /* sub: EOB2's sub-level (0 elsewhere) */
    int x, y, dir;                      /* the party's square, facing 0 north, 1 east, 2 south, 3 west */
    int wallset;                        /* EOB3: dungeon.wallset, the level's wall shapes' resource; 0 elsewhere */
} InspPos;

/* a square of the map, raw: the wall type on each side (the level's wall mapping classifies them, src/automap/) */
typedef struct InspCell {
    uint8_t wall[4];                    /* by direction */
    uint16_t flags;                     /* bits 0-2: monsters in the square */
    uint16_t items;                     /* the square's items (EOB1 assignedObjects, EOB2 drawObjects), 0: none */
    uint16_t extra;                     /* its INF script offset (EOB1 drawObjects, EOB2 scriptOffset); EOB3: */
                                        /* flags, items, extra are dungeon.lvlobj's three words */
} InspCell;

typedef struct InspMonster {
    int index, type, unit;
    int x, y, pos, dir;                 /* pos: the place within the square (0-3, 4: the middle) */
    int mode, flags;
    int hp, hpmax;
    char name[32];                      /* EOB3: its class's name; EOB1/EOB2: empty (the games name no monster) */
} InspMonster;

typedef struct InspItem {
    int index, type, icon, flags;
    int x, y, pos;                      /* pos 0-3 on the floor, 4-8 in a wall or niche */
    int name_unid, name_id;             /* EOB1/EOB2: ITEM.DAT's names (flags 0x40: identified) */
    char name[32];                      /* EOB3: its class's name */
} InspItem;

typedef struct InspMember {
    int slot, flags;                    /* flags bit 0: present */
    char name[12];
    int hp, hpmax, ac;
    int race_sex, cls, level[3], food;
} InspMember;

typedef struct InspFeature {            /* EOB3: a level object (1000-1999) as it is now */
    int index, x, y, region, decflags;
} InspFeature;

enum {                                  /* insp_poll's events since the last poll */
    INSP_EV_PROGRAM = 1,                /* a program started or ended */
    INSP_EV_LEVEL = 2,
    INSP_EV_MOVED = 4,
    INSP_EV_TURNED = 8
};

void insp_init(const char *game_id);    /* eob1, eob2 */
void insp_program(const char *dos_path);    /* the host starts a program (NULL: it ended) */
int insp_refresh(void);                 /* read the state now; non-zero when a game state is there */
const InspPos *insp_pos(void);
int insp_cell(int x, int y, InspCell *c);   /* 0 outside the map or without a game */
int insp_monsters(InspMonster *out, int max);   /* the level's monsters (slots in use) */
int insp_items(InspItem *out, int max);     /* the items lying on the current level */
int insp_party(InspMember *out, int max);   /* the six slots */
int insp_features(InspFeature *out, int max);   /* EOB3: the level's feature objects; 0 for EOB1/EOB2 */
/* the squares the 3D view shows now, *n of them (EOB3: dungeon.view_X/view_Y where visible[]); 0: the game keeps
   no such list (EOB1/EOB2), the automap works them out */
int insp_visible(int *xs, int *ys, int max);
unsigned insp_poll(void);               /* refresh, then the events (INSP_EV_*) since the last poll */
void insp_write(FILE *f, const char *mark); /* the views as text (tools/inspect/views.py writes the same) */

/* ---- the debug tools (docs/9a-phase6.md A7, section 4.6): changes through the game's own variables, by its rules ---
   Every call returns 0 when it changed the game, -1 when it could not (no game, a refused value, no such tool). */
enum {                                  /* a character's fields */
    INSP_M_HP, INSP_M_HPMAX, INSP_M_FOOD, INSP_M_STR, INSP_M_INT, INSP_M_WIS, INSP_M_DEX, INSP_M_CON, INSP_M_CHA,
    INSP_M_N
};
/* the field's value now (-1000 when there is none) and its range by the game's rules */
int insp_member_get(int slot, int field, int *lo, int *hi);
/* a value inside the range; a statistic sets its current and its maximum, hit points stay at most the maximum */
int insp_member_set(int slot, int field, int value);
/* the items the party carries identified (EOB1/EOB2: flag 40h, the game's own identify) */
int insp_identify(void);
/* the slot's memorised spells ready again, as a rest makes them (EOB1/EOB2: a cast spell's negative number turned
   back; EOB3: spell_cnt from spell_stat) */
int insp_spells_restore(int slot);
/* the party to a square of the current level; the game redraws as after a turn (EOB1/EOB2 sceneUpdateRequired;
   EOB3 kernel.update and plr_update); the caller checks the square is open (src/automap/) */
int insp_teleport(int x, int y);

#endif
