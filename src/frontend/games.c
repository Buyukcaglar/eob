/* SPDX-License-Identifier: GPL-3.0-or-later */
/* games.c: the games of the one executable (docs/9b-phase7.md section 4.1). The icons are the owner's artwork
   (src/platform/host/res/, tools/port/build.py writes them as resources 11-13; resource 1 is the executable's and
   the launcher's, the three as one picture). */
#include <string.h>
#include "games.h"

const GameInfo game_info[GAME_N] = {
    {"eob1", "Eye of the Beholder 64bit", "Eye of the Beholder", 11},
    {"eob2", "Eye of the Beholder II 64bit", "Eye of the Beholder II: The Legend of Darkmoon", 12},
    {"eob3", "Eye of the Beholder III 64bit", "Eye of the Beholder III: Assault on Myth Drannor", 13},
};

const GameInfo *game_find(const char *id)
{
    int i;
    if (!id)
        return NULL;
    if (!strcmp(id, "eob3pc"))
        id = "eob3";
    for (i = 0; i < GAME_N; i++)
        if (!strcmp(game_info[i].id, id))
            return &game_info[i];
    return NULL;
}

const char *game_caption(const char *id)
{
    const GameInfo *g = game_find(id);
    return g ? g->caption : LAUNCHER_CAPTION;
}

int game_icon(const char *id)
{
    const GameInfo *g = game_find(id);
    return g ? g->icon : 1;
}
