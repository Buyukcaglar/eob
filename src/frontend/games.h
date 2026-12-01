/* SPDX-License-Identifier: GPL-3.0-or-later */
/* games.h: the games of the one executable (docs/9b-phase7.md section 4.1): ids, window captions, titles, icons. */
#ifndef EOB_GAMES_H
#define EOB_GAMES_H

#define GAME_N 3                        /* eob1, eob2, eob3 */

typedef struct GameInfo {
    const char *id;                     /* eob1, eob2, eob3 */
    const char *caption;                /* the window's title: "Eye of the Beholder 64bit" ... */
    const char *title;                  /* the game's full name */
    int icon;                           /* the executable's icon resource (Windows) */
} GameInfo;

extern const GameInfo game_info[GAME_N];

const GameInfo *game_find(const char *id);  /* NULL for an unknown id; eob3pc is eob3 */
const char *game_caption(const char *id);   /* the launcher's caption for "launcher" or an unknown id */
int game_icon(const char *id);              /* 1 (the launcher's) for "launcher" or an unknown id */

#define LAUNCHER_CAPTION "Eye of the Beholder Trilogy 64bit"

#endif
