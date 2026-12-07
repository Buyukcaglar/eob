/* SPDX-License-Identifier: GPL-3.0-or-later */
/* settings.c: eob.ini beside the executable (docs/9b-phase7.md section 4.3; on macOS and Linux in the user's own
   folder when the executable's cannot hold it, data_directory, docs/9d-phase10.md section 4.3), replacing the
   originals' START, SETUP and SOUND. Sections [launcher], [eob1], [eob2], [eob3]; keys game, save, graphics, sound, mouse, scale,
   fullscreen, automap_panel, automap_debug; Phase 8's scale_mode, filter, speed, high_contrast, no_flash, EOB1's
   rules and patch, EOB3's music and midi_device, and key.<host key> rows (docs/9c-phase8.md; tools/port/ini.py
   reads and writes the same file). Keys this version
   does not know are kept when the file is written again. The executables of Phases 4-6 kept one <game>.ini each
   (game=, save=, automap_debug=): a game without a section in eob.ini takes its old file's values. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <stdint.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <unistd.h>
#include <sys/stat.h>
#ifdef __APPLE__
#include <mach-o/dyld.h>
#endif
#endif
#include "frontend.h"

const char *exe_directory(void)
{
    static char dir[SET_PATH];
    char *p;
    if (dir[0])
        return dir;
#ifdef _WIN32
    GetModuleFileNameA(NULL, dir, sizeof dir);
#elif defined __APPLE__
    {
        char raw[SET_PATH], *real;
        uint32_t n = sizeof raw;
        if (_NSGetExecutablePath(raw, &n) != 0)
            raw[0] = 0;
        real = realpath(raw, NULL);     /* without the links and the ./ of the path it was started by */
        snprintf(dir, sizeof dir, "%s", real ? real : raw);
        free(real);
    }
#else
    {
        ssize_t n = readlink("/proc/self/exe", dir, sizeof dir - 1);
        dir[n > 0 ? n : 0] = 0;
    }
#endif
    p = strrchr(dir, '\\');
    if (!p)
        p = strrchr(dir, '/');
    if (p)
        *p = 0;
    return dir;
}

/* Where eob.ini and the saves' folders are (docs/9d-phase10.md section 4.3). Windows: the executable's directory.
   macOS and Linux: the executable's directory when eob.ini is there already or the directory can be written and
   is not inside an application bundle (the build tree, a package unpacked in the user's own folder); otherwise
   the user's folder for the program's files: ~/Library/Application Support/EOB64 on macOS, $XDG_DATA_HOME/EOB64
   or ~/.local/share/EOB64 on Linux (made at the first use). */
const char *data_directory(void)
{
#ifdef _WIN32
    return exe_directory();
#else
    static char dir[SET_PATH];
    char ini[SET_PATH + 16];
    const char *exe = exe_directory(), *home = getenv("HOME"), *xdg = getenv("XDG_DATA_HOME");
    size_t i;
    if (dir[0])
        return dir;
    snprintf(ini, sizeof ini, "%s/eob.ini", exe);
    if (access(ini, F_OK) == 0 || (access(exe, W_OK) == 0 && !strstr(exe, ".app/Contents/")) || !home || !home[0])
        return exe;
#ifdef __APPLE__
    (void)xdg;
    snprintf(dir, sizeof dir, "%s/Library/Application Support/EOB64", home);
#else
    if (xdg && xdg[0] == '/')
        snprintf(dir, sizeof dir, "%s/EOB64", xdg);
    else
        snprintf(dir, sizeof dir, "%s/.local/share/EOB64", home);
#endif
    for (i = 1; dir[i]; i++)            /* the folder and its parents */
        if (dir[i] == '/') {
            dir[i] = 0;
            mkdir(dir, 0777);
            dir[i] = '/';
        }
    mkdir(dir, 0777);
    return dir;
#endif
}

void settings_defaults(GameSettings *g, const char *id)
{
    (void)id;
    memset(g, 0, sizeof *g);
    snprintf(g->graphics, sizeof g->graphics, "vga");
    snprintf(g->sound, sizeof g->sound, "adlib");
    g->mouse = 1;
    g->scale = 3;
    g->automap_panel = 1;
    snprintf(g->scale_mode, sizeof g->scale_mode, "fit");
    snprintf(g->filter, sizeof g->filter, "sharp");
    snprintf(g->music, sizeof g->music, "opl");
    g->speed = 100;
    g->all_attack = 1;
    g->max_stats = 1;
}

