/* SPDX-License-Identifier: GPL-3.0-or-later */
/* launcher.c: the launcher of the one executable (docs/9b-phase7.md section 4.4): `eob` without --play.

   Four pages over the three games: Games (each game's folder, what detect.c found there, Play), Settings (eob.ini's
   section of a game: graphics, sound, mouse, window, the automap), Saves (the slots, backup, import from and export
   to a DOS installation, delete) and Transfer (a party from EOB1 to EOB2, from EOB2 to EOB3). Drawn by our own code
   (ui.c: round shapes, the two faces of Source Sans 3, pictures) into a frame of the window's own pixels, laid out
   on 960x600 units that grow with the window; shown in an SDL3 window; keyboard (arrows, Enter, Tab, Esc, letters)
   and mouse (click, double click on a game, wheel). The Games page is three cards, each with the game's title
   picture read from the player's own game folder (covers.c) or, without one, the game's icon. A game runs in a
   child process, `eob --play <game>`; the launcher's window hides until it ends.

   Options: --settings-dir DIR (eob.ini and the relative folders there instead of the executable's: tests),
   --launcher-script FILE --launcher-shots DIR (no window, a 960x600 frame: the script's lines "key NAME",
   "click X Y", "pick PATH"
   (the folder a dialog would give), "clear" (the message line), "shot NAME" (DIR/NAME.png), "end"; Play only prints
   what it would run; tools/frontend/launcher_ui.py runs it in the settings' directory). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <dirent.h>
#endif
#include <SDL3/SDL.h>
#include "frontend.h"
#include "../automap/draw.h"
#include "ui.h"
#include "../platform/host/winstate.h"

#define LW 960                          /* the layout's units: the window's first size and the scripted frame */
#define LH 600

/* colours (ARGB) */
#define C_BG 0xFF0F1117u                /* the window, top; C_BG1 at its bottom */
#define C_BG1 0xFF181B24u
#define C_BAR 0xFF12141Bu               /* the bars at the top and the bottom */
#define C_PANEL 0xFF1C2029u
#define C_SEL 0xFF262D3Au
#define C_HOVER 0xFF212631u
#define C_EDGE 0xFF2E3542u
#define C_EDGE_HI 0xFF465064u
#define C_TEXT 0xFFECE8DDu
#define C_DIM 0xFF9AA1ADu
#define C_FAINT 0xFF6B7280u
#define C_GOLD 0xFFE2B55Au
#define C_GOLD_HI 0xFFF2CB78u
#define C_INK 0xFF17130Au               /* text on gold */
#define C_OK 0xFF6FCF8Eu
#define C_BAD 0xFFE8806Eu

enum { P_GAMES, P_SETTINGS, P_SAVES, P_TRANSFER, P_N };
static const char *const page_names[P_N] = {"Games", "Settings", "Saves", "Transfer"};

enum {                                  /* actions of the clickable places */
    A_PAGE = 1, A_GAME, A_PLAY, A_FOLDER, A_FIND, A_ROW, A_CHANGE, A_BACKUP, A_IMPORT, A_EXPORT, A_DELETE,
    A_OPEN, A_TRANSFER, A_QUIT
};

typedef struct { int x, y, w, h, action, arg; } Hit;

enum { PICK_NONE, PICK_GAME_FOLDER, PICK_FIND, PICK_IMPORT, PICK_EXPORT, PICK_PATCH };

static struct {
    Settings set;
    const char *set_dir;                /* --settings-dir, or NULL: the executable's */
    DetResult det[GAME_N];
    int known[GAME_N];                  /* detect_dir found the game in its folder */
    int game, page, row;
    char msg[640];
    uint32_t msg_color;
    SaveSlot slots[SAVE_MAX];
    int nslots;
    SaveSlot from1[SAVE_MAX], from2[SAVE_MAX];  /* the transfer's EOB1 and EOB2 slots */
    int nfrom1, nfrom2;
    int confirm;                        /* Delete pressed once on this slot: +1 */
    int keys;                           /* the Settings page shows the game's keys (docs/9c-phase8.md E4) */
    int capture;                        /* waiting for a key: CAP_ */
    char cap_from[24];                  /* the player's key of the row being made */
    char cap_name[SCHEME_NAME];         /* the key scheme's name being typed (CAP_NAME) */
    int del_scheme;                     /* Delete this scheme chosen once on this row: +1 */
    int top;                            /* the first row shown (the settings and the saves scroll) */
    float s;                            /* pixels per layout unit */
    int ox, oy;                         /* where the 960x600 units start in the frame */
    int mx, my;                         /* the mouse in the frame (-1: none) */
    UiImage icon[ASSET_ICONS];          /* the games' icons and the launcher's (the assets file) */
    UiImage cover[GAME_N];              /* the games' title pictures (covers.c); px NULL: none */
    UiImage cover_fit[GAME_N];          /* scaled to the cards */
    Hit hits[96];
    int nhits;
    int quit;
    int scripted;
    int pick;                           /* a folder dialog is open for this (PICK_) */
    SDL_AtomicInt picked;               /* the dialog's thread has put the folder in pick_path */
    char pick_path[SET_PATH];
    SDL_Process *child;
    int child_game;
} L;

/* ---- the state ---------------------------------------------------------------------------------------------- */
static void say(uint32_t color, const char *fmt, const char *a)
{
    snprintf(L.msg, sizeof L.msg, fmt, a ? a : "");
    L.msg_color = color;
}

static GameSettings *gs(int i)
{
    return &L.set.g[i];
}

static void save_settings(void)
{
    if (settings_save(&L.set))
        say(C_BAD, "eob.ini could not be written in %s.", L.set.exe_dir);
}

static void detect_game(int i)
{
    char dir[SET_PATH];
    L.known[i] = 0;
    if (!gs(i)->game[0])
        return;
    settings_path(&L.set, gs(i)->game, dir, sizeof dir);
    L.known[i] = detect_dir(dir, &L.det[i]) && !strcmp(L.det[i].game, game_info[i].id);
}

/* the game's title picture from its folder, for its card */
static void load_cover(int i)
{
    static uint32_t px[COVER_W * COVER_H];
    char dir[SET_PATH];
    ui_image_free(&L.cover[i]);
    ui_image_free(&L.cover_fit[i]);
    if (!L.known[i])
        return;
    settings_path(&L.set, gs(i)->game, dir, sizeof dir);
    if (cover_load(i, dir, px) && (L.cover[i].px = (uint32_t *)malloc(sizeof px)) != NULL) {
        memcpy(L.cover[i].px, px, sizeof px);
        L.cover[i].w = COVER_W;
        L.cover[i].h = COVER_H;
    }
}

static void save_dir_of(int i, char *out, size_t cap)
{
    settings_save_dir(&L.set, game_info[i].id, out, cap);
}

static void load_slots(void)
{
    char dir[SET_PATH];
    save_dir_of(L.game, dir, sizeof dir);
    L.nslots = saves_list(game_info[L.game].id, dir, L.slots, SAVE_MAX);
    save_dir_of(0, dir, sizeof dir);
    L.nfrom1 = saves_list("eob1", dir, L.from1, SAVE_MAX);
    save_dir_of(1, dir, sizeof dir);
    L.nfrom2 = saves_list("eob2", dir, L.from2, SAVE_MAX);
    L.confirm = 0;
}

/* the subdirectories of dir */
static int subdirs(const char *dir, char out[][SET_PATH], int max)
{
    int n = 0;
#ifdef _WIN32
    char pat[SET_PATH + 8];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    snprintf(pat, sizeof pat, "%s\\*", dir);
    if ((h = FindFirstFileA(pat, &fd)) == INVALID_HANDLE_VALUE)
        return 0;
    do
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && fd.cFileName[0] != '.' && n < max)
            snprintf(out[n++], SET_PATH, "%s/%s", dir, fd.cFileName);
    while (FindNextFileA(h, &fd));
    FindClose(h);
#else
    DIR *d = opendir(dir);
    struct dirent *e;
    struct stat st;
    if (!d)
        return 0;
    while ((e = readdir(d)) != NULL && n < max)
        if (e->d_name[0] != '.') {
            snprintf(out[n], SET_PATH, "%s/%s", dir, e->d_name);
            if (stat(out[n], &st) == 0 && (st.st_mode & S_IFDIR))
                n++;
        }
    closedir(d);
#endif
    return n;
}

/* a game found in dir for a game whose folder is not playable yet: taken; returns how many were taken */
static int take_dir(const char *dir)
{
    DetResult r;
    int i, taken = 0;
    if (!detect_dir(dir, &r))
        return 0;
    for (i = 0; i < GAME_N; i++)
        if (!strcmp(r.game, game_info[i].id) && (!L.known[i] || (!L.det[i].supported && r.supported))) {
            snprintf(gs(i)->game, sizeof gs(i)->game, "%s", dir);
            L.det[i] = r;
            L.known[i] = 1;
            load_cover(i);
            taken++;
        }
    return taken;
}

/* dir and its subdirectories, two levels down (a GOG folder of several games, a CD's copy) */
static int find_games(const char *dir, int depth)
{
    static char sub[3][64][SET_PATH];
    int n, i, taken = take_dir(dir);
    if (depth >= 2)
        return taken;
    n = subdirs(dir, sub[depth], 64);
    for (i = 0; i < n; i++)
        taken += find_games(sub[depth][i], depth + 1);
    return taken;
}

/* at the start, for the games without a playable folder: GOG's usual places */
static void find_known_places(void)
{
    static const char *const roots[] = {"C:/GOG Games", "C:/Program Files (x86)/GOG Galaxy/Games",
                                        "C:/Program Files/GOG Galaxy/Games", "D:/GOG Games"};
    size_t k;
    int i, all = 1;
    for (i = 0; i < GAME_N; i++)
        all &= L.known[i] && L.det[i].supported;
    if (all || L.scripted)
        return;
    for (k = 0; k < sizeof roots / sizeof roots[0]; k++) {
        struct stat st;
        if (stat(roots[k], &st) == 0 && (st.st_mode & S_IFDIR) && find_games(roots[k], 0))
            save_settings();
    }
}

/* ---- actions -------------------------------------------------------------------------------------------------- */
static void SDLCALL folder_chosen(void *ud, const char *const *files, int filter)
{
    (void)ud;
    (void)filter;
    if (files && files[0])
        snprintf(L.pick_path, sizeof L.pick_path, "%s", files[0]);
    else
        L.pick_path[0] = 0;
    SDL_SetAtomicInt(&L.picked, 1);
}

static SDL_Window *win;

static void ask_folder(int purpose)
{
    L.pick = purpose;
    L.pick_path[0] = 0;
    SDL_SetAtomicInt(&L.picked, 0);
    if (!L.scripted)
        SDL_ShowOpenFolderDialog(folder_chosen, NULL, win, NULL, false);
}

