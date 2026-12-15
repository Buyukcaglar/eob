/* SPDX-License-Identifier: GPL-3.0-or-later */
/* frontend.h: the launcher and its services (docs/9b-phase7.md sections 4.2-4.5). */
#ifndef EOB_FRONTEND_H
#define EOB_FRONTEND_H

#include <stddef.h>
#include "games.h"

int launcher_main(int argc, char **argv);  /* launcher.c: the launcher's window */
int detect_main(int argc, char **argv);    /* detect.c: eob --detect DIR... */

/* ---- detect.c: what a directory holds (section 4.2) ---------------------------------------------------------- */
typedef struct DetResult {
    char game[8];                       /* eob1, eob2, eob3 */
    char label[64];                     /* the version: "1.1 (GOG, English)" */
    int supported;                      /* playable: a supported version with its required files equal */
    char reason[640];                   /* why not */
    int matched, total;                 /* the version's known files found equal, of its known files */
    int nproblems;
    char problems[512];                 /* the required files missing or changed */
} DetResult;
int detect_dir(const char *dir, DetResult *r);     /* 0: no known game there */
void detect_describe(const DetResult *r, char *out, size_t cap);

/* ---- settings.c: eob.ini beside the executable (section 4.3) ------------------------------------------------- */
#define SET_PATH 1024
#define KEYS_MAX 32
typedef struct KeyRow {                 /* key.<from>=<to>: SDL key names; to "quicksave" is the host's action */
    char from[24], to[24];
} KeyRow;
/* a key scheme (GitHub issue #3): a named set of key rows. Two templates are built in, Original (the games' own
   keys) and WASD; the player's own schemes are eob.ini's [keys.N] sections (name=, key.<from>=<to> rows), shared by
   the three games, each of which chooses one (keys=<name>) */
#define SCHEME_NAME 24
#define SCHEMES_MAX 16
typedef struct KeyScheme {
    char name[SCHEME_NAME];
    KeyRow keys[KEYS_MAX];
    int nkeys;
} KeyScheme;
typedef struct GameSettings {
    char game[SET_PATH];                /* the game's folder ("" not known yet) */
    char save[SET_PATH];                /* the saves' folder: relative to the executable's; "" save/<game> */
    char graphics[8];                   /* vga; EOB1 ega, cga, tandy; EOB2 ega (docs/9c-phase8.md E2) */
    char sound[8];                      /* adlib, off */
    int mouse;                          /* 1: the mouse is used */
    int scale;                          /* the window's size: 320x240 times scale, 1-6 */
    int fullscreen;
    int automap_panel;                  /* 1: the automap's side panel when the window is wider than 4:3 */
    int automap_debug;                  /* 1: the automap's debug tools (docs/9a-phase6.md A7) */
    /* Phase 8 (docs/9c-phase8.md), all off by default */
    char scale_mode[8];                 /* fit (square pixels), integer, aspect (4:3), fill */
    char filter[12];                    /* sharp, smooth, scanlines */
    char rules[64];                     /* EOB1: comma-separated levels, items, npcs, spellnames ("" none) */
    char patch[SET_PATH];               /* EOB1: the Unofficial Patch 1.9.2's folder, which the rules read */
    char music[8];                      /* EOB3: opl, mt32, gm (the latter two: a MIDI device) */
    char midi_device[64];               /* EOB3: the MIDI output's name ("" the system's first) */
    int speed;                          /* the game's speed in percent, 50-200 */
    int high_contrast;                  /* 1: the automap's high-contrast colours */
    int no_flash;                       /* 1: the palette's flashes softened */
    int all_attack;                     /* EOB1/2: the ALL ATTACK button and Space (1, default) */
    int max_stats;                      /* new characters at their race's and class's best (1, default) */
    int no_copy_protection;             /* 1: the manual's word is not asked for (0, default: as the original) */
    char scheme[SCHEME_NAME];           /* keys=: the key scheme's name ("" Original) */
    KeyRow keys[KEYS_MAX];              /* the player's keys (docs/9c-phase8.md E4): the scheme's rows, as
                                           settings_load and settings_resolve put them (old eob.ini files: the
                                           section's own key rows, made a scheme at the load) */
    int nkeys;
    char window[48];                    /* the game's window as it was left: x,y,w,h,max ("" never; winstate.c) */
} GameSettings;