/* ---- the file: its lines as read, so that unknown keys and comments survive a save -------------------------- */
#define MAX_LINES 256
static char lines[MAX_LINES][SET_PATH + 64];
static int nlines;

static void trim(char *s)
{
    size_t n = strlen(s), i = 0;
    while (n && isspace((unsigned char)s[n - 1]))
        s[--n] = 0;
    while (s[i] && isspace((unsigned char)s[i]))
        i++;
    memmove(s, s + i, strlen(s + i) + 1);
}

static void lower(char *s)
{
    for (; *s; s++)
        *s = (char)tolower((unsigned char)*s);
}

static void apply(GameSettings *g, const char *k, const char *v)
{
    if (!strcmp(k, "game"))
        snprintf(g->game, sizeof g->game, "%s", v);
    else if (!strcmp(k, "save"))
        snprintf(g->save, sizeof g->save, "%s", v);
    else if (!strcmp(k, "graphics"))
        snprintf(g->graphics, sizeof g->graphics, "%s", v);
    else if (!strcmp(k, "sound"))
        snprintf(g->sound, sizeof g->sound, "%s", v);
    else if (!strcmp(k, "mouse"))
        g->mouse = atoi(v) != 0;
    else if (!strcmp(k, "scale")) {
        g->scale = atoi(v);
        if (g->scale < 1 || g->scale > 6)
            g->scale = 3;
    } else if (!strcmp(k, "fullscreen"))
        g->fullscreen = atoi(v) != 0;
    else if (!strcmp(k, "window"))
        snprintf(g->window, sizeof g->window, "%s", v);
    else if (!strcmp(k, "automap_panel"))
        g->automap_panel = atoi(v) != 0;
    else if (!strcmp(k, "automap_debug"))
        g->automap_debug = atoi(v) != 0;
    else if (!strcmp(k, "scale_mode"))
        snprintf(g->scale_mode, sizeof g->scale_mode, "%s", v);
    else if (!strcmp(k, "filter"))
        snprintf(g->filter, sizeof g->filter, "%s", v);
    else if (!strcmp(k, "rules"))
        snprintf(g->rules, sizeof g->rules, "%s", v);
    else if (!strcmp(k, "patch"))
        snprintf(g->patch, sizeof g->patch, "%s", v);
    else if (!strcmp(k, "music"))
        snprintf(g->music, sizeof g->music, "%s", v);
    else if (!strcmp(k, "midi_device"))
        snprintf(g->midi_device, sizeof g->midi_device, "%s", v);
    else if (!strcmp(k, "speed")) {
        g->speed = atoi(v);
        if (g->speed < 50 || g->speed > 200)
            g->speed = 100;
    } else if (!strcmp(k, "high_contrast"))
        g->high_contrast = atoi(v) != 0;
    else if (!strcmp(k, "no_flash"))
        g->no_flash = atoi(v) != 0;
    else if (!strcmp(k, "all_attack"))
        g->all_attack = atoi(v) != 0;
    else if (!strcmp(k, "max_stats"))
        g->max_stats = atoi(v) != 0;
    else if (!strncmp(k, "key.", 4) && k[4] && v[0])
        settings_set_key(g, k + 4, v);
}

static int same_name(const char *a, const char *b)
{
    for (; *a && tolower((unsigned char)*a) == tolower((unsigned char)*b); a++, b++)
        ;
    return tolower((unsigned char)*a) == tolower((unsigned char)*b);
}

/* the player's key from (an SDL key name) gives the game's key to ("" removes the row) */
void settings_set_key(GameSettings *g, const char *from, const char *to)
{
    int i;
    for (i = 0; i < g->nkeys; i++)
        if (same_name(g->keys[i].from, from))
            break;
    if (!to || !to[0]) {
        if (i < g->nkeys) {
            memmove(&g->keys[i], &g->keys[i + 1], (size_t)(g->nkeys - i - 1) * sizeof g->keys[0]);
            g->nkeys--;
        }
        return;
    }
    if (i == g->nkeys) {
        if (g->nkeys == KEYS_MAX)
            return;
        g->nkeys++;
    }
    snprintf(g->keys[i].from, sizeof g->keys[i].from, "%s", from);
    snprintf(g->keys[i].to, sizeof g->keys[i].to, "%s", to);
}