static void folder_done(const char *path)
{
    char dir[SET_PATH], msg[640];
    int purpose = L.pick;
    L.pick = PICK_NONE;
    if (!path[0])
        return;
    if (purpose == PICK_GAME_FOLDER) {
        DetResult r;
        if (!detect_dir(path, &r)) {
            say(C_BAD, "No game of the three was found in %s.", path);
            return;
        }
        if (strcmp(r.game, game_info[L.game].id)) {
            const GameInfo *g = game_find(r.game);
            snprintf(msg, sizeof msg, "%s holds %s, which now has this folder.", path, g ? g->title : r.game);
            snprintf(gs((int)(g - game_info))->game, SET_PATH, "%s", path);
            detect_game((int)(g - game_info));
            load_cover((int)(g - game_info));
            save_settings();
            say(C_GOLD, "%s", msg);
            return;
        }
        snprintf(gs(L.game)->game, SET_PATH, "%s", path);
        detect_game(L.game);
        load_cover(L.game);
        save_settings();
        detect_describe(&L.det[L.game], msg, sizeof msg);
        say(L.det[L.game].supported ? C_OK : C_BAD, "%s", msg);
    } else if (purpose == PICK_PATCH) {
        DetResult r;
        if (!detect_dir(path, &r) || strcmp(r.game, "eob1") || !strstr(r.label, "Unofficial Patch")) {
            say(C_BAD, "The Unofficial Patch 1.9.2 was not found in %s.", path);
            return;
        }
        snprintf(gs(0)->patch, SET_PATH, "%s", path);
        save_settings();
        say(C_OK, "The rules read the patch's files from %s.", path);
    } else if (purpose == PICK_FIND) {
        int n = find_games(path, 0);
        if (n) {
            save_settings();
            snprintf(msg, sizeof msg, "%d game%s found in %s.", n, n > 1 ? "s" : "", path);
            say(C_OK, "%s", msg);
        } else
            say(C_BAD, "No game that needs a folder was found in %s.", path);
    } else if (purpose == PICK_IMPORT || purpose == PICK_EXPORT) {
        int rc;
        save_dir_of(L.game, dir, sizeof dir);
        rc = purpose == PICK_IMPORT ? saves_import(game_info[L.game].id, path, dir, msg, sizeof msg)
                                    : saves_export(game_info[L.game].id, dir, path, msg, sizeof msg);
        say(rc ? C_BAD : C_OK, "%s", msg);
        load_slots();
    }
}

static void play(int i)
{
    char exe[SET_PATH + 16];
    const char *args[4];
    if (!L.known[i]) {
        say(C_BAD, "Choose the game's folder first (F).", NULL);
        return;
    }
    if (!L.det[i].supported) {
        say(C_BAD, "This version cannot be played: %s", L.det[i].reason);
        return;
    }
    snprintf(L.set.last, sizeof L.set.last, "%s", game_info[i].id);
    save_settings();
    if (L.scripted) {
        printf("launcher: play %s\n", game_info[i].id);
        say(C_OK, "Started %s.", game_info[i].title);
        return;
    }
#ifdef _WIN32
    snprintf(exe, sizeof exe, "%s\\eob.exe", exe_directory());
#else
    snprintf(exe, sizeof exe, "%s/eob", exe_directory());
#endif
    args[0] = exe;
    args[1] = "--play";
    args[2] = game_info[i].id;
    args[3] = NULL;
    L.child = SDL_CreateProcess(args, false);
    if (!L.child) {
        say(C_BAD, "The game could not be started: %s", SDL_GetError());
        return;
    }
    L.child_game = i;
    SDL_HideWindow(win);
}

static void open_folder(const char *dir)
{
    char url[SET_PATH + 16];
    size_t i;
    if (L.scripted)
        return;
    snprintf(url, sizeof url, "file:///%s", dir);
    for (i = 0; url[i]; i++)
        if (url[i] == '\\')
            url[i] = '/';
    SDL_OpenURL(url);
}

static void do_transfer(int row);

/* the settings' rows of a game (docs/9b-phase7.md section 4.3, docs/9c-phase8.md) */
enum {
    S_GRAPHICS, S_SOUND, S_MUSIC, S_MOUSE, S_SCALE, S_SCALEMODE, S_FILTER, S_FULL, S_SPEED, S_PANEL, S_CONTRAST,
    S_FLASH, S_ALLATTACK, S_MAXSTATS, S_COPYPROT, S_DEBUG, S_RULE_LEVELS, S_RULE_ITEMS, S_RULE_NPCS, S_RULE_SPELLS, S_PATCH,
    S_KEYS, S_FOLDER, S_SAVES, S_N
};
static const char *const rule_names[4] = {"levels", "items", "npcs", "spellnames"};
enum { CAP_NONE, CAP_FROM, CAP_TO, CAP_QUICK, CAP_NAME };
#define SHOWN 12                        /* settings rows on the page at once */
#define SAVES_SHOWN 6                   /* save slots on the page at once */

/* the rows the game has, in order */
static int setting_rows(int game, int *out)
{
    int n = 0, r;
    for (r = 0; r < S_N; r++) {
        if (r == S_MUSIC && game != 2)
            continue;
        if (r == S_ALLATTACK && game != 0 && game != 1)      /* EOB3 has its own */
            continue;
        if ((r >= S_RULE_LEVELS && r <= S_PATCH) && game != 0)
            continue;
        out[n++] = r;
    }
    return n;
}

static int setting_row(int i)
{
    int rows[S_N], n = setting_rows(L.game, rows);
    return i >= 0 && i < n ? rows[i] : -1;
}

static int has_rule(const GameSettings *g, const char *name)
{
    const char *s = g->rules;
    size_t n = strlen(name);
    while (*s) {
        while (*s == ',' || *s == ' ')
            s++;
        if (!strncmp(s, name, n) && (s[n] == 0 || s[n] == ',' || s[n] == ' '))
            return 1;
        while (*s && *s != ',')
            s++;
    }
    return 0;
}

static void toggle_rule(GameSettings *g, int k)
{
    char out[64] = "";
    int i, on;
    for (i = 0; i < 4; i++) {
        on = has_rule(g, rule_names[i]);
        if (i == k)
            on = !on;
        if (on) {
            size_t n = strlen(out);
            snprintf(out + n, sizeof out - n, "%s%s", n ? "," : "", rule_names[i]);
        }
    }
    snprintf(g->rules, sizeof g->rules, "%s", out);
}

/* a value of a list, one step on */
static void cycle(char *v, size_t cap, const char *const *list, int n, int dir)
{
    int i;
    for (i = 0; i < n && strcmp(v, list[i]); i++)
        ;
    i = i == n ? 0 : (i + (dir < 0 ? n - 1 : 1)) % n;
    snprintf(v, cap, "%s", list[i]);
}

static void change_setting(int i, int dir)
{
    static const char *const modes[] = {"fit", "integer", "aspect", "fill"};
    static const char *const filters[] = {"sharp", "smooth", "scanlines"};
    static const char *const gfx1[] = {"vga", "ega", "cga", "tandy"};
    static const char *const gfx2[] = {"vga", "ega"};
    GameSettings *g = gs(L.game);
    char path[SET_PATH];
    int row = setting_row(i);
    switch (row) {
    case S_GRAPHICS:
        if (L.game == 2) {
            say(C_DIM, "Eye of the Beholder III has VGA only.", NULL);
            return;
        }
        if (L.game == 0)
            cycle(g->graphics, sizeof g->graphics, gfx1, 4, dir);
        else
            cycle(g->graphics, sizeof g->graphics, gfx2, 2, dir);
        break;
    case S_SOUND:
        snprintf(g->sound, sizeof g->sound, "%s", strcmp(g->sound, "off") ? "off" : "adlib");
        break;
    case S_MUSIC: {
        static const char *const musics[3] = {"opl", "mt32", "gm"};
        cycle(g->music, sizeof g->music, musics, 3, dir);
        break;
    }
    case S_MOUSE:
        if (L.game == 2) {
            say(C_DIM, "Eye of the Beholder III always uses the mouse.", NULL);
            return;
        }
        g->mouse = !g->mouse;
        break;
    case S_SCALE: {
        int wx, wy;
        g->scale += dir < 0 ? -1 : 1;
        if (g->scale < 1)
            g->scale = 6;
        if (g->scale > 6)
            g->scale = 1;
        /* the size the window was left with gives way to the one chosen here; its place stays */
        if (sscanf(g->window, "%d,%d", &wx, &wy) == 2)
            snprintf(g->window, sizeof g->window, "%d,%d,0,0,0", wx, wy);
        break;
    }
    case S_SCALEMODE: cycle(g->scale_mode, sizeof g->scale_mode, modes, 4, dir); break;
    case S_FILTER: cycle(g->filter, sizeof g->filter, filters, 3, dir); break;
    case S_FULL: g->fullscreen = !g->fullscreen; break;
    case S_SPEED:
        g->speed += dir < 0 ? -25 : 25;
        if (g->speed < 50)
            g->speed = 200;
        if (g->speed > 200)
            g->speed = 50;
        break;
    case S_PANEL: g->automap_panel = !g->automap_panel; break;
    case S_CONTRAST: g->high_contrast = !g->high_contrast; break;
    case S_FLASH: g->no_flash = !g->no_flash; break;
    case S_ALLATTACK: g->all_attack = !g->all_attack; break;
    case S_MAXSTATS: g->max_stats = !g->max_stats; break;
    case S_COPYPROT: g->no_copy_protection = !g->no_copy_protection; break;
    case S_DEBUG: g->automap_debug = !g->automap_debug; break;
    case S_RULE_LEVELS: case S_RULE_ITEMS: case S_RULE_NPCS: case S_RULE_SPELLS:
        toggle_rule(g, row - S_RULE_LEVELS);
        if (g->rules[0] && !g->patch[0]) {
            save_settings();
            say(C_GOLD, "The rules read the Unofficial Patch 1.9.2's files: choose its folder (Patch folder).", NULL);
            return;
        }
        save_settings();
        say(C_DIM, "Saved; the rules apply to the game's next start (best chosen before a new game).", NULL);
        return;
    case S_PATCH:
        ask_folder(PICK_PATCH);
        return;
    case S_KEYS:
        L.keys = 1;
        L.row = 0;
        L.top = 0;
        L.capture = CAP_NONE;
        return;
    case S_FOLDER:
        ask_folder(PICK_GAME_FOLDER);
        return;
    case S_SAVES:
        save_dir_of(L.game, path, sizeof path);
        open_folder(path);
        return;
    default:
        return;
    }
    save_settings();
    say(C_DIM, "Saved in eob.ini; the game uses it the next time it starts.", NULL);
}

/* the Keys page (docs/9c-phase8.md E4, the key schemes of GitHub issue #3): the game's key scheme (a template,
   Original or WASD, or one of the player's, shared by the three games), its rows, Add a key, the quick-save key,
   New scheme, and for a scheme of the player's Rename and Delete. A template is not changed: a change to it is made
   in a copy, which the game then uses. */
