/* SPDX-License-Identifier: GPL-3.0-or-later */
/* model.c: what the automap's model of a level (model.h) has in common for the three games: its text, which
   tools/inspect/levels.py hashes against tests/golden/automap/ (exit criterion A2) and reads for the replay
   consistency check. A row of squares: per square its kind (# solid, . floor, D door, O open door, I illusion) and
   its four faces north east south west (blank open, | wall, d door, ! illusion, + decoration, b button, l lever,
   n niche); then a line per square with features (model.h AM_STAIRS ...): its flags in hex, the level it leads to
   and the square. */
#include <stdio.h>
#include "model.h"

void am_write_text(const AmLevel *lv, void *file)
{
    static const char kc[] = "#.DI";
    static const char fc[] = " |d!+blnm";
    FILE *f = (FILE *)file;
    int x, y, i;
    fprintf(f, "level %d sub %d maze %s wallset %s\n", lv->level, lv->sub, lv->maze, lv->wallset);
    for (y = 0; y < AM_H; y++) {
        char row[AM_W * 6 + 1];
        int n = 0;
        for (x = 0; x < AM_W; x++) {
            const AmCell *c = &lv->c[y * AM_W + x];
            row[n++] = c->kind == AM_DOOR && c->open ? 'O' : kc[c->kind];
            for (i = 0; i < 4; i++)
                row[n++] = fc[c->face[i]];
            row[n++] = ' ';
        }
        row[n - 1] = 0;
        fprintf(f, "%02d %s\n", y, row);
    }
    for (i = 0; i < AM_W * AM_H; i++) {
        const AmCell *c = &lv->c[i];
        if (!c->feat)
            continue;
        fprintf(f, "feat %d,%d %x", i & 31, i >> 5, c->feat);
        if (c->feat & AM_STAIRS)
            fprintf(f, lv->game == 2 ? " level %d.%d" : " level %d", c->to_level, c->to_sub);
        if (c->to_block >= 0)
            fprintf(f, " to %d,%d", c->to_block & 31, (c->to_block >> 5) & 31);
        fputc('\n', f);
    }
}