/* the old <game>.ini of Phases 4-6 */
static void load_old(GameSettings *g, const char *dir, const char *id)
{
    char path[SET_PATH + 32], line[SET_PATH + 64];
    FILE *f;
    snprintf(path, sizeof path, "%s/%s.ini", dir, id);
    if ((f = fopen(path, "r")) == NULL)
        return;
    while (fgets(line, sizeof line, f)) {
        char *eq;
        trim(line);
        if ((eq = strchr(line, '=')) == NULL)
            continue;
        *eq = 0;
        trim(line);
        lower(line);
        trim(eq + 1);
        apply(g, line, eq + 1);
    }
    fclose(f);
}

void settings_load(Settings *s, const char *exe_dir)
{
    char path[SET_PATH + 32], sec[16] = "";
    int seen[GAME_N] = {0}, i;
    FILE *f;
    memset(s, 0, sizeof *s);
    snprintf(s->exe_dir, sizeof s->exe_dir, "%s", exe_dir ? exe_dir : data_directory());
    for (i = 0; i < GAME_N; i++)
        settings_defaults(&s->g[i], game_info[i].id);
    s->launcher_scale = 3;
    nlines = 0;
    snprintf(path, sizeof path, "%s/eob.ini", s->exe_dir);
    if ((f = fopen(path, "r")) != NULL) {
        char line[SET_PATH + 64];
        while (fgets(line, sizeof line, f) && nlines < MAX_LINES) {
            char key[64], *eq;
            trim(line);
            snprintf(lines[nlines++], sizeof lines[0], "%s", line);
            if (!line[0] || line[0] == '#' || line[0] == ';')
                continue;
            if (line[0] == '[') {
                char *e = strchr(line, ']');
                if (e)
                    *e = 0;
                snprintf(sec, sizeof sec, "%s", line + 1);
                trim(sec);
                lower(sec);
                for (i = 0; i < GAME_N; i++)
                    if (!strcmp(sec, game_info[i].id))
                        seen[i] = 1;
                continue;
            }
            if ((eq = strchr(line, '=')) == NULL)
                continue;
            *eq = 0;
            snprintf(key, sizeof key, "%s", line);
            trim(key);
            lower(key);
            trim(eq + 1);
            if (!strcmp(sec, "launcher")) {
                if (!strcmp(key, "last"))
                    snprintf(s->last, sizeof s->last, "%s", eq + 1);
                else if (!strcmp(key, "scale")) {
                    s->launcher_scale = atoi(eq + 1);
                    if (s->launcher_scale < 2 || s->launcher_scale > 6)
                        s->launcher_scale = 3;
                } else if (!strcmp(key, "window"))
                    snprintf(s->launcher_window, sizeof s->launcher_window, "%s", eq + 1);
                continue;
            }
            for (i = 0; i < GAME_N; i++)
                if (!strcmp(sec, game_info[i].id))
                    apply(&s->g[i], key, eq + 1);
        }
        fclose(f);
    }
    for (i = 0; i < GAME_N; i++)
        if (!seen[i])
            load_old(&s->g[i], s->exe_dir, game_info[i].id);
}

GameSettings *settings_game(Settings *s, const char *id)
{
    const GameInfo *g = game_find(id);
    return g ? &s->g[g - game_info] : NULL;
}

/* the value of a known key, or NULL for a key this version does not write */
static int known_key(const char *k)
{
    static const char *const keys[] = {"game", "save", "graphics", "sound", "mouse", "scale", "fullscreen",
                                       "automap_panel", "automap_debug", "last", "scale_mode", "filter", "rules",
                                       "patch", "music", "midi_device", "speed", "high_contrast", "no_flash",
                                       "all_attack", "max_stats",
                                       "window"};
    size_t i;
    if (!strncmp(k, "key.", 4))
        return 1;
    for (i = 0; i < sizeof keys / sizeof keys[0]; i++)
        if (!strcmp(k, keys[i]))
            return 1;
    return 0;
}