enum { KR_SCHEME, KR_KEY, KR_ADD, KR_QUICK, KR_NEW, KR_RENAME, KR_DELETE, KR_NONE };

static const KeyScheme *cur_scheme(void)
{
    return settings_scheme(&L.set, gs(L.game)->scheme);
}

static int key_rows(void)
{
    const KeyScheme *k = cur_scheme();
    return 1 + k->nkeys + (settings_scheme_is_template(k) ? 3 : 5);
}

/* what row is; *index: the scheme's row of a KR_KEY */
static int key_row_kind(int row, int *index)
{
    static const int tail[] = {KR_ADD, KR_QUICK, KR_NEW, KR_RENAME, KR_DELETE};
    const KeyScheme *k = cur_scheme();
    if (row == 0)
        return KR_SCHEME;
    if (--row < k->nkeys) {
        if (index)
            *index = row;
        return KR_KEY;
    }
    row -= k->nkeys;
    return row < (settings_scheme_is_template(k) ? 3 : 5) ? tail[row] : KR_NONE;
}

static const char *quick_key(const GameSettings *g)
{
    int i;
    for (i = 0; i < g->nkeys; i++)
        if (!SDL_strcasecmp(g->keys[i].to, "quicksave"))
            return g->keys[i].from;
    return "F12";
}

/* the scheme saved and its games' rows made again */
static void keys_changed(const char *fmt, const char *a)
{
    L.msg[0] = 0;
    settings_resolve(&L.set);
    save_settings();                    /* says why when eob.ini cannot be written */
    if (!L.msg[0])
        say(C_OK, fmt, a);
}

/* the game's scheme to be changed: the player's own, or a copy of the template the game uses, which it then uses */
static KeyScheme *editable_scheme(void)
{
    GameSettings *g = gs(L.game);
    const KeyScheme *k = cur_scheme();
    KeyScheme *c;
    if (!settings_scheme_is_template(k))
        return settings_user_scheme(&L.set, k->name);
    if ((c = settings_scheme_copy(&L.set, k)) == NULL) {
        say(C_BAD, "There are as many key schemes as there can be: delete one first.", NULL);
        return NULL;
    }
    snprintf(g->scheme, sizeof g->scheme, "%s", c->name);
    return c;
}

/* the next (dir 1) or the previous scheme for the game: the templates, then the player's */
static void cycle_scheme(int dir)
{
    GameSettings *g = gs(L.game);
    const KeyScheme *k = cur_scheme();
    int n = SCHEME_TEMPLATES + L.set.nschemes, i;
    i = settings_scheme_is_template(k) ? (int)(k - scheme_templates) :
        SCHEME_TEMPLATES + (int)(k - L.set.schemes);
    i = (i + dir + n) % n;
    k = i < SCHEME_TEMPLATES ? &scheme_templates[i] : &L.set.schemes[i - SCHEME_TEMPLATES];
    snprintf(g->scheme, sizeof g->scheme, "%s", i == 0 ? "" : k->name);
    keys_changed("Keys: %s. Saved in eob.ini; the game uses it the next time it starts.", k->name);
}

static void key_row_action(int row)
{
    const KeyScheme *k = cur_scheme();
    char text[SCHEME_NAME + 64];
    KeyScheme *c;
    int kind = key_row_kind(row, NULL);
    if (kind != KR_DELETE)
        L.del_scheme = 0;
    switch (kind) {
    case KR_SCHEME:
        cycle_scheme(1);
        return;
    case KR_KEY:
        say(C_DIM, settings_scheme_is_template(k) ? "Del removes this key (in a copy of the template, which this "
            "game then uses)." : "Del removes this key.", NULL);
        return;
    case KR_ADD:
        L.capture = CAP_FROM;
        say(C_GOLD, "Press the key you want to use (Esc: cancel).", NULL);
        return;
    case KR_QUICK:
        L.capture = CAP_QUICK;
        say(C_GOLD, "Press the key for the quick-save (Esc: cancel).", NULL);
        return;
    case KR_NEW:
        snprintf(text, sizeof text, "%s", k->name);
        if ((c = settings_scheme_copy(&L.set, k)) == NULL) {
            say(C_BAD, "There are as many key schemes as there can be: delete one first.", NULL);
            return;
        }
        snprintf(gs(L.game)->scheme, sizeof gs(L.game)->scheme, "%s", c->name);
        keys_changed("New key scheme %s, used by this game; Rename gives it your name.", c->name);
        return;
    case KR_RENAME:
        snprintf(L.cap_name, sizeof L.cap_name, "%s", k->name);
        L.capture = CAP_NAME;
        say(C_GOLD, "Type the scheme's name, then Enter (Esc: cancel).", NULL);
        return;
    case KR_DELETE:
        if (L.del_scheme != row + 1) {
            L.del_scheme = row + 1;
            say(C_GOLD, "Choose Delete again to delete %s (the games that use it go back to Original).", k->name);
            return;
        }
        L.del_scheme = 0;
        snprintf(text, sizeof text, "%s", k->name);
        if ((c = settings_user_scheme(&L.set, text)) != NULL)
            settings_scheme_delete(&L.set, c);
        L.row = 0;
        keys_changed("Deleted %s.", text);
        return;
    default:
        return;
    }
}

/* Del on the Keys page: the key's row removed */
static void key_row_delete(int row)
{
    const KeyScheme *k = cur_scheme();
    KeyScheme *e;
    char from[24];
    int i;
    if (key_row_kind(row, &i) != KR_KEY)
        return;
    snprintf(from, sizeof from, "%s", k->keys[i].from);
    L.msg[0] = 0;
    if ((e = editable_scheme()) == NULL)
        return;
    settings_scheme_set_key(e, from, "");
    if (settings_scheme_is_template(k)) {
        snprintf(L.cap_name, sizeof L.cap_name, "%s", e->name);
        keys_changed("Removed, in %s (a copy of the template), which this game now uses.", L.cap_name);
    } else
        keys_changed("Removed.%s", "");
    if (L.row >= key_rows())
        L.row = key_rows() - 1;
}

/* a key typed into the scheme's name */
static void name_typed(SDL_Keycode k, int shift)
{
    size_t n = strlen(L.cap_name);
    if (k == SDLK_ESCAPE) {
        L.capture = CAP_NONE;
        say(C_DIM, "Nothing changed.", NULL);
    } else if (k == SDLK_RETURN || k == SDLK_KP_ENTER) {
        KeyScheme *s = settings_user_scheme(&L.set, cur_scheme()->name);
        L.capture = CAP_NONE;
        if (!s)
            return;
        if (settings_scheme_rename(&L.set, s, L.cap_name)) {
            say(C_BAD, "The name is empty or another scheme's.", NULL);
            return;
        }
        keys_changed("Renamed: %s.", s->name);
    } else if (k == SDLK_BACKSPACE) {
        if (n)
            L.cap_name[n - 1] = 0;
    } else if (k >= 0x20 && k < 0x7F && n + 1 < sizeof L.cap_name) {
        static const char shifted[] = ")!@#$%^&*(";
        char c = (char)k;
        if (shift && c >= 'a' && c <= 'z')
            c = (char)toupper((unsigned char)c);
        else if (shift && c >= '0' && c <= '9')
            c = shifted[c - '0'];
        else if (c == '[' || c == ']' || c == '=')
            return;                     /* eob.ini's own signs */
        L.cap_name[n] = c;
        L.cap_name[n + 1] = 0;
    }
}

/* a key pressed while the Keys page waits for one */
static void key_captured(SDL_Keycode k, int shift)
{
    SDL_Scancode sc;
    const char *name;
    const KeyScheme *cur;
    KeyScheme *e;
    int i;
    if (L.capture == CAP_NAME) {
        name_typed(k, shift);
        return;
    }
    sc = SDL_GetScancodeFromKey(k, NULL);
    name = SDL_GetScancodeName(sc);
    if (k == SDLK_ESCAPE || !name || !name[0]) {
        L.capture = CAP_NONE;
        say(C_DIM, "Nothing changed.", NULL);
        return;
    }
    if (L.capture == CAP_FROM) {
        snprintf(L.cap_from, sizeof L.cap_from, "%s", name);
        L.capture = CAP_TO;
        say(C_GOLD, "Now press the game's key it stands for (Esc: cancel).", NULL);
        return;
    }
    cur = cur_scheme();
    L.msg[0] = 0;
    if ((e = editable_scheme()) == NULL) {
        L.capture = CAP_NONE;
        return;
    }
    if (L.capture == CAP_TO)
        settings_scheme_set_key(e, L.cap_from, name);
    else {
        for (i = e->nkeys - 1; i >= 0; i--)
            if (!SDL_strcasecmp(e->keys[i].to, "quicksave"))
                settings_scheme_set_key(e, e->keys[i].from, "");
        settings_scheme_set_key(e, name, "quicksave");
    }
    L.capture = CAP_NONE;
    if (settings_scheme_is_template(cur)) {
        snprintf(L.cap_name, sizeof L.cap_name, "%s", e->name);
        keys_changed("Saved in %s (a copy of the template), which this game now uses.", L.cap_name);
    } else
        keys_changed("Saved in eob.ini; the game uses it the next time it starts.%s", "");
}

static int rows_of_page(void)
{
    switch (L.page) {
    case P_GAMES: return GAME_N;
    case P_SETTINGS: {
        int rows[S_N];
        return L.keys ? key_rows() : setting_rows(L.game, rows);
    }
    case P_SAVES: return L.nslots;
    default: return L.nfrom1 + L.nfrom2;
    }
}

static void set_page(int p)
{
    L.page = (p + P_N) % P_N;
    L.row = L.page == P_GAMES ? L.game : 0;
    L.confirm = 0;
    L.keys = 0;
    L.top = 0;
    L.capture = CAP_NONE;
    L.del_scheme = 0;
    if (L.page == P_SAVES || L.page == P_TRANSFER)
        load_slots();
}

static void set_game(int i)
{
    L.game = (i + GAME_N) % GAME_N;
    L.del_scheme = 0;
    if (L.page == P_GAMES)
        L.row = L.game;
    else if (L.page == P_SETTINGS) {
        int n = rows_of_page();
        if (L.row >= n)
            L.row = n ? n - 1 : 0;
    }
    load_slots();
}

static void delete_slot(void)
{
    char dir[SET_PATH], msg[640];
    char text[160];
    if (L.row >= L.nslots)
        return;
    if (L.confirm != L.row + 1) {
        L.confirm = L.row + 1;
        snprintf(text, sizeof text, "%d", L.slots[L.row].slot);
        say(C_GOLD, "Press Delete again to delete slot %s (a copy is kept in the save folder's backup).", text);
        return;
    }
    save_dir_of(L.game, dir, sizeof dir);
    say(saves_delete(game_info[L.game].id, dir, L.slots[L.row].slot, msg, sizeof msg) ? C_BAD : C_OK, "%s", msg);
    load_slots();
    if (L.row >= L.nslots && L.row)
        L.row--;
}