typedef struct Settings {
    GameSettings g[GAME_N];             /* eob1, eob2, eob3 */
    char last[8];                       /* the game the launcher had chosen last */
    int launcher_scale;                 /* the launcher's first window size in halves of 640x400, 2-6 */
    char launcher_window[48];           /* the launcher's window as it was left (as GameSettings.window) */
    KeyScheme schemes[SCHEMES_MAX];     /* the player's own key schemes */
    int nschemes;
    char exe_dir[SET_PATH];
} Settings;

const char *exe_directory(void);                    /* the running executable's directory */
const char *data_directory(void);                   /* where eob.ini and the saves are: the executable's
                                                       directory, or the user's folder (macOS, Linux) */
void settings_defaults(GameSettings *g, const char *id);
/* eob.ini of exe_dir (NULL: data_directory()); the old <game>.ini files there are taken over when eob.ini lacks
   the game's section */
void settings_load(Settings *s, const char *exe_dir);
int settings_save(const Settings *s);               /* 0: written */
GameSettings *settings_game(Settings *s, const char *id);   /* eob3pc is eob3; NULL for an unknown id */
void settings_set_key(GameSettings *g, const char *from, const char *to);
/* ---- the key schemes ---- */
#define SCHEME_TEMPLATES 2
extern const KeyScheme scheme_templates[SCHEME_TEMPLATES];  /* Original, WASD */
/* a scheme by its name (case ignored): a template or the player's; "" and unknown names are Original */
const KeyScheme *settings_scheme(const Settings *s, const char *name);
int settings_scheme_is_template(const KeyScheme *k);
KeyScheme *settings_user_scheme(Settings *s, const char *name);     /* NULL: no such scheme of the player's */
void settings_scheme_set_key(KeyScheme *k, const char *from, const char *to);   /* "" to: the row removed */
/* the games' key rows from their schemes again (after a scheme was changed) */
void settings_resolve(Settings *s);
/* a new scheme of the player's, a copy of base (any scheme), named "<base>'s copy"-like and unique; NULL: full */
KeyScheme *settings_scheme_copy(Settings *s, const KeyScheme *base);
/* 0: renamed (the games that use it follow); -1: the name is empty, taken or a template's */
int settings_scheme_rename(Settings *s, KeyScheme *k, const char *name);
void settings_scheme_delete(Settings *s, KeyScheme *k);    /* its games go back to Original */
/* a folder of the settings as a path: relative ones are the executable's */
void settings_path(const Settings *s, const char *dir, char *out, size_t cap);
/* the saves' folder of a game: save= or save/<game>, beside the executable */
void settings_save_dir(const Settings *s, const char *id, char *out, size_t cap);

/* ---- saves.c: the save slots and the party transfer (section 4.5) ------------------------------------------- */
#define SAVE_MAX 16
typedef struct SaveSlot {
    int slot;                           /* EOB1 0; EOB2 0-5; EOB3 the slot number */
    char file[SET_PATH];                /* the slot's file (EOB3: its first file) */
    char name[64];                      /* the slot's name ("" for EOB1, which has none) */
    char party[6][16];                  /* the characters' names ("" empty) */
    int level;                          /* the party's level (dungeon level), -1 unknown */
    long size;
    char time[24];                      /* the file's time, YYYY-MM-DD HH:MM */
} SaveSlot;
int saves_list(const char *game, const char *save_dir, SaveSlot *out, int max);
/* the slot's files to dir/<game>-<time>/ (backup) or from a DOS installation's directory (import); 0: done */
int saves_backup(const char *game, const char *save_dir, const char *backup_root, char *msg, size_t cap);
int saves_import(const char *game, const char *from_dir, const char *save_dir, char *msg, size_t cap);
int saves_export(const char *game, const char *save_dir, const char *to_dir, char *msg, size_t cap);
int saves_delete(const char *game, const char *save_dir, int slot, char *msg, size_t cap);
/* the party transfer: an EOB1 slot to EOB2 (EOBDATA.SAV) or an EOB2 slot to EOB3 (TRANSFER.SAV); 0: done */
int saves_transfer(const char *from_game, const char *from_file, const char *to_save_dir, char *msg, size_t cap);

#endif