static void write_section(FILE *f, const char *sec, const Settings *s)
{
    int i, j;
    char cur[16] = "";
    /* the keys of the old file this version does not know, as they were */
    for (j = 0; j < nlines; j++) {
        const char *l = lines[j];
        if (l[0] == '[') {
            const char *e = strchr(l, ']');
            size_t n = e ? (size_t)(e - l - 1) : strlen(l) - 1;
            snprintf(cur, sizeof cur, "%.*s", (int)(n < sizeof cur ? n : sizeof cur - 1), l + 1);
            lower(cur);
            continue;
        }
        if (!strcmp(cur, sec) && l[0] && l[0] != '#' && l[0] != ';' && strchr(l, '=')) {
            char key[64];
            snprintf(key, sizeof key, "%.*s", (int)(strchr(l, '=') - l), l);
            trim(key);
            lower(key);
            if (!known_key(key))
                fprintf(f, "%s\n", l);
        }
    }
    if (!strcmp(sec, "launcher")) {
        if (s->last[0])
            fprintf(f, "last=%s\n", s->last);
        if (s->launcher_scale != 3)
            fprintf(f, "scale=%d\n", s->launcher_scale);
        if (s->launcher_window[0])
            fprintf(f, "window=%s\n", s->launcher_window);
        return;
    }
    for (i = 0; i < GAME_N; i++)
        if (!strcmp(sec, game_info[i].id)) {
            const GameSettings *g = &s->g[i];
            if (g->game[0])
                fprintf(f, "game=%s\n", g->game);
            if (g->save[0])
                fprintf(f, "save=%s\n", g->save);
            fprintf(f, "graphics=%s\nsound=%s\nmouse=%d\nscale=%d\nfullscreen=%d\nautomap_panel=%d\n"
                       "automap_debug=%d\n", g->graphics, g->sound, g->mouse, g->scale, g->fullscreen,
                    g->automap_panel, g->automap_debug);
            fprintf(f, "scale_mode=%s\nfilter=%s\nspeed=%d\nhigh_contrast=%d\nno_flash=%d\n", g->scale_mode,
                    g->filter, g->speed, g->high_contrast, g->no_flash);
            fprintf(f, "max_stats=%d\n", g->max_stats);
            if (i <= 1)                 /* EOB1 and EOB2 (EOB3 has its own ALL ATTACK) */
                fprintf(f, "all_attack=%d\n", g->all_attack);
            if (i == 0) {
                fprintf(f, "rules=%s\n", g->rules);
                if (g->patch[0])
                    fprintf(f, "patch=%s\n", g->patch);
            }
            if (i == 2) {
                fprintf(f, "music=%s\n", g->music);
                if (g->midi_device[0])
                    fprintf(f, "midi_device=%s\n", g->midi_device);
            }
            for (j = 0; j < g->nkeys; j++)
                fprintf(f, "key.%s=%s\n", g->keys[j].from, g->keys[j].to);
            if (g->window[0])
                fprintf(f, "window=%s\n", g->window);
        }
}

int settings_save(const Settings *s)
{
    static const char *const secs[] = {"launcher", "eob1", "eob2", "eob3"};
    char path[SET_PATH + 32], tmp[SET_PATH + 40];
    size_t i;
    FILE *f;
    snprintf(path, sizeof path, "%s/eob.ini", s->exe_dir);
    snprintf(tmp, sizeof tmp, "%s.new", path);
    if ((f = fopen(tmp, "w")) == NULL)
        return -1;
    fprintf(f, "# Eye of the Beholder Trilogy 64bit: the settings (docs/9b-phase7.md section 4.3)\n");
    for (i = 0; i < sizeof secs / sizeof secs[0]; i++) {
        fprintf(f, "\n[%s]\n", secs[i]);
        write_section(f, secs[i], s);
    }
    if (fclose(f))
        return -1;
#ifdef _WIN32
    if (!MoveFileExA(tmp, path, MOVEFILE_REPLACE_EXISTING))
        return -1;
#else
    if (rename(tmp, path))
        return -1;
#endif
    return 0;
}

void settings_path(const Settings *s, const char *dir, char *out, size_t cap)
{
    int absolute = dir[0] == '/' || dir[0] == '\\' || (dir[0] && dir[1] == ':');
    if (absolute)
        snprintf(out, cap, "%s", dir);
    else
        snprintf(out, cap, "%s/%s", s->exe_dir, dir);
}

void settings_save_dir(const Settings *s, const char *id, char *out, size_t cap)
{
    const GameInfo *gi = game_find(id);
    const GameSettings *g = gi ? &s->g[gi - game_info] : NULL;
    char rel[64];
    snprintf(rel, sizeof rel, "save/%s", gi ? gi->id : id);
    settings_path(s, g && g->save[0] ? g->save : rel, out, cap);
}