static void action(int a, int arg)
{
    char dir[SET_PATH], msg[640];
    switch (a) {
    case A_PAGE: set_page(arg); break;
    case A_GAME: set_game(arg); break;
    case A_PLAY: play(arg); break;
    case A_FOLDER: set_game(arg); ask_folder(PICK_GAME_FOLDER); break;
    case A_FIND: ask_folder(PICK_FIND); break;
    case A_ROW:
        if (L.page == P_GAMES)
            set_game(arg);
        L.row = arg;
        break;
    case A_CHANGE:
        L.row = arg;
        if (L.keys)
            key_row_action(arg);
        else
            change_setting(arg, 1);
        break;
    case A_BACKUP:
        save_dir_of(L.game, dir, sizeof dir);
        {
            char root[SET_PATH + 8];
            snprintf(root, sizeof root, "%s/backup", dir);
            say(saves_backup(game_info[L.game].id, dir, root, msg, sizeof msg) < 0 ? C_BAD : C_OK, "%s", msg);
        }
        break;
    case A_IMPORT: ask_folder(PICK_IMPORT); break;
    case A_EXPORT: ask_folder(PICK_EXPORT); break;
    case A_DELETE: L.row = arg >= 0 ? arg : L.row; delete_slot(); break;
    case A_OPEN: save_dir_of(L.game, dir, sizeof dir); open_folder(dir); break;
    case A_TRANSFER: L.row = arg; do_transfer(arg); break;
    case A_QUIT: L.quit = 1; break;
    }
}

/* keys: SDL keycodes (letters small), as the script names them */
static void key(SDL_Keycode k, int shift)
{
    int n = rows_of_page();
    if (L.pick)
        return;
    if (L.capture) {
        key_captured(k, shift);
        return;
    }
    if (L.keys && k != SDLK_RETURN && k != SDLK_SPACE)
        L.del_scheme = 0;
    if (k != SDLK_DELETE)
        L.confirm = 0;
    switch (k) {
    case SDLK_ESCAPE:
        if (L.page == P_SETTINGS && L.keys) {
            L.keys = 0;
            L.row = 0;
            L.top = 0;
        } else if (L.page == P_GAMES)
            L.quit = 1;
        else
            set_page(P_GAMES);
        return;
    case SDLK_TAB: set_page(L.page + (shift ? -1 : 1)); return;
    case SDLK_F1: case SDLK_1: set_page(P_GAMES); return;
    case SDLK_F2: case SDLK_2: set_page(P_SETTINGS); return;
    case SDLK_F3: case SDLK_3: set_page(P_SAVES); return;
    case SDLK_F4: case SDLK_4: set_page(P_TRANSFER); return;
    case SDLK_PAGEUP: set_game(L.game - 1); return;
    case SDLK_PAGEDOWN: set_game(L.game + 1); return;
    case SDLK_UP:
        if (n)
            L.row = (L.row + n - 1) % n;
        if (L.page == P_GAMES)
            set_game(L.row);
        return;
    case SDLK_DOWN:
        if (n)
            L.row = (L.row + 1) % n;
        if (L.page == P_GAMES)
            set_game(L.row);
        return;
    default: break;
    }
    switch (L.page) {
    case P_GAMES:
        if (k == SDLK_RETURN || k == SDLK_P)
            play(L.game);
        else if (k == SDLK_LEFT)
            set_game(L.game - 1);
        else if (k == SDLK_RIGHT)
            set_game(L.game + 1);
        else if (k == SDLK_F)
            ask_folder(PICK_GAME_FOLDER);
        else if (k == SDLK_G)
            ask_folder(PICK_FIND);
        break;
    case P_SETTINGS:
        if (L.keys) {
            if (L.row == 0 && (k == SDLK_LEFT || k == SDLK_RIGHT))
                cycle_scheme(k == SDLK_LEFT ? -1 : 1);
            else if (k == SDLK_RETURN || k == SDLK_SPACE)
                key_row_action(L.row);
            else if (k == SDLK_DELETE)
                key_row_delete(L.row);
        } else if (k == SDLK_LEFT)
            change_setting(L.row, -1);
        else if (k == SDLK_RIGHT || k == SDLK_RETURN || k == SDLK_SPACE)
            change_setting(L.row, 1);
        break;
    case P_SAVES:
        if (k == SDLK_LEFT)
            set_game(L.game - 1);
        else if (k == SDLK_RIGHT)
            set_game(L.game + 1);
        else if (k == SDLK_B)
            action(A_BACKUP, 0);
        else if (k == SDLK_I)
            ask_folder(PICK_IMPORT);
        else if (k == SDLK_E)
            ask_folder(PICK_EXPORT);
        else if (k == SDLK_O)
            action(A_OPEN, 0);
        else if (k == SDLK_DELETE)
            delete_slot();
        break;
    case P_TRANSFER:
        if (k == SDLK_RETURN)
            do_transfer(L.row);
        break;
    }
}

/* a click in the frame; a second one in a row on a game's card plays it */
static void click(int x, int y, int clicks)
{
    int i;
    if (L.pick)
        return;
    for (i = L.nhits - 1; i >= 0; i--) {
        const Hit *h = &L.hits[i];
        if (x >= h->x && x < h->x + h->w && y >= h->y && y < h->y + h->h) {
            if (h->action != A_DELETE)
                L.confirm = 0;
            action(h->action, h->arg);
            if (clicks == 2 && h->action == A_ROW && L.page == P_GAMES)
                play(h->arg);
            return;
        }
    }
}

/* the wheel: the selection a row up or down, without going round */
static void wheel(int up)
{
    int n = rows_of_page();
    if (L.pick || L.capture || L.page == P_GAMES)
        return;
    L.confirm = 0;
    if (up && L.row > 0)
        L.row--;
    else if (!up && L.row + 1 < n)
        L.row++;
}

/* ---- drawing ------------------------------------------------------------------------------------------------ */
/* The layout is written in units of a 960x600 page (U, X, Y: units as the frame's pixels). In a frame of another
   shape the page is in the middle, the bars at the top and the bottom stay at the frame's edges and the background
   fills the rest. Text positions are the top of the capital letters. */
static AmFrame *F;                      /* the frame being drawn */
#define U(v) ((int)((float)(v) * L.s + 0.5f))
#define X(v) (L.ox + U(v))
#define Y(v) (L.oy + U(v))
#define R(v) ((float)(v) * L.s)

static void hit(int x, int y, int w, int h, int a, int arg)
{
    if (L.nhits < (int)(sizeof L.hits / sizeof L.hits[0])) {
        Hit *t = &L.hits[L.nhits++];
        t->x = x;
        t->y = y;
        t->w = w;
        t->h = h;
        t->action = a;
        t->arg = arg;
    }
}

static int hover(int x, int y, int w, int h)
{
    return !L.pick && L.mx >= x && L.mx < x + w && L.my >= y && L.my < y + h;
}

static float line(float v)              /* a line's thickness: a pixel at least */
{
    return v * L.s < 1 ? 1 : v * L.s;
}

static int font_px(int size)
{
    return U(size) < 8 ? 8 : U(size);
}

static int text(int font, int size, int x, int y, uint32_t c, const char *s)
{
    return ui_text(F, font, font_px(size), x, y, c, s);
}

static int text_w(int font, int size, const char *s)
{
    return ui_text_w(font, font_px(size), s);
}

/* text in the middle of a box's height */
static int text_mid(int font, int size, int x, int y, int h, uint32_t c, const char *s)
{
    int px = font_px(size);
    return ui_text(F, font, px, x, y + (h - ui_cap(px)) / 2, c, s);
}

static void text_right(int font, int size, int x, int y, uint32_t c, const char *s)
{
    ui_text(F, font, font_px(size), x - text_w(font, size, s), y, c, s);
}

static const char *fit(int font, int size, const char *s, int max_w, int middle)
{
    return ui_fit(font, font_px(size), s, max_w, middle);
}

/* a game's icon px pixels wide, kept for the sizes a page uses */
static const UiImage *icon_of(int game, int px)
{
    static struct { int game, px; UiImage im; } kept[12];
    static int next;
    int i;
    for (i = 0; i < 12; i++)
        if (kept[i].im.px && kept[i].game == game && kept[i].px == px)
            return &kept[i].im;
    i = next++ % 12;
    ui_image_scale(&L.icon[game], &kept[i].im, px, px);
    kept[i].game = game;
    kept[i].px = px;
    return &kept[i].im;
}

enum { B_GHOST, B_PRIMARY, B_OUTLINE, B_DANGER, B_OFF };

static int button_w(const char *label)
{
    return text_w(UI_SEMIBOLD, 13, label) + 2 * U(14);
}

/* a button at x, y (pixels), w wide (0: as its label needs); its width */
static int button(int x, int y, int w, int h, const char *label, int a, int arg, int kind)
{
    int tw = text_w(UI_SEMIBOLD, 13, label), hot;
    uint32_t bg, edge, fg;
    if (!w)
        w = tw + 2 * U(14);
    hot = hover(x, y, w, h);
    switch (kind) {
    case B_PRIMARY: bg = hot ? C_GOLD_HI : C_GOLD; edge = 0; fg = C_INK; break;
    case B_OUTLINE: bg = hot ? C_SEL : C_PANEL; edge = hot ? C_GOLD : 0xFF8A7340u; fg = C_GOLD; break;
    case B_DANGER: bg = hot ? 0xFFF29A88u : C_BAD; edge = 0; fg = C_INK; break;
    case B_OFF: bg = 0; edge = C_EDGE; fg = C_FAINT; break;
    default: bg = hot ? C_SEL : C_PANEL; edge = hot ? C_EDGE_HI : C_EDGE; fg = C_TEXT; break;
    }
    if (bg)
        ui_round(F, x, y, w, h, R(7), bg);
    if (edge)
        ui_ring(F, x, y, w, h, R(7), line(1), edge);
    text_mid(UI_SEMIBOLD, 13, x + (w - tw) / 2, y, h, fg, label);
    hit(x, y, w, h, a, arg);
    return w;
}

/* the game's name and what follows its colon ("" when it has none) */
static void title_parts(int game, char *name, size_t ncap, const char **sub)
{
    const char *t = game_info[game].title, *colon = strchr(t, ':');
    snprintf(name, ncap, "%.*s", colon ? (int)(colon - t) : (int)strlen(t), t);
    *sub = colon ? colon + 2 : "";
}

static void dot(int x, int y, int px, uint32_t c)  /* a round mark beside text of size px whose capitals start at y */
{
    int d = U(8);
    ui_round(F, x, y + (ui_cap(px) - d) / 2, d, d, (float)d, c);
}

