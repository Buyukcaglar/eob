/* SPDX-License-Identifier: GPL-3.0-or-later */
/* amtool: the automap's model of a level as text (docs/9a-phase6.md WP5; tools/inspect/levels.py).

     amtool GAME GAMEDIR LEVEL [SUB] [--walls FILE] [--objects FILE]     GAME 1, 2 or 3

   --walls (EOB1, EOB2): the live walls instead of the MAZ's (an inspector view's rows): 32 lines of 32 words, each a
   square's four wall types in hex (8 digits, north east south west), whitespace between.
   --objects (EOB3): the level's objects as they are now, a line each: index x y region decflags (decimal). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "model.h"

static int read_walls(const char *path, uint8_t walls[AM_W * AM_H][4])
{
    FILE *f = fopen(path, "r");
    int i, k;
    if (!f)
        return -1;
    for (i = 0; i < AM_W * AM_H; i++) {
        unsigned v;
        if (fscanf(f, "%8x", &v) != 1) {
            fclose(f);
            return -1;
        }
        for (k = 0; k < 4; k++)                                 /* the bytes in file order: north first */
            walls[i][k] = (uint8_t)(v >> (24 - 8 * k));
    }
    fclose(f);
    return 0;
}

int main(int argc, char **argv)
{
    static AmLevel lv;
    static uint8_t walls[AM_W * AM_H][4];
    static Am3Live live[2000];
    const char *wpath = NULL, *opath = NULL, *pos[4] = { 0 };
    int i, np = 0, nlive = 0;
    for (i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--walls") && i + 1 < argc)
            wpath = argv[++i];
        else if (!strcmp(argv[i], "--objects") && i + 1 < argc)
            opath = argv[++i];
        else if (np < 4)
            pos[np++] = argv[i];
    }
    if (np < 3) {
        fprintf(stderr, "usage: amtool GAME GAMEDIR LEVEL [SUB] [--walls FILE] [--objects FILE]\n");
        return 2;
    }
    if (opath) {
        FILE *f = fopen(opath, "r");
        Am3Live *o = live;
        if (!f) {
            fprintf(stderr, "amtool: cannot read the objects in %s\n", opath);
            return 1;
        }
        while (nlive < 2000 && fscanf(f, "%d %d %d %d %d", &o->index, &o->x, &o->y, &o->region, &o->decflags) == 5)
            o = &live[++nlive];
        fclose(f);
    }
    if (atoi(pos[0]) == 3 ? am_load_eob3(&lv, pos[1], atoi(pos[2]), opath ? live : NULL, nlive)
                          : am_load_eob12(&lv, atoi(pos[0]), pos[1], atoi(pos[2]), np > 3 ? atoi(pos[3]) : 0)) {
        fprintf(stderr, "amtool: cannot read level %s of %s\n", pos[2], pos[1]);
        return 1;
    }
    if (wpath) {
        if (read_walls(wpath, walls)) {
            fprintf(stderr, "amtool: cannot read the walls in %s\n", wpath);
            return 1;
        }
        am_set_walls(&lv, (const uint8_t(*)[4])walls);
    }
    am_write_text(&lv, stdout);
    return 0;
}
