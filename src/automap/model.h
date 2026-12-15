/* SPDX-License-Identifier: GPL-3.0-or-later */
/* model.h: the automap's model of a level (docs/9a-phase6.md section 4.2): per square what it is, per face what the
   party sees there, and what the level's scripts do when the party steps on it. Built from the game's own data:
   EOB1/EOB2 the level's MAZ (the walls of each square), the wall types' flags and special types (the executable's
   preset tables and the INF's wall mapping) and the INF's trigger scripts, scanned for what they do (eob12.c); the
   live walls (doors opened, walls moved) come from the inspector. EOB3 from the level's map (dungeon.lvlmap) and
   the level's objects by class (eob3.c). */
#ifndef AUTOMAP_MODEL_H
#define AUTOMAP_MODEL_H

#include <stdint.h>

#define AM_W 32
#define AM_H 32

enum {                                  /* a square */
    AM_SOLID,                           /* walls on every side */
    AM_FLOOR,
    AM_DOOR,                            /* a door in the square (open or closed: AmCell.open) */
    AM_ILLUSION                         /* looks like a wall, can be walked through */
};

enum {                                  /* a face: the side of a square as the party sees it from the next one */
    AM_F_OPEN,                          /* nothing there */
    AM_F_WALL,
    AM_F_DOOR,
    AM_F_ILLUSION,
    AM_F_DECOR,                         /* a wall with a decoration */
    AM_F_BUTTON,                        /* a button that works a door (special type 1) or a clickable shape (2) */
    AM_F_LEVER,                         /* special types 3 (on) and 4 (off) */
    AM_F_NICHE,                         /* special type 10: a niche items can be put into */
    AM_F_NFACE
};

enum {                                  /* what the level's scripts do there (AmCell.feat) */
    AM_STAIRS = 1,                      /* the party goes to another level (to_level, to_block) */
    AM_TELEPORT = 2,                    /* the party is moved on this level (to_block) */
    AM_PLATE = 4,                       /* stepping on it or leaving it changes walls or doors */
    AM_TRIGGER = 8,                     /* a script runs when the party enters (anything else) */
    AM_ITEM_TRIGGER = 16,               /* a script runs when an item is put or taken there */
    AM_MESSAGE = 32,                    /* a script prints a message */
    AM_SPINNER = 64,                    /* a script turns the party */
    AM_DAMAGE = 128,                    /* a script hurts the party */
    AM_PIT = 256                        /* AM_STAIRS down onto the same square: a pit */
};

typedef struct AmCell {
    uint8_t kind, open;                 /* open: an open door */
    uint8_t face[4];                    /* by direction (0 north, 1 east, 2 south, 3 west) */
    uint8_t wall[4];                    /* the wall types, raw */
    uint16_t feat;
    int8_t to_level, to_sub;            /* AM_STAIRS: the level (-1 none) and EOB2's sub-level */
    int16_t to_block;                   /* AM_STAIRS, AM_TELEPORT: the square (y * 32 + x), -1 none */
} AmCell;

typedef struct AmLevel {
    int game, level, sub;               /* game 1, 2, 3 */
    char maze[16], wallset[16], palette[16]; /* palette: optional EOB2 override; empty uses the wall set */
    AmCell c[AM_W * AM_H];
    /* the wall types: flags (wllWallFlags), special type, whether a decoration is mapped to it */
    uint8_t wflags[256];
    int8_t wspecial[256];
    uint8_t wdecor[256];
    uint8_t wvmp[256];                  /* raw wall type -> view set, owned by this level (including browsing) */
} AmLevel;

/* EOB1/EOB2 (eob12.c): the level from the game's files in dir; 0 on success. sub: EOB2's sub-level (0). */
int am_load_eob12(AmLevel *lv, int game, const char *dir, int level, int sub);
/* EOB3 (eob3.c): the level from EYE.RES's map and the starting objects (dir/SAVEGAME/LVLnn_00.BIN); 0 on success.
   live (NULL: none): the objects as they are now (an inspector's view), by index; the starting objects not among them
   are gone. */
typedef struct Am3Live {
    int index, x, y, region, decflags;
} Am3Live;
int am_load_eob3(AmLevel *lv, const char *dir, int level, const Am3Live *live, int nlive);
void am3_free(void);
/* Shared, read-only resource cache. ord >= 0 selects an ordinal; otherwise name selects its ROED entry.
   A returned pointer/name lasts until a different directory is opened or am3_free is called. */
const uint8_t *am3_resource(const char *dir, int ord, const char *name, uint32_t *size, const char **res_name);
/* EOB3 from any objects (the game's): the map (dungeon.lvlmap's bytes), then each feature object */
typedef struct Am3Object {
    const char *name;                   /* the class */
    const char *base;                   /* its ancestor right below features (doors, teleporters, ...), or name */
    int x, y, lvl, region, decflags;
    int dest_x, dest_y, dest_lvl;       /* teleporters, -1 otherwise */
} Am3Object;
void am3_begin(AmLevel *lv, int level, const uint8_t lvlmap[AM_W * AM_H]);
void am3_object(AmLevel *lv, const Am3Object *o);
/* the squares classified again from walls (the live ones: an inspector's InspCell walls), keeping the features */
void am_set_walls(AmLevel *lv, const uint8_t walls[AM_W * AM_H][4]);
/* the level as text, one line per row and a list of the features (tools/inspect/levels.py hashes it) */
void am_write_text(const AmLevel *lv, void *file);

#endif