static void draw_games(void)
{
    static const char find[] = "Find games in a folder\xE2\x80\xA6";
    int i;
    text(UI_SEMIBOLD, 20, X(32), Y(83), C_TEXT, "Choose your adventure");
    button(X(928) - button_w(find), Y(74), 0, U(32), find, A_FIND, 0, B_GHOST);
    for (i = 0; i < GAME_N; i++) {
        int x = X(32 + i * 305), y = Y(120), w = U(285), h = U(428), ch = U(214), by = y + ch;
        int sel = i == L.game, playable = L.known[i] && L.det[i].supported, hot = hover(x, y, w, h);
        int tx = x + U(18), tw = w - U(36), sy = by + U(72), px13 = font_px(13), bx, pw;
        const GameSettings *g = gs(i);
        const char *sub;
        char name[64], line1[700];
        if (sel)
            ui_shadow(F, x, y, w, h, R(12), R(22), 0x3CE2B55Au);
        ui_round(F, x, y, w, h, R(12), sel ? C_SEL : C_PANEL);
        hit(x, y, w, h, A_ROW, i);
        /* the game's title picture, or its icon in a well */
        if (L.cover[i].px) {
            if (L.cover_fit[i].w != w || L.cover_fit[i].h != ch)
                ui_image_scale(&L.cover[i], &L.cover_fit[i], w, ch);
            ui_image_draw(F, &L.cover_fit[i], x, y, R(12), 0, sel ? 0 : hot ? 24 : 60);
        } else {
            int is = U(112);
            ui_round(F, x + U(8), y + U(8), w - U(16), ch - U(8), R(8), 0xFF12141Au);
            ui_image_draw(F, icon_of(i, is), x + (w - is) / 2, y + U(8) + (ch - U(8) - is) / 2, 0, 1,
                          L.known[i] ? 0 : 110);
        }
        ui_fill(F, x, by, w, (int)line(1), sel ? 0x66E2B55Au : C_EDGE);
        ui_ring(F, x, y, w, h, R(12), sel ? line(2) : line(1), sel ? C_GOLD : hot ? C_EDGE_HI : C_EDGE);
        /* the name */
        title_parts(i, name, sizeof name, &sub);
        text(UI_SEMIBOLD, 17, tx, by + U(18), C_TEXT, name);
        text(UI_REGULAR, 13, tx, by + U(42), C_DIM, sub);
        /* what its folder holds */
        if (!g->game[0]) {
            dot(tx, sy, px13, C_FAINT);
            text(UI_SEMIBOLD, 13, tx + U(14), sy, C_DIM, "Not found yet");
            text(UI_REGULAR, 12, tx, by + U(96), C_FAINT,
                 fit(UI_REGULAR, 12, "Choose its folder, or find the games in a folder.", tw, 0));
        } else if (!L.known[i]) {
            dot(tx, sy, px13, C_BAD);
            text(UI_SEMIBOLD, 13, tx + U(14), sy, C_BAD, "Not this game");
            text(UI_REGULAR, 12, tx, by + U(96), C_FAINT, fit(UI_REGULAR, 12, g->game, tw, 1));
        } else {
            int sx = tx + U(14);
            dot(tx, sy, px13, playable ? C_OK : C_BAD);
            sx += text(UI_SEMIBOLD, 13, sx, sy, playable ? C_OK : C_BAD, playable ? "Ready to play" : "Not supported");
            snprintf(line1, sizeof line1, "\xC2\xB7  Version %s", L.det[i].label);
            text(UI_REGULAR, 13, sx + U(8), sy, C_DIM, fit(UI_REGULAR, 13, line1, tx + tw - sx - U(8), 0));
            if (playable)
                text(UI_REGULAR, 12, tx, by + U(96), C_FAINT, fit(UI_REGULAR, 12, g->game, tw, 1));
            else
                text(UI_REGULAR, 12, tx, by + U(96), C_DIM, fit(UI_REGULAR, 12, L.det[i].reason, tw, 0));
        }
        /* Play and the folder */
        bx = x + U(18);
        pw = tw - U(92) - U(8);
        button(bx, y + h - U(54), pw, U(36), "Play", A_PLAY, i, !playable ? B_OFF : sel ? B_PRIMARY : B_OUTLINE);
        button(bx + pw + U(8), y + h - U(54), U(92), U(36), "Folder\xE2\x80\xA6", A_FOLDER, i, B_GHOST);
    }
}

/* the games at the left of the Settings and Saves pages */
static void sidebar(void)
{
    int i;
    for (i = 0; i < GAME_N; i++) {
        int x = X(32), y = Y(84 + i * 72), w = U(220), h = U(64), sel = i == L.game, hot = hover(x, y, w, h);
        const char *sub, *state;
        char name[64];
        ui_round(F, x, y, w, h, R(10), sel ? C_SEL : hot ? C_HOVER : C_PANEL);
        ui_ring(F, x, y, w, h, R(10), sel ? line(1.5f) : line(1), sel ? C_GOLD : hot ? C_EDGE_HI : C_EDGE);
        ui_image_draw(F, icon_of(i, U(40)), x + U(14), y + U(12), 0, 1, sel ? 0 : 70);
        title_parts(i, name, sizeof name, &sub);
        state = !gs(i)->game[0] ? "Not found yet" : !L.known[i] ? "Not this game" : L.det[i].label;
        text(UI_SEMIBOLD, 14, x + U(66), y + U(17), sel ? C_TEXT : C_DIM, name);
        text(UI_REGULAR, 12, x + U(66), y + U(39), sel ? C_DIM : C_FAINT,
             fit(UI_REGULAR, 12, state, w - U(66) - U(10), 0));
        hit(x, y, w, h, A_GAME, i);
    }
    text(UI_REGULAR, 11, X(34), Y(84 + GAME_N * 72 + 6), C_FAINT, "PgUp / PgDn: the game");
}

static void setting_text(int row, const GameSettings *g, char *val, size_t cap)
{
    char dir[SET_PATH];
    switch (row) {
    case S_GRAPHICS:
        snprintf(val, cap, "%s", !strcmp(g->graphics, "ega") ? (L.game == 1 ? "EGA (256K EGA, 16 colours)" :
                                                              "EGA (16 colours)") :
                 !strcmp(g->graphics, "cga") ? "CGA (4 colours)" : !strcmp(g->graphics, "tandy") ?
                 "Tandy (16 colours)" : "VGA (256 colours)");
        break;
    case S_SOUND: snprintf(val, cap, "%s", strcmp(g->sound, "off") ? "AdLib (music and effects)" : "Off"); break;
    case S_MUSIC:
        snprintf(val, cap, "%s", !strcmp(g->music, "mt32") ? "MIDI device: MT-32" :
                 !strcmp(g->music, "gm") ? "MIDI device: General MIDI" : "AdLib (OPL)");
        break;
    case S_MOUSE: snprintf(val, cap, "%s", L.game == 2 ? "On (always)" : g->mouse ? "On" : "Off"); break;
    case S_SCALE: snprintf(val, cap, "%dx (%d x %d)", g->scale, 320 * g->scale, 240 * g->scale); break;
    case S_SCALEMODE:
        snprintf(val, cap, "%s", !strcmp(g->scale_mode, "integer") ? "Whole steps" : !strcmp(g->scale_mode, "aspect") ?
                 "4:3 as on a monitor of the time" : !strcmp(g->scale_mode, "fill") ? "Fill the window" :
                 "Square pixels, as large as fits");
        break;
    case S_FILTER:
        snprintf(val, cap, "%s", !strcmp(g->filter, "smooth") ? "Smooth" : !strcmp(g->filter, "scanlines") ?
                 "Scanlines" : "Sharp");
        break;
    case S_FULL: snprintf(val, cap, "%s", g->fullscreen ? "On" : "Off"); break;
    case S_SPEED: snprintf(val, cap, "%d %%%s", g->speed, g->speed == 100 ? " (the original's)" : ""); break;
    case S_PANEL: snprintf(val, cap, "%s", g->automap_panel ? "On (in a window wider than 4:3)" : "Off"); break;
    case S_CONTRAST: snprintf(val, cap, "%s", g->high_contrast ? "High contrast" : "Normal"); break;
    case S_FLASH: snprintf(val, cap, "%s", g->no_flash ? "Softened" : "As the original"); break;
    case S_ALLATTACK:
        snprintf(val, cap, "%s", g->all_attack ? "On (button under the arrows, Space)" : "Off (the original)");
        break;
    case S_MAXSTATS:
        snprintf(val, cap, "%s", g->max_stats ? "On (best for race and class)" : "Off (rolled, the original)");
        break;
    case S_COPYPROT:
        snprintf(val, cap, "%s", g->no_copy_protection ? "On (no word from the manual)" : "Off (the original)");
        break;
    case S_DEBUG: snprintf(val, cap, "%s", g->automap_debug ? "On (F2 in the map)" : "Off"); break;
    case S_RULE_LEVELS: case S_RULE_ITEMS: case S_RULE_NPCS: case S_RULE_SPELLS:
        snprintf(val, cap, "%s", has_rule(g, rule_names[row - S_RULE_LEVELS]) ? "On (from the Unofficial Patch)" :
                 "Off (the original)");
        break;
    case S_PATCH: snprintf(val, cap, "%s", g->patch[0] ? g->patch : "(not chosen)"); break;
    case S_KEYS:
        snprintf(val, cap, "%s; quick-save %s", settings_scheme(&L.set, g->scheme)->name, quick_key(g));
        break;
    case S_FOLDER: snprintf(val, cap, "%s", g->game[0] ? g->game : "(not chosen)"); break;
    default:
        if (g->save[0])
            snprintf(val, cap, "%s", g->save);
        else {
            snprintf(dir, sizeof dir, "save/%s", game_info[L.game].id);
            snprintf(val, cap, "%s (beside the program)", dir);
        }
        break;
    }
}

/* how a settings row is shown: a switch that is on or off, a value of several, or a place that opens */
enum { K_PLAIN, K_OFF, K_ON, K_CYCLE, K_OPEN };
static int setting_kind(int row, const GameSettings *g)
{
    switch (row) {
    case S_SOUND: return strcmp(g->sound, "off") ? K_ON : K_OFF;
    case S_MOUSE: return L.game == 2 ? K_PLAIN : g->mouse ? K_ON : K_OFF;
    case S_FULL: return g->fullscreen ? K_ON : K_OFF;
    case S_PANEL: return g->automap_panel ? K_ON : K_OFF;
    case S_CONTRAST: return g->high_contrast ? K_ON : K_OFF;
    case S_ALLATTACK: return g->all_attack ? K_ON : K_OFF;
    case S_MAXSTATS: return g->max_stats ? K_ON : K_OFF;
    case S_COPYPROT: return g->no_copy_protection ? K_ON : K_OFF;
    case S_DEBUG: return g->automap_debug ? K_ON : K_OFF;
    case S_RULE_LEVELS: case S_RULE_ITEMS: case S_RULE_NPCS: case S_RULE_SPELLS:
        return has_rule(g, rule_names[row - S_RULE_LEVELS]) ? K_ON : K_OFF;
    case S_GRAPHICS: return L.game == 2 ? K_PLAIN : K_CYCLE;
    case S_MUSIC: case S_SCALE: case S_SCALEMODE: case S_FILTER: case S_SPEED: case S_FLASH: return K_CYCLE;
    case S_PATCH: case S_KEYS: case S_FOLDER: case S_SAVES: return K_OPEN;
    default: return K_PLAIN;
    }
}

/* the rows shown from L.top, which follows the selection: shown of n at once */
static void scroll(int n, int shown)
{
    if (L.row < L.top)
        L.top = L.row;
    if (L.row >= L.top + shown)
        L.top = L.row - shown + 1;
    if (L.top > n - shown)
        L.top = n - shown > 0 ? n - shown : 0;
}

/* a bar at x for the rows shown of n, y to y + h */
static void scroll_bar(int x, int y, int h, int n, int shown)
{
    int th, ty;
    if (n <= shown)
        return;
    th = h * shown / n;
    ty = y + h * L.top / n;
    ui_round(F, x, y, U(4), h, R(2), C_EDGE);
    ui_round(F, x, ty, U(4), th, R(2), C_EDGE_HI);
}

#define PANEL_X 268                     /* the rows' panel of the Settings and Saves pages, in units */
#define PANEL_W 660

static int rows_scroll;                 /* the panel shows its scroll bar: the rows end before it */

/* row i of the page at place k (0 the first shown) */
static void draw_row(int i, int k, const char *label, const char *val, int kind)
{
    int x = X(PANEL_X) + U(6), y = Y(90 + k * 34), w = U(PANEL_W) - U(12) - (rows_scroll ? U(10) : 0), h = U(32);
    int sel = i == L.row;
    int rx = x + w - U(22), lx = x + U(14), min_x = x + U(214);
    if (sel)
        ui_round(F, x, y, w, h, R(7), C_SEL);
    else if (hover(x, y, w, U(34)))
        ui_round(F, x, y, w, h, R(7), C_HOVER);
    hit(x, y, w, U(34), A_CHANGE, i);
    text_mid(sel ? UI_SEMIBOLD : UI_REGULAR, 14, lx, y, h, sel ? C_GOLD : C_TEXT, label);
    if (kind == K_ON || kind == K_OFF) {
        int sw = U(34), sh = U(18), sy = y + (h - sh) / 2, kd = sh - 2 * U(3), on = kind == K_ON;
        ui_round(F, rx - sw, sy, sw, sh, (float)sh, on ? C_GOLD : 0xFF3A4252u);
        ui_round(F, on ? rx - U(3) - kd : rx - sw + U(3), sy + U(3), kd, kd, (float)kd, on ? C_INK : C_DIM);
        rx -= sw + U(12);
    } else if (kind == K_OPEN || (kind == K_CYCLE && sel)) {
        rx -= text_w(UI_SEMIBOLD, 16, "\xE2\x80\xBA");
        text_mid(UI_SEMIBOLD, 16, rx, y, h, sel ? C_GOLD : C_FAINT, "\xE2\x80\xBA");
        rx -= U(10);
    }
    val = fit(UI_REGULAR, 14, val, rx - min_x - (kind == K_CYCLE && sel ? U(20) : 0), kind == K_OPEN);
    rx -= text_w(UI_REGULAR, 14, val);
    text_mid(UI_REGULAR, 14, rx, y, h, sel ? C_TEXT : C_DIM, val);
    if (kind == K_CYCLE && sel)
        text_mid(UI_SEMIBOLD, 16, rx - U(10) - text_w(UI_SEMIBOLD, 16, "\xE2\x80\xB9"), y, h, C_GOLD, "\xE2\x80\xB9");
}

static void rows_panel(int n, int shown_rows)
{
    int x = X(PANEL_X), y = Y(84), w = U(PANEL_W), h = U(12 + SHOWN * 34);
    ui_round(F, x, y, w, h, R(12), C_PANEL);
    ui_ring(F, x, y, w, h, R(12), line(1), C_EDGE);
    scroll_bar(x + w - U(10), Y(92), U(SHOWN * 34 - 4), n, shown_rows);
    rows_scroll = n > shown_rows;
}

/* what a game key does in the dungeon of all three games, for the Keys page's rows; NULL: nothing to say */
static const char *game_key_does(const char *key)
{
    static const struct { const char *key, *does; } keys[] = {
        {"Keypad 8", "forward"}, {"Up", "forward"}, {"Keypad 2", "back"}, {"Down", "back"},
        {"Keypad 4", "step left"}, {"Left", "step left"}, {"Keypad 6", "step right"}, {"Right", "step right"},
        {"Keypad 7", "turn left"}, {"Home", "turn left (EOB1, EOB2)"}, {"Keypad 9", "turn right"},
        {"PageUp", "turn right (EOB1, EOB2)"}};
    size_t i;
    for (i = 0; i < sizeof keys / sizeof keys[0]; i++)
        if (!SDL_strcasecmp(keys[i].key, key))
            return keys[i].does;
    return NULL;
}

static void draw_settings(void)
{
    static const char *const labels[S_N] = {
        "Graphics", "Sound", "Music", "Mouse", "Window size", "Picture", "Filter", "Full screen", "Game speed",
        "Automap side panel", "Automap colours", "Flashes", "All Attack", "New characters' stats",
        "Disable Copy Protection", "Automap debug tools", "Rule: restored rooms", "Rule: fixed items", "Rule: NPC records", "Rule: spell names", "Patch folder", "Keys", "Game folder",
        "Save folder"};
    const GameSettings *g = gs(L.game);
    char val[SET_PATH + 64];
    int rows[S_N], n, i;
    sidebar();
    if (L.keys) {
        const KeyScheme *k = cur_scheme();
        int tmpl = settings_scheme_is_template(k), j;
        n = key_rows();
        scroll(n, SHOWN);
        rows_panel(n, SHOWN);
        for (i = L.top; i < n && i < L.top + SHOWN; i++) {
            switch (key_row_kind(i, &j)) {
            case KR_SCHEME:
                snprintf(val, sizeof val, "%s%s", k->name, tmpl ? " (template)" : "");
                draw_row(i, i - L.top, "Key scheme", val, K_CYCLE);
                break;
            case KR_KEY: {
                const char *what = !SDL_strcasecmp(k->keys[j].to, "quicksave") ? "Quick-save" : k->keys[j].to;
                const char *does = game_key_does(k->keys[j].to);
                snprintf(val, sizeof val, "\xE2\x86\x92  %s%s%s%s", what, does ? "  (" : "", does ? does : "",
                         does ? ")" : "");
                draw_row(i, i - L.top, k->keys[j].from, val, K_PLAIN);
                break;
            }
            case KR_ADD:
                draw_row(i, i - L.top, "Add a key\xE2\x80\xA6", L.capture == CAP_FROM ?
                         "press the key you want to use" : L.capture == CAP_TO ? "now the game's key" : "", K_OPEN);
                break;
            case KR_QUICK:
                draw_row(i, i - L.top, "Quick-save", L.capture == CAP_QUICK ? "press a key" : quick_key(g), K_OPEN);
                break;
            case KR_NEW:
                snprintf(val, sizeof val, "a copy of %s", k->name);
                draw_row(i, i - L.top, "New scheme\xE2\x80\xA6", val, K_OPEN);
                break;
            case KR_RENAME:
                if (L.capture == CAP_NAME)
                    snprintf(val, sizeof val, "%s_", L.cap_name);
                else
                    snprintf(val, sizeof val, "%s", k->name);
                draw_row(i, i - L.top, "Rename\xE2\x80\xA6", val, K_OPEN);
                break;
            case KR_DELETE:
                draw_row(i, i - L.top, "Delete this scheme", L.del_scheme == i + 1 ? "choose again to delete" : "",
                         K_OPEN);
                break;
            default:
                break;
            }
        }
        text(UI_REGULAR, 12, X(PANEL_X + 4), Y(514), C_DIM,
             "Your key \xE2\x86\x92 the game's key.   Enter: change   \xE2\x86\x90 \xE2\x86\x92: the scheme   "
             "Del: remove   Esc: back");
        text(UI_REGULAR, 12, X(PANEL_X + 4), Y(532), C_FAINT,
             "The three games share the schemes; each chooses its own. Letter keys move only in the dungeon, so "
             "names can still be typed.");
        return;
    }
    n = setting_rows(L.game, rows);
    scroll(n, SHOWN);
    rows_panel(n, SHOWN);
    for (i = L.top; i < n && i < L.top + SHOWN; i++) {
        setting_text(rows[i], g, val, sizeof val);
        draw_row(i, i - L.top, labels[rows[i]], val, setting_kind(rows[i], g));
    }
    text(UI_REGULAR, 12, X(PANEL_X + 4), Y(518), C_DIM, "The game reads its settings when it starts.");
}

static void party_of(const SaveSlot *s, char *party, size_t cap)
{
    int k;
    party[0] = 0;
    for (k = 0; k < 6; k++)
        if (s->party[k][0]) {
            size_t n = strlen(party);
            snprintf(party + n, cap - n, "%s%s", n ? ", " : "", s->party[k]);
        }
}

static void draw_saves(void)
{
    int r, x = X(PANEL_X), w = U(PANEL_W), bx, by = Y(478), bh = U(34);
    char line1[400], party[100];
    const char *del = L.confirm ? "Press again to delete" : "Delete";
    sidebar();
    scroll(L.nslots, SAVES_SHOWN);
    if (!L.nslots) {
        static const char none[] = "No saved games yet.";
        static const char how[] = "They appear here after you save in the game or import them from a DOS installation.";
        ui_round(F, x, Y(84), w, U(378), R(12), C_PANEL);
        ui_ring(F, x, Y(84), w, U(378), R(12), line(1), C_EDGE);
        text(UI_SEMIBOLD, 15, x + (w - text_w(UI_SEMIBOLD, 15, none)) / 2, Y(252), C_DIM, none);
        text(UI_REGULAR, 12, x + (w - text_w(UI_REGULAR, 12, how)) / 2, Y(278), C_FAINT, how);
    }
    for (r = L.top; r < L.nslots && r < L.top + SAVES_SHOWN; r++) {
        const SaveSlot *s = &L.slots[r];
        int y = Y(84 + (r - L.top) * 64), h = U(58), sel = r == L.row, d = U(34), nw;
        ui_round(F, x, y, w, h, R(10), sel ? C_SEL : hover(x, y, w, h) ? C_HOVER : C_PANEL);
        ui_ring(F, x, y, w, h, R(10), sel ? line(1.5f) : line(1), sel ? C_GOLD : C_EDGE);
        hit(x, y, w, h, A_ROW, r);
        ui_round(F, x + U(14), y + (h - d) / 2, d, d, (float)d, sel ? C_GOLD : C_EDGE);
        snprintf(line1, sizeof line1, "%d", s->slot);
        nw = text_w(UI_SEMIBOLD, 14, line1);
        text_mid(UI_SEMIBOLD, 14, x + U(14) + (d - nw) / 2, y, h, sel ? C_INK : C_TEXT, line1);
        text(UI_SEMIBOLD, 15, x + U(64), y + U(14), C_TEXT,
             fit(UI_SEMIBOLD, 15, s->name[0] ? s->name : "Saved game", U(380), 0));
        party_of(s, party, sizeof party);
        text(UI_REGULAR, 12, x + U(64), y + U(37), C_DIM, fit(UI_REGULAR, 12, party, U(440), 0));
        text_right(UI_REGULAR, 12, x + w - U(18), y + U(15), C_DIM, s->time);
        if (s->level >= 0) {
            snprintf(line1, sizeof line1, "Level %d", s->level);
            text_right(UI_REGULAR, 12, x + w - U(18), y + U(37), C_FAINT, line1);
        }
    }
    scroll_bar(x + w + U(6), Y(84), U(SAVES_SHOWN * 64 - 6), L.nslots, SAVES_SHOWN);
    bx = x;
    bx += button(bx, by, 0, bh, "Back up", A_BACKUP, 0, B_GHOST) + U(8);
    bx += button(bx, by, 0, bh, "Import from DOS\xE2\x80\xA6", A_IMPORT, 0, B_GHOST) + U(8);
    bx += button(bx, by, 0, bh, "Export to DOS\xE2\x80\xA6", A_EXPORT, 0, B_GHOST) + U(8);
    button(bx, by, 0, bh, "Open folder", A_OPEN, 0, B_GHOST);
    button(x + w - button_w(del), by, 0, bh, del, A_DELETE, -1, L.confirm ? B_DANGER : L.nslots ? B_GHOST : B_OFF);
}

/* the transfer page's row (EOB1's saves first, then EOB2's): its party into the next game's saves */
static void do_transfer(int row)
{
    char dir[SET_PATH], msg[640];
    int rc;
    if (row < L.nfrom1) {
        save_dir_of(1, dir, sizeof dir);
        rc = saves_transfer("eob1", L.from1[row].file, dir, msg, sizeof msg);
    } else if (row - L.nfrom1 < L.nfrom2) {
        save_dir_of(2, dir, sizeof dir);
        rc = saves_transfer("eob2", L.from2[row - L.nfrom1].file, dir, msg, sizeof msg);
    } else
        return;
    say(rc ? C_BAD : C_OK, "%s", msg);
}

/* "icon game -> icon next game" at y (units) */
static void transfer_heading(int from, int y)
{
    int x = X(32), is = U(22), k;
    for (k = 0; k < 2; k++) {
        const char *sub;
        char name[64];
        title_parts(from + k, name, sizeof name, &sub);
        ui_image_draw(F, icon_of(from + k, is), x, Y(y), 0, 1, 0);
        x += is + U(8);
        x += text_mid(UI_SEMIBOLD, 14, x, Y(y), is, C_TEXT, name) + U(12);
        if (!k)
            x += text_mid(UI_SEMIBOLD, 14, x, Y(y), is, C_GOLD, "\xE2\x86\x92") + U(12);
    }
}

static void draw_transfer(void)
{
    static const char move[] = "Move the party on  \xE2\x86\x92";
    int r, y = 136;
    char party[100], line1[160];
    text(UI_REGULAR, 14, X(32), Y(84), C_DIM,
         "A party moves on as on DOS: the chosen save is put where the next game's import reads it,");
    text(UI_REGULAR, 14, X(32), Y(104), C_DIM, "and the next game's own screen converts it.");
    for (r = 0; r < L.nfrom1 + L.nfrom2; r++) {
        int second = r >= L.nfrom1, sel = r == L.row, x = X(32), w = U(896), h = U(44), py, hot, nx;
        const SaveSlot *s = second ? &L.from2[r - L.nfrom1] : &L.from1[r];
        if (r == 0 || r == L.nfrom1) {
            if (r)
                y += 12;
            transfer_heading(second, y);
            y += 32;
        }
        py = Y(y);
        hot = hover(x, py, w, h);
        ui_round(F, x, py, w, h, R(10), sel ? C_SEL : hot ? C_HOVER : C_PANEL);
        ui_ring(F, x, py, w, h, R(10), sel ? line(1.5f) : line(1), sel ? C_GOLD : C_EDGE);
        hit(x, py, w, h, A_TRANSFER, r);
        snprintf(line1, sizeof line1, "Slot %d", s->slot);
        text_mid(UI_REGULAR, 12, x + U(18), py, h, C_DIM, line1);
        nx = x + U(76);
        nx += text_mid(UI_SEMIBOLD, 14, nx, py, h, C_TEXT, fit(UI_SEMIBOLD, 14, s->name[0] ? s->name : "Saved game",
                                                             U(220), 0)) + U(16);
        party_of(s, party, sizeof party);
        text_mid(UI_REGULAR, 13, nx, py, h, C_DIM,
                 fit(UI_REGULAR, 13, party, x + w - U(18) - text_w(UI_SEMIBOLD, 13, move) - U(16) - nx, 0));
        text_mid(UI_SEMIBOLD, 13, x + w - U(18) - text_w(UI_SEMIBOLD, 13, move), py, h,
                 sel || hot ? C_GOLD : C_FAINT, move);
        y += 50;
        if (y > 510)
            break;
    }
    if (!L.nfrom1) {
        text(UI_REGULAR, 13, X(32), Y(y + 6), C_FAINT, "No Eye of the Beholder save to move on.");
        y += 24;
    }
    if (!L.nfrom2)
        text(UI_REGULAR, 13, X(32), Y(y + 6), C_FAINT, "No Eye of the Beholder II save to move on.");
}

/* the bar at the top: the program, the pages, the version */
static void draw_top(void)
{
    int i, x = X(74), bh = Y(60);
    char v[64];
    ui_fill(F, 0, 0, F->w, bh, C_BAR);
    ui_fill(F, 0, bh, F->w, (int)line(1), C_EDGE);
    ui_image_draw(F, icon_of(ASSET_ICON_LAUNCHER, U(36)), X(30), Y(12), 0, 1, 0);
    x += text_mid(UI_SEMIBOLD, 17, x, Y(0), U(60), C_TEXT, "Eye of the Beholder Trilogy") + U(6);
    text_mid(UI_REGULAR, 17, x, Y(0), U(60), C_GOLD, "64bit");
    x = X(336);
    for (i = 0; i < P_N; i++) {
        int tw = text_w(UI_SEMIBOLD, 14, page_names[i]), w = tw + 2 * U(16), on = i == L.page;
        int hot = hover(x, Y(0), w, U(60));
        text_mid(UI_SEMIBOLD, 14, x + U(16), Y(0), U(60), on ? C_TEXT : hot ? C_TEXT : C_DIM, page_names[i]);
        if (on)
            ui_round(F, x + U(16), bh - U(3), tw, U(3), R(2), C_GOLD);
        hit(x, Y(0), w, U(60), A_PAGE, i);
        x += w;
    }
    snprintf(v, sizeof v, "v%s", PORT_VERSION);
    text_right(UI_REGULAR, 12, X(928), Y(0) + (U(60) - ui_cap(font_px(12))) / 2, C_FAINT, v);
}

/* a key and what it does, in the bar at the bottom; x moves on */
static void key_hint(int *x, int y, int h, const char *keyname, const char *what)
{
    int kw = text_w(UI_SEMIBOLD, 11, keyname) + U(12), kh = U(20), ky = y + (h - kh) / 2;
    ui_round(F, *x, ky, kw, kh, R(5), 0xFF232936u);
    ui_ring(F, *x, ky, kw, kh, R(5), line(1), C_EDGE_HI);
    text_mid(UI_SEMIBOLD, 11, *x + U(6), ky, kh, C_TEXT, keyname);
    *x += kw + U(7);
    *x += text_mid(UI_REGULAR, 12, *x, y, h, C_DIM, what) + U(18);
}

/* the bar at the bottom: what was done last, or the page's keys */
static void draw_bottom(void)
{
    static const char *const hints[P_N][12] = {
        {"\xE2\x86\x90 \xE2\x86\x92", "choose", "Enter", "play", "F", "the game's folder", "G", "find games", "Tab",
         "next page", "Esc", "quit"},
        {"\xE2\x86\x91 \xE2\x86\x93", "choose", "\xE2\x86\x90 \xE2\x86\x92", "change", "Enter", "change or open",
         "Tab", "next page", "Esc", "back"},
        {"\xE2\x86\x91 \xE2\x86\x93", "choose", "B", "back up", "I", "import", "E", "export", "O", "open folder",
         "Del", "delete"},
        {"\xE2\x86\x91 \xE2\x86\x93", "choose a save", "Enter", "move its party on", "Tab", "next page", "Esc",
         "back"},
    };
    int y = Y(566), h = U(34), x = X(32), i;
    ui_fill(F, 0, y, F->w, F->h - y, C_BAR);
    ui_fill(F, 0, y, F->w, (int)line(1), C_EDGE);
    if (L.pick)
        text_mid(UI_SEMIBOLD, 13, x, y, h, C_GOLD, "Choose a folder in the dialog\xE2\x80\xA6");
    else if (L.msg[0]) {
        int px = font_px(13);
        dot(x, y + (h - ui_cap(px)) / 2, px, L.msg_color);
        text_mid(UI_REGULAR, 13, x + U(16), y, h, L.msg_color == C_DIM ? C_TEXT : L.msg_color,
                 fit(UI_REGULAR, 13, L.msg, X(928) - x - U(16), 0));
    } else
        for (i = 0; i < 12 && hints[L.page][i]; i += 2)
            key_hint(&x, y, h, hints[L.page][i], hints[L.page][i + 1]);
}

static void draw(AmFrame *f)
{
    float sx = (float)f->w / LW, sy = (float)f->h / LH;
    F = f;
    L.nhits = 0;
    L.s = sx < sy ? sx : sy;
    L.ox = (f->w - U(LW)) / 2;
    L.oy = (f->h - U(LH)) / 2;
    ui_gradient(f, 0, 0, f->w, f->h, C_BG, C_BG1);
    switch (L.page) {
    case P_GAMES: draw_games(); break;
    case P_SETTINGS: draw_settings(); break;
    case P_SAVES: draw_saves(); break;
    default: draw_transfer(); break;
    }
    {                                   /* the bars stay at the frame's edges, the page between them */
        int oy = L.oy;
        L.oy = 0;
        draw_top();
        L.oy = f->h - U(LH);
        draw_bottom();
        L.oy = oy;
    }
}

/* ---- the script (tests) and the window ------------------------------------------------------------------- */
static SDL_Keycode key_named(const char *n)
{
    static const struct { const char *name; SDL_Keycode k; } names[] = {
        {"up", SDLK_UP}, {"down", SDLK_DOWN}, {"left", SDLK_LEFT}, {"right", SDLK_RIGHT}, {"enter", SDLK_RETURN},
        {"esc", SDLK_ESCAPE}, {"tab", SDLK_TAB}, {"delete", SDLK_DELETE}, {"pgup", SDLK_PAGEUP},
        {"pgdn", SDLK_PAGEDOWN}, {"space", SDLK_SPACE}, {"f1", SDLK_F1}, {"f2", SDLK_F2}, {"f3", SDLK_F3},
        {"f4", SDLK_F4}, {"backspace", SDLK_BACKSPACE}};
    size_t i;
    for (i = 0; i < sizeof names / sizeof names[0]; i++)
        if (!strcmp(n, names[i].name))
            return names[i].k;
    return strlen(n) == 1 ? (SDL_Keycode)tolower((unsigned char)n[0]) : SDLK_UNKNOWN;
}

static int run_script(const char *path, const char *shots)
{
    char line1[SET_PATH + 32];
    AmFrame f;
    FILE *in = fopen(path, "r");
    if (!in) {
        fprintf(stderr, "launcher: cannot read %s\n", path);
        return 2;
    }
    f.px = (uint32_t *)malloc((size_t)LW * LH * 4);
    f.w = LW;
    f.h = LH;
    f.pitch = LW;
    if (!f.px) {
        fclose(in);
        return 2;
    }
    draw(&f);
    while (fgets(line1, sizeof line1, in) && !L.quit) {
        char cmd[16], arg[SET_PATH];
        int x, y;
        line1[strcspn(line1, "\r\n")] = 0;
        if (!line1[0] || line1[0] == '#')
            continue;
        arg[0] = 0;
        if (sscanf(line1, "%15s %1023[^\n]", cmd, arg) < 1)
            continue;
        if (!strcmp(cmd, "key"))
            key(key_named(arg), 0);
        else if (!strcmp(cmd, "click") && sscanf(arg, "%d %d", &x, &y) == 2)
            click(x, y, 1);
        else if (!strcmp(cmd, "pick"))   /* as given: the tests run in the settings' directory */
            folder_done(arg);
        else if (!strcmp(cmd, "clear"))  /* the message line emptied (one that names a time) */
            L.msg[0] = 0;
        else if (!strcmp(cmd, "shot")) {
            char out[SET_PATH + 64];
            draw(&f);
            snprintf(out, sizeof out, "%s/%s.png", shots, arg);
            if (dr_write_png(out, f.px, LW, LH, LW))
                fprintf(stderr, "launcher: cannot write %s\n", out);
        } else if (!strcmp(cmd, "end"))
            break;
        else
            fprintf(stderr, "launcher: unknown script line: %s\n", line1);
        draw(&f);
    }
    fclose(in);
    free(f.px);
    return 0;
}

/* the window could not be made: said on stderr and, the program having no console of its own, in a box */
static int window_failed(const char *what)
{
    char msg[512];
    snprintf(msg, sizeof msg, "%s: %s", what, SDL_GetError());
    fprintf(stderr, "eob: %s\n", msg);
    SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, LAUNCHER_CAPTION, msg, NULL);
    return 2;
}

int launcher_main(int argc, char **argv)
{
    const char *script = NULL, *shots = ".", *dir = NULL;
    SDL_Renderer *ren;
    SDL_Texture *tex = NULL;
    AmFrame f;
    int i, dirty = 1;
    for (i = 0; i < argc; i++) {
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(argv[i], "--settings-dir") && v) { dir = v; i++; }
        else if (!strcmp(argv[i], "--launcher-script") && v) { script = v; i++; }
        else if (!strcmp(argv[i], "--launcher-shots") && v) { shots = v; i++; }
        else if (!strcmp(argv[i], "--launcher")) ;
        else {
            fprintf(stderr, "usage: eob [--settings-dir DIR] [--launcher-script FILE --launcher-shots DIR]\n");
            return 2;
        }
    }
    memset(&L, 0, sizeof L);
    L.scripted = script != NULL;
    L.mx = L.my = -1;
    L.s = 1;
    L.set_dir = dir;
    settings_load(&L.set, dir);
    for (i = 0; i < GAME_N; i++)
        detect_game(i);
    find_known_places();
    for (i = 0; i < ASSET_ICONS; i++)
        ui_image_png(&L.icon[i], asset_icon[i], asset_icon_size[i]);
    for (i = 0; i < GAME_N; i++)
        load_cover(i);
    {
        const GameInfo *g = game_find(L.set.last);
        L.game = L.row = g ? (int)(g - game_info) : 0;
    }
    if (script)
        return run_script(script, shots);

    if (!SDL_Init(SDL_INIT_VIDEO | SDL_INIT_EVENTS))
        return window_failed("SDL_Init");
#ifdef _WIN32
    {
        void chrome_set_game(const char *id);
        void chrome_preinit(void);
        chrome_set_game("launcher");
        chrome_preinit();
    }
#endif
    /* eob.ini [launcher] scale: the window's first size, 320x200 units of the display's scale each (2-6; default 3:
       960x600); the window can be resized and the page grows with it (docs/9c-phase8.md E7) */
    {
        SDL_DisplayID d = SDL_GetPrimaryDisplay();
        float cs = SDL_GetDisplayContentScale(d);
        SDL_Rect room;
        int w, h;
        if (cs < 1)
            cs = 1;
        w = (int)(320 * L.set.launcher_scale * cs);
        h = (int)(200 * L.set.launcher_scale * cs);
        if (SDL_GetDisplayUsableBounds(d, &room))
            while (w > 640 && (w > room.w || h > room.h - 48)) {    /* a display too small for it */
                w = w * 9 / 10;
                h = h * 9 / 10;
            }
        if (!SDL_CreateWindowAndRenderer(LAUNCHER_CAPTION, w, h, SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIGH_PIXEL_DENSITY |
                                         SDL_WINDOW_HIDDEN, &win, &ren))
            return window_failed("The window could not be opened");
        SDL_SetWindowMinimumSize(win, (int)(640 * cs), (int)(400 * cs));
    }
#ifdef _WIN32
    {
        void chrome_init(void *hwnd);
        chrome_init(SDL_GetPointerProperty(SDL_GetWindowProperties(win), SDL_PROP_WINDOW_WIN32_HWND_POINTER, NULL));
    }
#else
    {
        void chrome_set_game(const char *id);   /* sdl_chrome.c: the icon; Ctrl+F1 is the About box */
        void chrome_window(SDL_Window *win);
        chrome_set_game("launcher");
        chrome_window(win);
    }
#endif
    winstate_restore(win, L.set.launcher_window);   /* where it was left (eob.ini [launcher] window), and shown */
    SDL_SetRenderVSync(ren, 1);
    memset(&f, 0, sizeof f);
    while (!L.quit) {
        SDL_Event e;
        bool have;
        int w, h;
        if (L.child) {                  /* a game runs: the launcher waits, hidden */
            int code = 0;
            if (SDL_WaitProcess(L.child, false, &code)) {
                SDL_DestroyProcess(L.child);
                L.child = NULL;
                {                       /* what the game wrote to eob.ini (its window's place) is kept */
                    int game = L.game;
                    settings_load(&L.set, L.set_dir);
                    L.game = game;
                }
                SDL_ShowWindow(win);
                SDL_RaiseWindow(win);
                load_slots();
                if (code)
                    say(C_BAD, "%s ended with an error.", game_info[L.child_game].title);
                else
                    say(C_DIM, "%s ended.", game_info[L.child_game].title);
                dirty = 1;
            } else {
                while (SDL_PollEvent(&e))
                    ;
                SDL_Delay(50);
                continue;
            }
        }
        if (L.pick && SDL_GetAtomicInt(&L.picked)) {
            SDL_SetAtomicInt(&L.picked, 0);
            folder_done(L.pick_path);
            dirty = 1;
        }
        /* the page is drawn again only after something happened */
        for (have = dirty ? SDL_PollEvent(&e) : SDL_WaitEventTimeout(&e, 50); have; have = SDL_PollEvent(&e)) {
            float lx, ly;
            switch (e.type) {
            case SDL_EVENT_QUIT:
                L.quit = 1;
                break;
            case SDL_EVENT_KEY_DOWN:
            case SDL_EVENT_KEY_UP:
                if (winstate_key(win, &e))          /* Alt+Enter: full screen and back */
                    ;
                else if (e.type == SDL_EVENT_KEY_DOWN)
                    key(e.key.key, (e.key.mod & SDL_KMOD_SHIFT) != 0);
                dirty = 1;
                break;
            case SDL_EVENT_MOUSE_BUTTON_DOWN:
                if (e.button.button != SDL_BUTTON_LEFT)
                    break;
                SDL_RenderCoordinatesFromWindow(ren, e.button.x, e.button.y, &lx, &ly);
                L.mx = (int)lx;
                L.my = (int)ly;
                click(L.mx, L.my, e.button.clicks);
                dirty = 1;
                break;
            case SDL_EVENT_MOUSE_MOTION:
                SDL_RenderCoordinatesFromWindow(ren, e.motion.x, e.motion.y, &lx, &ly);
                L.mx = (int)lx;
                L.my = (int)ly;
                dirty = 1;
                break;
            case SDL_EVENT_MOUSE_WHEEL:
                if (e.wheel.y != 0) {
                    wheel(e.wheel.y > 0);
                    dirty = 1;
                }
                break;
            case SDL_EVENT_WINDOW_MOUSE_LEAVE:
                L.mx = L.my = -1;
                dirty = 1;
                break;
            case SDL_EVENT_WINDOW_EXPOSED:
            case SDL_EVENT_WINDOW_RESIZED:
            case SDL_EVENT_WINDOW_PIXEL_SIZE_CHANGED:
            case SDL_EVENT_WINDOW_RESTORED:
            case SDL_EVENT_WINDOW_SHOWN:
                dirty = 1;
                break;
            default:
                break;
            }
        }
        if (!dirty || L.quit || L.child)
            continue;
        dirty = 0;
        if (!SDL_GetWindowSizeInPixels(win, &w, &h) || w < 16 || h < 16)
            continue;
        if (w != f.w || h != f.h) {     /* the frame is the window's pixels */
            uint32_t *px = (uint32_t *)realloc(f.px, (size_t)w * h * 4);
            if (!px)
                continue;
            if (tex)
                SDL_DestroyTexture(tex);
            tex = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, w, h);
            if (!tex) {
                free(px);
                f.px = NULL;
                f.w = f.h = 0;
                continue;
            }
            SDL_SetTextureScaleMode(tex, SDL_SCALEMODE_NEAREST);
            f.px = px;
            f.w = f.pitch = w;
            f.h = h;
        }
        draw(&f);
        SDL_UpdateTexture(tex, NULL, f.px, f.w * 4);
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
        SDL_RenderClear(ren);
        SDL_RenderTexture(ren, tex, NULL, NULL);
        SDL_RenderPresent(ren);
    }
    winstate_capture(win, L.set.launcher_window, sizeof L.set.launcher_window);
    save_settings();
    SDL_Quit();
    return 0;
}
