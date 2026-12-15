/* SPDX-License-Identifier: GPL-3.0-or-later */
/* automap.c: the automap's state, what the party has seen, the sidecars and the map screen (automap.h,
   docs/9a-phase6.md sections 4.3-4.4). The current level's model is the level's files' (model.h) with the live
   walls (EOB1/EOB2, the inspector's squares) or the live objects (EOB3, insp_features) laid over it, rebuilt each
   frame; other levels are shown as the files have them. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#ifdef _WIN32
#include <direct.h>
#else
#include <sys/stat.h>
#endif
#include "automap.h"
#include "draw.h"
#include "model.h"
#include "wwfile.h"
#include "materials.h"
#include "oblique.h"
#include "../inspect/inspect.h"

#define NKEY 40                         /* levels: EOB1/EOB3 the level, EOB2 level * 2 + sub */
#define MAXNOTES 512
#define NOTE_LEN 60

enum { SEEN = 1, FACE_N = 2, VISITED = 32 };    /* seen[]: the square, its four faces (FACE_N << dir), stood on */
enum { L_MONSTERS = 1, L_ITEMS = 2, L_NOTES = 4, L_BUTTONS = 8, L_ILLUSION = 16 };

typedef struct { int key, cell; char text[NOTE_LEN + 1]; } Note;

static int game;                        /* 1, 2, 3; 0: no automap */
static char gamedir[600], savedir[600];
static uint8_t seen[NKEY][AM_W * AM_H];
static Note notes[MAXNOTES];
static int nnotes;

static int open_, reveal, peek;
static int oblique, rotation, help_open;
static int remembered_wallset[NKEY];
static int layers = L_ITEMS | L_NOTES | L_BUTTONS;     /* section 8 D6: monsters and illusionary walls off */
static int zoom = 0;                    /* 0: automatic fit; else pixels a square, with an explicit centre */
static double pan_x, pan_y;             /* world centre minus .5; retain fractions through zoom steps */
static int browse = -1;                 /* the level shown (a key), -1: the party's */
static int mouse_x = -1, mouse_y = -1;
static int editing;                     /* a note being typed */
static int edit_key, edit_cell;
static char edit_buf[NOTE_LEN + 1];
static char message[80];                /* a line at the bottom for a few seconds */
static int message_frames;

static InspPos now, before;
static int now_key = -1;
static AmLevel live;                    /* the party's level, live */
static int live_ok;
static AmLevel shown;                   /* another level (the browser), from the files */
static int shown_key = -1, shown_ok;

static int debug_on, debug_open, debug_used;   /* A7: allowed, the panel shown, used since the last load */
static int dbg_slot, dbg_row;
static int pending_slot = -1, pending_frames;   /* EOB1/EOB2: a save read, its sidecar not yet taken */
static int last_w = 640, last_h = 400;  /* am_draw's frame, for the mouse's square */           /* EOB1/EOB2: the save file last read, until the game state jumps */

/* ---- levels ------------------------------------------------------------------------------------------------- */
static int key_of(int level, int sub)
{
    int k = game == 2 ? level * 2 + sub : level;
    return k >= 0 && k < NKEY ? k : -1;
}

static void level_of(int key, int *level, int *sub)
{
    *level = game == 2 ? key / 2 : key;
    *sub = game == 2 ? key % 2 : 0;
}

static int load_files(AmLevel *lv, int key)
{
    int level, sub;
    level_of(key, &level, &sub);
    if (game == 3)
        return am_load_eob3(lv, gamedir, level, NULL, 0) == 0;
    return am_load_eob12(lv, game, gamedir, level, sub) == 0;
}

static AmLevel base;                    /* EOB1/EOB2: the current level's files, the live walls laid on a copy */
static int base_key = -1, base_ok;

static void refresh_live(void)
{
    live_ok = 0;
    if (!now.valid || now_key < 0)
        return;
    if (game == 3) {
        static InspFeature feats[1000];
        static Am3Live lv3[1000];
        int n = insp_features(feats, 1000), i;
        for (i = 0; i < n; i++) {
            lv3[i].index = feats[i].index;
            lv3[i].x = feats[i].x;
            lv3[i].y = feats[i].y;
            lv3[i].region = feats[i].region;
            lv3[i].decflags = feats[i].decflags;
        }
        live_ok = am_load_eob3(&live, gamedir, now.level, lv3, n) == 0;
        return;
    }
    if (base_key != now_key) {
        base_key = now_key;
        base_ok = load_files(&base, now_key);
    }
    if (base_ok) {
        static uint8_t walls[AM_W * AM_H][4];
        int i;
        live = base;
        for (i = 0; i < AM_W * AM_H; i++) {
            InspCell c;
            if (insp_cell(i % AM_W, i / AM_W, &c))
                memcpy(walls[i], c.wall, 4);
            else
                memcpy(walls[i], base.c[i].wall, 4);
        }
        am_set_walls(&live, (const uint8_t(*)[4])walls);
        live_ok = 1;
    }
}

static const AmLevel *level_shown(int *key)
{
    *key = browse >= 0 ? browse : now_key;
    if (*key < 0)
        return NULL;
    if (*key == now_key)
        return live_ok ? &live : NULL;
    if (shown_key != *key) {
        shown_key = *key;
        shown_ok = load_files(&shown, *key);
    }
    return shown_ok ? &shown : NULL;
}

/* ---- what the party sees ------------------------------------------------------------------------------------ */
static const int DX[4] = { 0, 1, 0, -1 }, DY[4] = { -1, 0, 1, 0 };

static int passable(const AmCell *c)
{
    return c->kind == AM_FLOOR || c->kind == AM_ILLUSION || (c->kind == AM_DOOR && c->open);
}

/* EOB1/EOB2: the squares the 3D view draws, three ahead and up to two aside, as far as open squares let the view
   reach (a square seen from an open one: its face toward it) */
static void see_eob12(int key)
{
    static uint8_t reach[AM_W * AM_H];
    int d = now.dir & 3, fx = DX[d], fy = DY[d], rx = DX[(d + 1) & 3], ry = DY[(d + 1) & 3];
    int depth, side;
    memset(reach, 0, sizeof reach);
    reach[now.y * AM_W + now.x] = 1;
    seen[key][now.y * AM_W + now.x] |= SEEN | VISITED | 0x1E;
    for (depth = 0; depth <= 3; depth++)
        for (side = -2; side <= 2; side++) {
            int x = now.x + fx * depth + rx * side, y = now.y + fy * depth + ry * side, k;
            const AmCell *c;
            if (x < 0 || y < 0 || x >= AM_W || y >= AM_H || !reach[y * AM_W + x])
                continue;
            c = &live.c[y * AM_W + x];
            if (!passable(c) && !(x == now.x && y == now.y))
                continue;
            /* from an open square: ahead, and to the sides away from the middle */
            for (k = 0; k < 4; k++) {
                int nd = k == 0 ? d : k == 1 ? (d + 1) & 3 : k == 2 ? (d + 3) & 3 : -1, nx, ny;
                if (nd < 0)
                    continue;
                if (k == 1 && side < 0)
                    continue;
                if (k == 2 && side > 0)
                    continue;
                nx = x + DX[nd];
                ny = y + DY[nd];
                if (nx < 0 || ny < 0 || nx >= AM_W || ny >= AM_H)
                    continue;
                seen[key][ny * AM_W + nx] |= (uint8_t)(SEEN | FACE_N << ((nd + 2) & 3));
                seen[key][y * AM_W + x] |= (uint8_t)(SEEN | FACE_N << nd);
                {
                    int ndepth = (nx - now.x) * fx + (ny - now.y) * fy, nside = (nx - now.x) * rx + (ny - now.y) * ry;
                    if (ndepth >= 0 && ndepth <= 3 && nside >= -2 && nside <= 2)
                        reach[ny * AM_W + nx] = 1;
                }
            }
        }
}

static void see(void)
{
    int key = now_key;
    if (key < 0 || !live_ok)
        return;
    /* while a level loads the party's square is not yet its own (0,0 in rock): nothing is seen then */
    if (!passable(&live.c[now.y * AM_W + now.x]) && live.c[now.y * AM_W + now.x].kind != AM_DOOR)
        return;
    if (game == 3) {
        int xs[18], ys[18], n = insp_visible(xs, ys, 18), i;
        seen[key][now.y * AM_W + now.x] |= SEEN | VISITED | 0x1E;
        for (i = 0; i < n; i++)
            seen[key][ys[i] * AM_W + xs[i]] |= SEEN | 0x1E;
        if (getenv("EOB_AUTOMAP_LOG") && (now.x != before.x || now.y != before.y || now.dir != before.dir)) {
            fprintf(stderr, "automap: at %d,%d dir %d sees", now.x, now.y, now.dir);
            for (i = 0; i < n; i++)
                fprintf(stderr, " %d,%d", xs[i], ys[i]);
            fputc('\n', stderr);
        }
        /* the lists come a step late and hold only the blocks the renderer draws something on: the view's cone as
           for EOB1/EOB2 as well */
    }
    see_eob12(key);
}

/* ---- the sidecars ------------------------------------------------------------------------------------------- */
static void sidecar_path(char *out, size_t cap, int slot)
{
    snprintf(out, cap, "%s/automap/slot_%02d.map", savedir, slot);
}

static void make_dir(const char *path)
{
#ifdef _WIN32
    _mkdir(path);
#else
    mkdir(path, 0777);
#endif
}

/* Presentation preferences are independent of exploration and the game's saves. */
static void load_view(void)
{
    char path[700], name[16];
    int style, turn;
    FILE *f;
    oblique = rotation = 0;
    if (!savedir[0])
        return;
    snprintf(path, sizeof path, "%s/automap/view.cfg", savedir);
    if (!(f = fopen(path, "r")))
        return;
    if (fscanf(f, "EOBMAPVIEW 1 %15s %d %d", name, &style, &turn) == 3 &&
        !strcmp(name, game == 1 ? "eob1" : game == 2 ? "eob2" : "eob3") &&
        style >= 0 && style <= 1 && turn >= 0 && turn < 4) {
        oblique = style;
        rotation = turn;
    }
    fclose(f);
}

static void save_view(void)
{
    char path[700], dir[700];
    FILE *f;
    if (!savedir[0])
        return;
    snprintf(dir, sizeof dir, "%s/automap", savedir);
    make_dir(dir);
    snprintf(path, sizeof path, "%s/view.cfg", dir);
    if (!(f = fopen(path, "w")))
        return;
    fprintf(f, "EOBMAPVIEW 1 %s %d %d\n", game == 1 ? "eob1" : game == 2 ? "eob2" : "eob3", oblique, rotation);
    fclose(f);
}

static void forget(void)
{
    memset(seen, 0, sizeof seen);
    nnotes = 0;
    browse = -1;
    debug_used = 0;
}

static void save_sidecar(int slot)
{
    char path[700], dir[700];
    FILE *f;
    int k, i;
    if (!savedir[0] || slot < 0)
        return;
    snprintf(dir, sizeof dir, "%s/automap", savedir);
    make_dir(dir);
    sidecar_path(path, sizeof path, slot);
    if (!(f = fopen(path, "wb")))           /* the same bytes on every system: LF line ends */
        return;
    fprintf(f, "EOBAUTOMAP 1 %s\npos %d %d %d %d\n", game == 1 ? "eob1" : game == 2 ? "eob2" : "eob3",
            now.valid ? now.level : -1, now.sub, now.x, now.y);
    for (k = 0; k < NKEY; k++) {
        int any = 0;
        for (i = 0; i < AM_W * AM_H && !any; i++)
            any = seen[k][i] != 0;
        if (!any)
            continue;
        fprintf(f, "seen %d ", k);
        for (i = 0; i < AM_W * AM_H; i++)
            fprintf(f, "%02x", seen[k][i]);
        fputc('\n', f);
    }
    if (debug_used)                     /* A7: the debug tools were used before this save */
        fprintf(f, "debug 1\n");
    for (i = 0; i < nnotes; i++)
        fprintf(f, "note %d %d %s\n", notes[i].key, notes[i].cell, notes[i].text);
    fclose(f);
    if (getenv("EOB_AUTOMAP_LOG"))
        fprintf(stderr, "automap: slot %d saved at %d.%d %d,%d\n", slot, now.level, now.sub, now.x, now.y);
}

/* the slot's sidecar into the state; want_pos: only when its party square is that one. 1 when loaded */
static int load_sidecar(int slot, const InspPos *want_pos)
{
    char path[700], line[2200];
    FILE *f;
    int ok = 0;
    if (!savedir[0] || slot < 0)
        return 0;
    sidecar_path(path, sizeof path, slot);
    if (!(f = fopen(path, "r")))
        return 0;
    while (fgets(line, sizeof line, f)) {
        int a, b, c, d, n = 0;
        if (!strncmp(line, "pos ", 4) && sscanf(line + 4, "%d %d %d %d", &a, &b, &c, &d) == 4) {
            if (want_pos && (a != want_pos->level || b != want_pos->sub || c != want_pos->x || d != want_pos->y))
                break;
            forget();
            ok = 1;
        } else if (ok && !strncmp(line, "seen ", 5) && sscanf(line + 5, "%d %n", &a, &n) == 1 && a >= 0 &&
                   a < NKEY) {
            const char *p = line + 5 + n;
            int i;
            for (i = 0; i < AM_W * AM_H && isxdigit((unsigned char)p[0]) && isxdigit((unsigned char)p[1]); i++, p += 2) {
                char h[3] = { p[0], p[1], 0 };
                seen[a][i] = (uint8_t)strtoul(h, NULL, 16);
            }
        } else if (ok && !strncmp(line, "debug ", 6))
            debug_used = atoi(line + 6) != 0;
        else if (ok && !strncmp(line, "note ", 5) && sscanf(line + 5, "%d %d %n", &a, &b, &n) == 2 &&
                   nnotes < MAXNOTES) {
            char *t = line + 5 + n, *e = t + strlen(t);
            while (e > t && (e[-1] == '\n' || e[-1] == '\r'))
                *--e = 0;
            notes[nnotes].key = a;
            notes[nnotes].cell = b;
            snprintf(notes[nnotes].text, sizeof notes[nnotes].text, "%s", t);
            nnotes++;
        }
    }
    fclose(f);
    if (ok && getenv("EOB_AUTOMAP_LOG"))
        fprintf(stderr, "automap: slot %d loaded\n", slot);
    return ok;
}

static int slot_of(const char *dos_name)
{
    char n[96];
    const char *b = dos_name;
    size_t i;
    int s;
    for (i = 0; dos_name[i] && i + 1 < sizeof n; i++)
        n[i] = (char)toupper((unsigned char)dos_name[i]);
    n[i] = 0;
    if (game == 3) {
        const char *p = strstr(n, "ITEMS_");
        if (p && sscanf(p + 6, "%2d.BIN", &s) == 1 && p[8] == '.')
            return s;
        return -1;
    }
    for (i = 0; n[i]; i++)
        if (n[i] == '\\' || n[i] == '/' || n[i] == ':')
            b = n + i + 1;
    if (b == dos_name)
        b = n;
    if (game == 1)
        return !strcmp(b, "EOBDATA.SAV") ? 0 : -1;
    if (!strncmp(b, "EOBDATA", 7) && b[7] >= '0' && b[7] <= '9' && !strcmp(b + 8, ".SAV"))
        return b[7] - '0';
    return -1;
}

void am_file_event(const char *dos_name, int wrote)
{
    int slot;
    if (!game || (slot = slot_of(dos_name)) < 0)
        return;
    if (wrote) {
        if (slot > 0 || game != 3)
            save_sidecar(slot);
        if (slot == pending_slot)       /* the read was the save's own (the games reopen the file while saving) */
            pending_slot = -1;
        return;
    }
    if (game == 3) {                    /* EOB3 reads ITEMS_nn.BIN only to load (00: a new game) */
        forget();
        if (slot > 0)
            load_sidecar(slot, NULL);
        return;
    }
    pending_slot = slot;
    pending_frames = 700;               /* about 10 s of frames for the game to finish its restore */
}

/* ---- the frame ---------------------------------------------------------------------------------------------- */
void am_init(const char *g, const char *gd, const char *sd)
{
    game = !strcmp(g, "eob1") ? 1 : !strcmp(g, "eob2") ? 2 : !strcmp(g, "eob3") ? 3 : 0;
    snprintf(gamedir, sizeof gamedir, "%s", gd ? gd : ".");
    snprintf(savedir, sizeof savedir, "%s", sd ? sd : "");
    am_materials_reset();
    memset(remembered_wallset, 0, sizeof remembered_wallset);
    base_key = shown_key = now_key = -1;
    base_ok = shown_ok = live_ok = 0;
    memset(&now, 0, sizeof now);
    memset(&before, 0, sizeof before);
    zoom = pan_x = pan_y = 0;
    open_ = help_open = 0;
    mouse_x = mouse_y = -1;
    load_view();
    forget();
}

void am_update(void)
{
    int jump, start;
    if (!game)
        return;
    before = now;
    if (insp_refresh() && insp_pos()->level > 0)       /* level 0: before the game (EOB1's menus) */
        now = *insp_pos();
    else
        memset(&now, 0, sizeof now);
    now_key = now.valid ? key_of(now.level, now.sub) : -1;
    if (game == 3 && now.valid && now_key >= 0 && now.wallset > 0)
        remembered_wallset[now_key] = now.wallset;
    start = now.valid && !before.valid;
    jump = now.valid && before.valid && (now.level != before.level || now.sub != before.sub ||
                                         abs(now.x - before.x) + abs(now.y - before.y) > 1);
    /* EOB1/EOB2: the sidecar of a save the game read is taken on the first frame the party stands on its square
       (the restore's, with or without a jump); a start without it forgets */
    if (game != 3 && pending_slot >= 0 && now.valid && load_sidecar(pending_slot, &now))
        pending_slot = -1;
    else if (game != 3 && start)
        forget();
    if (pending_slot >= 0 && --pending_frames <= 0)
        pending_slot = -1;
    if (jump && browse >= 0 && !open_)
        browse = -1;
    refresh_live();
    see();
    {
        static unsigned dbg;
        if (getenv("EOB_AUTOMAP_LOG") && ++dbg % 2000 == 1)
            fprintf(stderr, "automap: frame %u game %d valid %d level %d\n", dbg, game, now.valid, now.level);
    }
    if (getenv("EOB_AUTOMAP_LOG") && (now.valid != before.valid || now.level != before.level || jump))
        fprintf(stderr, "automap: valid %d level %d.%d at %d,%d dir %d map %d wallset %d\n", now.valid, now.level,
                now.sub, now.x, now.y, now.dir, live_ok, now.wallset);
    if (message_frames > 0)
        message_frames--;
}

int am_is_open(void) { return open_; }
void am_reveal_all(int on) { reveal = on; }
void am_set_debug(int on)
{
    debug_on = on != 0;
    if (!debug_on)
        debug_open = 0;
}

void am_set_open(int o)
{
    open_ = o != 0;
    editing = 0;
    help_open = 0;
    if (!open_)
        browse = -1;
}

static void say(const char *s)
{
    snprintf(message, sizeof message, "%s", s);
    message_frames = 180;
}

/* ---- drawing ------------------------------------------------------------------------------------------------ */
/* the colours: normal, and high contrast (docs/9c-phase8.md E7, am_set_contrast) */
enum { K_BG, K_FLOOR, K_VISITED, K_WALL, K_EDGE, K_DOOR, K_DOOR_OP, K_ILL, K_BUTTON, K_LEVER, K_NICHE, K_DECOR,
       K_STAIRS, K_TELE, K_PIT, K_PLATE, K_PARTY, K_MONSTER, K_ITEM, K_NOTE, K_TEXT, K_DIM, K_N };
static const uint32_t normal_colors[K_N] = {
    0xFF101014u, 0xFF3A3A44u, 0xFF44444Fu, 0xFF8C8A80u, 0xFFC8C4B4u, 0xFFB0702Cu, 0xFF6FB04Au, 0xFFA050D0u,
    0xFFE0C040u, 0xFFE08030u, 0xFF4090E0u, 0xFFB0A890u, 0xFFFFFFFFu, 0xFF40D0D0u, 0xFF000000u, 0xFF909098u,
    0xFFFFE040u, 0xFFE03030u, 0xFFF0F070u, 0xFF60E0FFu, 0xFFE8E4D8u, 0xFF8A8678u};
static const uint32_t contrast_colors[K_N] = {
    0xFF000000u, 0xFF303030u, 0xFF505050u, 0xFFFFFFFFu, 0xFFFFFFFFu, 0xFFFF8000u, 0xFF00FF00u, 0xFFFF00FFu,
    0xFFFFFF00u, 0xFFFF8000u, 0xFF00A0FFu, 0xFFE0E0E0u, 0xFFFFFFFFu, 0xFF00FFFFu, 0xFF000000u, 0xFFC0C0C0u,
    0xFFFFFF00u, 0xFFFF2020u, 0xFFFFFF80u, 0xFF00FFFFu, 0xFFFFFFFFu, 0xFFC0C0C0u};
static const uint32_t *colors = normal_colors;

void am_set_contrast(int on)
{
    colors = on ? contrast_colors : normal_colors;
}

#define C_BG       colors[K_BG]
#define C_FLOOR    colors[K_FLOOR]
#define C_VISITED  colors[K_VISITED]
#define C_WALL     colors[K_WALL]
#define C_EDGE     colors[K_EDGE]
#define C_DOOR     colors[K_DOOR]
#define C_DOOR_OP  colors[K_DOOR_OP]
#define C_ILL      colors[K_ILL]
#define C_BUTTON   colors[K_BUTTON]
#define C_LEVER    colors[K_LEVER]
#define C_NICHE    colors[K_NICHE]
#define C_DECOR    colors[K_DECOR]
#define C_STAIRS   colors[K_STAIRS]
#define C_TELE     colors[K_TELE]
#define C_PIT      colors[K_PIT]
#define C_PLATE    colors[K_PLATE]
#define C_PARTY    colors[K_PARTY]
#define C_MONSTER  colors[K_MONSTER]
#define C_ITEM     colors[K_ITEM]
#define C_NOTE     colors[K_NOTE]
#define C_TEXT     colors[K_TEXT]
#define C_DIM      colors[K_DIM]

typedef struct {
    int ox, oy, s;                      /* the square (0,0)'s corner and the square's size */
    double fx, fy;                      /* full-map origin before pixel rounding, for stable zoom anchors */
    int key;
    const AmLevel *lv;
    int projected;
    AmOblique projection;
    uint8_t visibility[AM_W * AM_H], floors[AM_W * AM_H];
    const AmMaterials *materials;
} Layout;

static int pixel_round(double x) { return (int)(x >= 0 ? x + 0.5 : x - 0.5); }

static void map_point(const Layout *L, double x, double y, double z, int *px, int *py)
{
    double sx, sy;
    am_oblique_project(&L->projection, x, y, z, &sx, &sy);
    *px = pixel_round(sx);
    *py = pixel_round(sy);
}

static void prepare_projection(Layout *L)
{
    int i;
    L->projected = 1;
    L->projection.rotation = rotation;
    /* Keep material identity for forest wall heights even when contrast mode suppresses texture pixels. */
    L->materials = am_materials_get(gamedir, L->lv, game == 3 && L->key >= 0 ? remembered_wallset[L->key] : 0);
    for (i = 0; i < AM_W * AM_H; i++) {
        const AmCell *c = &L->lv->c[i];
        int sb = reveal || peek ? 0xFF : seen[L->key][i];
        int illusion_known = c->kind == AM_ILLUSION && ((sb & VISITED) || (layers & L_ILLUSION) || reveal);
        L->visibility[i] = (uint8_t)sb;
        L->floors[i] = (uint8_t)((sb & SEEN) && c->kind != AM_SOLID &&
                                 (c->kind != AM_ILLUSION || illusion_known));
    }
}

static int cell_visible(int key, int cell)
{
    return reveal || peek || (seen[key][cell] & SEEN);
}

static int note_at(int key, int cell)
{
    int i;
    for (i = 0; i < nnotes; i++)
        if (notes[i].key == key && notes[i].cell == cell)
            return i;
    return -1;
}

static void draw_cell(AmFrame *f, const Layout *L, int x, int y)
{
    const AmCell *c = &L->lv->c[y * AM_W + x];
    int cell = y * AM_W + x, px = L->ox + x * L->s, py = L->oy + y * L->s, s = L->s, d, t = s >= 12 ? 2 : 1;
    uint8_t sb = reveal || peek ? 0xFF : seen[L->key][cell];
    int illusion_known = c->kind == AM_ILLUSION && ((sb & VISITED) || (layers & L_ILLUSION) || reveal);
    if (!(sb & SEEN))
        return;
    if (c->kind == AM_SOLID || (c->kind == AM_ILLUSION && !illusion_known)) {
        int open_next = 0;
        for (d = 0; d < 4; d++) {               /* rock with nothing open beside it is not drawn */
            int nx = x + DX[d], ny = y + DY[d];
            if (nx >= 0 && ny >= 0 && nx < AM_W && ny < AM_H && L->lv->c[ny * AM_W + nx].kind != AM_SOLID)
                open_next = 1;
        }
        if (!open_next)
            return;
        dr_fill(f, px, py, s, s, C_WALL);
        if (layers & L_BUTTONS)
            for (d = 0; d < 4; d++) {
                uint32_t col = 0;
                int fc = c->face[d];
                if (!(sb & (FACE_N << d)))
                    continue;
                col = fc == AM_F_BUTTON ? C_BUTTON : fc == AM_F_LEVER ? C_LEVER : fc == AM_F_NICHE ? C_NICHE :
                      fc == AM_F_DECOR ? C_DECOR : 0;
                if (!col)
                    continue;
                {
                    int m = s / 3 > 1 ? s / 3 : 1, k = s / 4 > 1 ? s / 4 : 1;
                    if (d == 0) dr_fill(f, px + m, py, s - 2 * m, k, col);
                    if (d == 2) dr_fill(f, px + m, py + s - k, s - 2 * m, k, col);
                    if (d == 1) dr_fill(f, px + s - k, py + m, k, s - 2 * m, col);
                    if (d == 3) dr_fill(f, px, py + m, k, s - 2 * m, col);
                }
            }
        return;
    }
    dr_fill(f, px, py, s, s, sb & VISITED ? C_VISITED : C_FLOOR);
    if (c->kind == AM_ILLUSION)
        dr_frame(f, px + 1, py + 1, s - 2, s - 2, 1, C_ILL);
    /* walls drawn as edges where the next square is solid */
    for (d = 0; d < 4; d++) {
        int nx = x + DX[d], ny = y + DY[d];
        const AmCell *n = nx >= 0 && ny >= 0 && nx < AM_W && ny < AM_H ? &L->lv->c[ny * AM_W + nx] : NULL;
        if (n && n->kind != AM_SOLID)
            continue;
        if (d == 0) dr_fill(f, px, py, s, t, C_EDGE);
        if (d == 2) dr_fill(f, px, py + s - t, s, t, C_EDGE);
        if (d == 1) dr_fill(f, px + s - t, py, t, s, C_EDGE);
        if (d == 3) dr_fill(f, px, py, t, s, C_EDGE);
    }
    if (c->kind == AM_DOOR) {
        uint32_t col = c->open ? C_DOOR_OP : C_DOOR;
        int k = s / 4 > 1 ? s / 4 : 1;
        if (c->face[0] == AM_F_DOOR || c->face[2] == AM_F_DOOR)   /* a passage north-south: the door across it */
            dr_fill(f, px, py + (s - k) / 2, s, k, col);
        else
            dr_fill(f, px + (s - k) / 2, py, k, s, col);
    }
    if (c->feat & AM_PIT)
        dr_disc(f, px + s / 2, py + s / 2, s / 3, C_PIT);
    else if (c->feat & AM_STAIRS) {
        int up = c->to_level >= 0 && c->to_level < L->lv->level, i, n = s >= 10 ? 3 : 2;
        for (i = 0; i < n; i++) {
            int w = s * (i + 1) / (n + 1);
            int yy = py + (up ? s * (i + 1) / (n + 1) : s * (n - i) / (n + 1));
            dr_fill(f, px + (s - w) / 2, yy - 1, w, s >= 10 ? 2 : 1, C_STAIRS);
        }
    } else if ((c->feat & AM_TELEPORT) && ((sb & VISITED) || reveal))
        dr_frame(f, px + s / 4, py + s / 4, s - s / 2, s - s / 2, 1, C_TELE);
    else if ((c->feat & AM_PLATE) && ((sb & VISITED) || reveal))
        dr_fill(f, px + s / 3, py + s / 3, s - 2 * (s / 3), s - 2 * (s / 3), C_PLATE);
    if ((layers & L_NOTES) && note_at(L->key, cell) >= 0)
        dr_fill(f, px + s - (s / 4 > 2 ? s / 4 : 2), py, s / 4 > 2 ? s / 4 : 2, s / 4 > 2 ? s / 4 : 2, C_NOTE);
}

static void projected_party_shape(const Layout *L, int points[6])
{
    double a, b, u, v, vx, vy, length;
    am_oblique_project(&L->projection, now.x + .5, now.y + .5, .03, &a, &b);
    am_oblique_project(&L->projection, now.x + .5 + DX[now.dir & 3] * .4,
                       now.y + .5 + DY[now.dir & 3] * .4, .03, &u, &v);
    vx = u - a; vy = v - b;
    length = (vx < 0 ? -vx : vx) + (vy < 0 ? -vy : vy);
    if (length > 0 && length < 5) { vx *= 5 / length; vy *= 5 / length; }
    points[0] = pixel_round(a + vx); points[1] = pixel_round(b + vy);
    points[2] = pixel_round(a - vx * .7 - vy * .65); points[3] = pixel_round(b - vy * .7 + vx * .65);
    points[4] = pixel_round(a - vx * .7 + vy * .65); points[5] = pixel_round(b - vy * .7 - vx * .65);
}

static void draw_party(AmFrame *f, const Layout *L)
{
    int px = L->ox + now.x * L->s, py = L->oy + now.y * L->s, s = L->s, m = s / 6;
    int cx = px + s / 2, cy = py + s / 2;
    if (L->projected) {
        int points[6];
        projected_party_shape(L, points);
        dr_triangle(f, points[0], points[1], points[2], points[3], points[4], points[5], C_PARTY);
        return;
    }
    switch (now.dir & 3) {
    case 0: dr_triangle(f, cx, py + m, px + m, py + s - m, px + s - m, py + s - m, C_PARTY); break;
    case 1: dr_triangle(f, px + s - m, cy, px + m, py + m, px + m, py + s - m, C_PARTY); break;
    case 2: dr_triangle(f, cx, py + s - m, px + m, py + m, px + s - m, py + m, C_PARTY); break;
    default: dr_triangle(f, px + m, cy, px + s - m, py + m, px + s - m, py + s - m, C_PARTY); break;
    }
}

static InspMonster mons[64];
static int nmons;
static InspItem items[600];
static int nitems;

static void read_things(void)
{
    int i, k = 0;
    nmons = now.valid ? insp_monsters(mons, 64) : 0;
    nitems = now.valid ? insp_items(items, 600) : 0;
    if (game == 3)                      /* EOB3: the items are objects 0-999; the features are drawn by the model */
        for (i = 0; i < nitems; i++)
            if (items[i].index < 1000)
                items[k++] = items[i];
    if (game == 3)
        nitems = k;
}

static void draw_things(AmFrame *f, const Layout *L)
{
    int i, s = L->s, r = s / 6 > 1 ? s / 6 : 1;
    if (L->key != now_key)
        return;
    if (layers & L_ITEMS)
        for (i = 0; i < nitems; i++) {
            int cell = items[i].y * AM_W + items[i].x;
            if (items[i].x < 0 || items[i].y < 0 || items[i].x >= AM_W || items[i].y >= AM_H ||
                !cell_visible(L->key, cell))
                continue;
            if (L->projected) {
                int px, py;
                map_point(L, items[i].x + .25, items[i].y + .75, .03, &px, &py);
                dr_fill(f, px - r / 2, py - r / 2, r + 1, r + 1, C_ITEM);
            } else
                dr_fill(f, L->ox + items[i].x * s + s / 4 - r / 2, L->oy + items[i].y * s + s * 3 / 4 - r / 2, r + 1, r + 1,
                        C_ITEM);
        }
    if (layers & L_MONSTERS)
        for (i = 0; i < nmons; i++) {
            int cell = mons[i].y * AM_W + mons[i].x;
            if (mons[i].x < 0 || mons[i].y < 0 || mons[i].x >= AM_W || mons[i].y >= AM_H ||
                !cell_visible(L->key, cell))
                continue;
            if (L->projected) {
                int px, py;
                map_point(L, mons[i].x + .75, mons[i].y + .25, .03, &px, &py);
                dr_disc(f, px, py, r + 1, C_MONSTER);
            } else
                dr_disc(f, L->ox + mons[i].x * s + s * 3 / 4, L->oy + mons[i].y * s + s / 4, r + 1, C_MONSTER);
        }
}

static void level_name(int key, const AmLevel *lv, char *out, size_t cap)
{
    int level, sub;
    level_of(key, &level, &sub);
    if (game == 3 && lv)
        snprintf(out, cap, "%s", lv->maze);
    else if (game == 2 && sub)
        snprintf(out, cap, "Level %d (part %d)", level, sub + 1);
    else
        snprintf(out, cap, "Level %d", level);
}

static void layout_full(AmFrame *f, Layout *L)
{
    int avail_w = f->w - 8, avail_h = f->h - 2 * 14 - 8, fit = avail_w < avail_h ? avail_w / AM_W : avail_h / AM_H;
    L->projected = 0;
    if (oblique) {
        int i, any = 0;
        double xmin = AM_W, xmax = 0, ymin = AM_H, ymax = 0;
        double minx = 1e9, miny = 1e9, maxx = -1e9, maxy = -1e9, scale;
        prepare_projection(L);
        L->projection.ox = L->projection.oy = 0;
        L->projection.s = 1;
        /* Fit discovered cells only; unknown geometry cannot affect the fitted silhouette. */
        for (i = 0; i < AM_W * AM_H; i++)
            if (L->visibility[i] & SEEN) {
                double x = i % AM_W, y = i / AM_W;
                /* Reveal uses the whole model, but unconnected solid rock contributes no map content. */
                if (reveal || peek) {
                    int d, relevant = L->floors[i];
                    for (d = 0; !relevant && d < 4; d++) {
                        int nx = (int)x + DX[d], ny = (int)y + DY[d];
                        if (nx >= 0 && ny >= 0 && nx < AM_W && ny < AM_H && L->floors[ny * AM_W + nx])
                            relevant = 1;
                    }
                    if (!relevant) continue;
                }
                if (x < xmin) xmin = x; if (x + 1 > xmax) xmax = x + 1;
                if (y < ymin) ymin = y; if (y + 1 > ymax) ymax = y + 1;
                any = 1;
            }
        if (!any) { xmin = ymin = 0; xmax = AM_W; ymax = AM_H; }
        if (xmax - xmin < 8) { double middle = (xmax + xmin) / 2; xmin = middle - 4; xmax = middle + 4; }
        if (ymax - ymin < 8) { double middle = (ymax + ymin) / 2; ymin = middle - 4; ymax = middle + 4; }
        for (i = 0; i < 4; i++) {
            double x, y;
            am_oblique_project(&L->projection, i & 1 ? xmax : xmin, i & 2 ? ymax : ymin, 0, &x, &y);
            if (x < minx) minx = x; if (x > maxx) maxx = x;
            if (y - .8 < miny) miny = y - .8; if (y > maxy) maxy = y;
        }
        scale = (avail_w - 8) / (maxx - minx);
        if (scale > (avail_h - 8) / (maxy - miny)) scale = (avail_h - 8) / (maxy - miny);
        if (scale > 64) scale = 64;
        if (scale < 2) scale = 2;
        L->s = zoom ? zoom : (int)scale;
        L->projection.s = L->s;
        if (zoom) {
            double x, y;
            am_oblique_project(&L->projection, pan_x + .5, pan_y + .5, 0, &x, &y);
            L->projection.ox = f->w / 2.0 - x;
            L->projection.oy = f->h / 2.0 - y;
        } else {
            L->projection.ox = f->w / 2.0 - L->s * (minx + maxx) / 2;
            L->projection.oy = f->h / 2.0 - L->s * (miny + maxy) / 2;
        }
        L->fx = L->projection.ox; L->fy = L->projection.oy;
        L->ox = pixel_round(L->fx); L->oy = pixel_round(L->fy);
        return;
    }
    if (fit < 2)
        fit = 2;
    L->s = zoom ? zoom : fit;
    if (!zoom) {
        L->ox = (f->w - L->s * AM_W) / 2;
        L->oy = 14 + 4 + (avail_h - L->s * AM_H) / 2;
        L->fx = L->ox; L->fy = L->oy;
    } else {
        /* Both axes keep the same world centre even when just one exceeds the viewport. */
        L->fx = f->w / 2.0 - (pan_x + .5) * L->s;
        L->fy = f->h / 2.0 - (pan_y + .5) * L->s;
        L->ox = pixel_round(L->fx); L->oy = pixel_round(L->fy);
    }
}

static int hit_rect(int x, int y, int w, int h)
{
    return mouse_x >= x && mouse_y >= y && mouse_x < x + w && mouse_y < y + h;
}

static int hit_disc(int x, int y, int r)
{
    int dx = mouse_x - x, dy = mouse_y - y;
    return dx * dx + dy * dy <= r * r + r;
}

static int hit_triangle(int ax, int ay, int bx, int by, int cx, int cy)
{
    long area = (long)(bx - ax) * (cy - ay) - (long)(cx - ax) * (by - ay);
    long a = (long)(bx - ax) * (mouse_y - ay) - (long)(by - ay) * (mouse_x - ax);
    long b = (long)(cx - bx) * (mouse_y - by) - (long)(cy - by) * (mouse_x - bx);
    long c = (long)(ax - cx) * (mouse_y - cy) - (long)(ay - cy) * (mouse_x - cx);
    return area && ((a >= 0 && b >= 0 && c >= 0) || (a <= 0 && b <= 0 && c <= 0));
}

static int hit_line(int x0, int y0, int x1, int y1)
{
    int dx = abs(x1 - x0), sx = x0 < x1 ? 1 : -1;
    int dy = -abs(y1 - y0), sy = y0 < y1 ? 1 : -1, e = dx + dy;
    if (mouse_x < (x0 < x1 ? x0 : x1) || mouse_x > (x0 > x1 ? x0 : x1) ||
        mouse_y < (y0 < y1 ? y0 : y1) || mouse_y > (y0 > y1 ? y0 : y1)) return 0;
    for (;;) {
        int e2;
        if (mouse_x == x0 && mouse_y == y0) return 1;
        if (x0 == x1 && y0 == y1) return 0;
        e2 = 2 * e;
        if (e2 >= dy) { e += dy; x0 += sx; }
        if (e2 <= dx) { e += dx; y0 += sy; }
    }
}

static uint32_t projected_face_mark_color(const Layout *L, int x, int y, int d)
{
    int cell = y * AM_W + x, nx = x + DX[d], ny = y + DY[d], fc = L->lv->c[cell].face[d];
    if (!(layers & L_BUTTONS) || !(L->visibility[cell] & SEEN) ||
        !(L->visibility[cell] & (FACE_N << d)) || nx < 0 || ny < 0 || nx >= AM_W || ny >= AM_H ||
        !L->floors[ny * AM_W + nx]) return 0;
    /* The original art already depicts noninteractive decoration. A generic square obscures it,
       especially on EOB3 forest faces; high contrast keeps the semantic mark without that art. */
    return fc == AM_F_BUTTON ? C_BUTTON : fc == AM_F_LEVER ? C_LEVER : fc == AM_F_NICHE ? C_NICHE :
           fc == AM_F_DECOR && colors == contrast_colors ? C_DECOR : 0;
}

static void projected_door_shape(const Layout *L, int x, int y, const AmCell *c, int points[8])
{
    int across = c->face[0] == AM_F_DOOR || c->face[2] == AM_F_DOOR;
    double x0 = x + (across ? .05 : .5), y0 = y + (across ? .5 : .05);
    double x1 = x + (across ? .95 : .5), y1 = y + (across ? .5 : .95), z = c->open ? .04 : .26;
    map_point(L, x0, y0, .01, &points[0], &points[1]); map_point(L, x1, y1, .01, &points[2], &points[3]);
    map_point(L, x1, y1, z, &points[4], &points[5]); map_point(L, x0, y0, z, &points[6], &points[7]);
}

/* Foreground symbols win over the terrain they cover, in the reverse of their draw order. */
static int projected_overlay_pick(const Layout *L)
{
    int i, px, py, r = L->s / 6 > 1 ? L->s / 6 : 1, radius = L->s / 6 > 2 ? L->s / 6 : 2;
    if (L->key == now_key) {
        if (now.valid) {
            int p[6];
            projected_party_shape(L, p);
            if (hit_triangle(p[0], p[1], p[2], p[3], p[4], p[5])) return now.y * AM_W + now.x;
        }
        if (layers & L_MONSTERS)
            for (i = nmons - 1; i >= 0; i--) {
                int x = mons[i].x, y = mons[i].y;
                if (x < 0 || y < 0 || x >= AM_W || y >= AM_H || !cell_visible(L->key, y * AM_W + x)) continue;
                map_point(L, x + .75, y + .25, .03, &px, &py);
                if (hit_disc(px, py, r + 1)) return y * AM_W + x;
            }
        if (layers & L_ITEMS)
            for (i = nitems - 1; i >= 0; i--) {
                int x = items[i].x, y = items[i].y;
                if (x < 0 || y < 0 || x >= AM_W || y >= AM_H || !cell_visible(L->key, y * AM_W + x)) continue;
                map_point(L, x + .25, y + .75, .03, &px, &py);
                if (hit_rect(px - r / 2, py - r / 2, r + 1, r + 1)) return y * AM_W + x;
            }
    }
    for (i = AM_W * AM_H - 1; i >= 0; i--) {
        const AmCell *c = &L->lv->c[i];
        int x = i % AM_W, y = i / AM_W, sb = L->visibility[i], d;
        if (!(sb & SEEN)) continue;
        map_point(L, x + .5, y + .5, .03, &px, &py);
        if ((layers & L_NOTES) && note_at(L->key, i) >= 0 &&
            hit_rect(px + radius, py - radius * 2, radius + 1, radius + 1)) return i;
        if (L->floors[i]) {
            if (c->feat & AM_PIT) {
                if (hit_disc(px, py, radius + 1)) return i;
            } else if (c->feat & AM_STAIRS) {
                int j, up = c->to_level >= 0 && c->to_level < L->lv->level;
                for (j = 0; j < 3; j++) {
                    int w = (j + 1) * radius / 2 + 1, yy = py + (up ? j - 1 : 1 - j) * 2;
                    if (hit_rect(px - w, yy, w * 2 + 1, 1)) return i;
                }
            } else if ((c->feat & AM_TELEPORT) && ((sb & VISITED) || reveal)) {
                if (hit_rect(px - radius, py - radius, radius * 2 + 1, 1) ||
                    hit_rect(px - radius, py + radius, radius * 2 + 1, 1) ||
                    hit_rect(px - radius, py - radius, 1, radius * 2 + 1) ||
                    hit_rect(px + radius, py - radius, 1, radius * 2 + 1)) return i;
            } else if ((c->feat & AM_PLATE) && ((sb & VISITED) || reveal) &&
                       hit_rect(px - radius / 2, py - radius / 2, radius + 1, radius + 1)) return i;
            if (c->kind == AM_DOOR) {
                int p[8];
                projected_door_shape(L, x, y, c, p);
                if (hit_triangle(p[0], p[1], p[2], p[3], p[4], p[5]) ||
                    hit_triangle(p[0], p[1], p[4], p[5], p[6], p[7]) ||
                    hit_line(p[6], p[7], p[4], p[5])) return i;
            }
        }
        if (layers & L_BUTTONS)
            for (d = 3; d >= 0; d--) {
                if (!projected_face_mark_color(L, x, y, d)) continue;
                map_point(L, x + .5 + DX[d] * .48, y + .5 + DY[d] * .48, .1, &px, &py);
                if (hit_rect(px - radius / 2, py - radius / 2, radius + 1, radius + 1)) return i;
            }
    }
    return -1;
}

static int hovered(const Layout *L)
{
    int x, y;
    if (L->projected) {
        int face, overlay;
        if (mouse_x < 0 || mouse_y < 14 || mouse_y >= last_h - 14)
            return -1;
        overlay = projected_overlay_pick(L);
        if (overlay >= 0) return overlay;
        return am_oblique_pick(&L->projection, L->lv, L->visibility, L->floors, L->materials,
                               colors == contrast_colors, mouse_x, mouse_y, &face);
    }
    if (mouse_x < 0 || mouse_x < L->ox || mouse_y < L->oy)
        return -1;
    x = (mouse_x - L->ox) / L->s;
    y = (mouse_y - L->oy) / L->s;
    return x >= 0 && y >= 0 && x < AM_W && y < AM_H ? y * AM_W + x : -1;
}

/* EOB1/EOB2: ITEM.DAT's item names (u16 items, 14 bytes each, u16 names, 35 bytes each), read once */
static char (*item_names)[36];
static int n_item_names = -1;

static const char *item_name(const InspItem *it)
{
    if (game == 3)
        return it->name[0] ? it->name : "an item";
    if (n_item_names < 0) {
        uint32_t size, p, k, n;
        uint8_t *b = ww_read(gamedir, "ITEM.DAT", &size);
        n_item_names = 0;
        if (b && size >= 2 && (p = 2 + 14u * (b[0] | b[1] << 8)) + 2 <= size) {
            n = b[p] | b[p + 1] << 8;
            p += 2;
            item_names = (char (*)[36])calloc(n ? n : 1, sizeof *item_names);
            for (k = 0; item_names && k < n && p + 35 <= size; k++, p += 35) {
                memcpy(item_names[k], b + p, 35);
                item_names[k][35] = 0;
            }
            n_item_names = item_names ? (int)k : 0;
        }
        free(b);
    }
    {
        int k = it->flags & 0x40 ? it->name_id : it->name_unid;
        return k >= 0 && k < n_item_names && item_names[k][0] ? item_names[k] : "an item";
    }
}

static void tooltip(AmFrame *f, const Layout *L, int cell)
{
    char lines[8][80];
    int n = 0, i, w = 0, x, y;
    const AmCell *c = &L->lv->c[cell];
    if (!cell_visible(L->key, cell))
        return;
    if (c->feat & AM_STAIRS) {
        if (c->to_level >= 0 && c->to_level != L->lv->level)
            snprintf(lines[n++], 80, "%s to level %d", c->feat & AM_PIT ? "Pit" : "Stairs", c->to_level);
        else
            snprintf(lines[n++], 80, "Stairs");
    }
    if ((c->feat & AM_TELEPORT) && ((seen[L->key][cell] & VISITED) || reveal))
        snprintf(lines[n++], 80, "Teleporter");
    if (c->kind == AM_DOOR)
        snprintf(lines[n++], 80, c->open ? "Door (open)" : "Door");
    if (L->key == now_key) {
        for (i = 0; i < nmons && n < 6; i++)
            if ((layers & L_MONSTERS) && mons[i].y * AM_W + mons[i].x == cell)
            {
                if (mons[i].name[0])
                    snprintf(lines[n++], 80, "%s: %d hp", mons[i].name, mons[i].hp);
                else
                    snprintf(lines[n++], 80, "Monster (type %d): %d/%d hp", mons[i].type, mons[i].hp, mons[i].hpmax);
            }
        for (i = 0; i < nitems && n < 6; i++)
            if ((layers & L_ITEMS) && items[i].y * AM_W + items[i].x == cell)
                snprintf(lines[n++], 80, "%s", item_name(&items[i]));
    }
    if ((i = note_at(L->key, cell)) >= 0 && n < 8)
        snprintf(lines[n++], 80, "%s", notes[i].text);
    if (!n)
        return;
    for (i = 0; i < n; i++)
        if (DR_TEXT_W(lines[i], 1) > w)
            w = DR_TEXT_W(lines[i], 1);
    x = mouse_x + 12;
    y = mouse_y + 12;
    if (x + w + 8 > f->w)
        x = f->w - w - 8;
    if (y + n * 9 + 6 > f->h)
        y = f->h - n * 9 - 6;
    dr_blend(f, x, y, w + 8, n * 9 + 6, 0xFF000000u, 200);
    dr_frame(f, x, y, w + 8, n * 9 + 6, 1, C_DIM);
    for (i = 0; i < n; i++)
        dr_text(f, x + 4, y + 4 + i * 9, 1, C_TEXT, lines[i]);
}

static void projected_line(AmFrame *f, const Layout *L, double x0, double y0, double z0,
                           double x1, double y1, double z1, uint32_t color)
{
    int ax, ay, bx, by;
    map_point(L, x0, y0, z0, &ax, &ay);
    map_point(L, x1, y1, z1, &bx, &by);
    dr_line(f, ax, ay, bx, by, color);
}

static int navigation_face_open(const Layout *L, int cell, int direction)
{
    const AmCell *c = &L->lv->c[cell];
    int sb = L->visibility[cell];
    if (!(sb & SEEN) || !(sb & (FACE_N << direction))) return 0;
    switch (c->face[direction]) {
    case AM_F_OPEN: return 1;
    case AM_F_DOOR: return c->open;
    case AM_F_ILLUSION: return L->floors[cell] && (sb & VISITED);
    default: return 0;
    }
}

/* This cue locates one known open step, not a route or a promise that a tile has no hidden trigger. */
static int projected_ahead_cell(const Layout *L)
{
    int d = now.dir & 3, x = now.x + DX[d], y = now.y + DY[d], from, to;
    const AmCell *c;
    if (!L->projected || !now.valid || L->key != now_key ||
        now.x < 0 || now.y < 0 || now.x >= AM_W || now.y >= AM_H ||
        x < 0 || y < 0 || x >= AM_W || y >= AM_H) return -1;
    from = now.y * AM_W + now.x; to = y * AM_W + x;
    c = &L->lv->c[to];
    if (!L->floors[from] || !L->floors[to] || !passable(c) ||
        (c->feat & AM_PIT) || ((c->feat & AM_DAMAGE) && (L->visibility[to] & VISITED)) ||
        !navigation_face_open(L, from, d) || !navigation_face_open(L, to, (d + 2) & 3)) return -1;
    return to;
}

static uint32_t navigation_color(int ahead)
{
    return colors == contrast_colors ? (ahead ? C_EDGE : C_PARTY) :
           ahead ? 0xFFB5A374u : 0xFFD6BC68u;
}

static void navigation_outline(AmFrame *f, const Layout *L, int cell, double inset, uint32_t color)
{
    double x0 = cell % AM_W + inset, y0 = cell / AM_W + inset;
    double x1 = cell % AM_W + 1 - inset, y1 = cell / AM_W + 1 - inset;
    projected_line(f, L, x0, y0, 0, x1, y0, 0, color);
    projected_line(f, L, x1, y0, 0, x1, y1, 0, color);
    projected_line(f, L, x1, y1, 0, x0, y1, 0, color);
    projected_line(f, L, x0, y1, 0, x0, y0, 0, color);
}

static void draw_navigation_cues(AmFrame *f, const Layout *L)
{
    int cell, ahead, d = now.dir & 3;
    if (!L->projected || L->s < 12 || !now.valid || L->key != now_key ||
        now.x < 0 || now.y < 0 || now.x >= AM_W || now.y >= AM_H) return;
    cell = now.y * AM_W + now.x;
    if (!(L->visibility[cell] & SEEN) || !L->floors[cell]) return;
    navigation_outline(f, L, cell, .10, navigation_color(0));
    ahead = projected_ahead_cell(L);
    if (ahead < 0) return;
    navigation_outline(f, L, ahead, .22, navigation_color(1));
    if (L->s >= 24) {
        double x = ahead % AM_W + .5, y = ahead / AM_W + .5;
        int fx = DX[d], fy = DY[d], rx = DX[(d + 1) & 3], ry = DY[(d + 1) & 3];
        projected_line(f, L, x - fx * .06 + rx * .10, y - fy * .06 + ry * .10, 0,
                       x + fx * .10, y + fy * .10, 0, navigation_color(1));
        projected_line(f, L, x - fx * .06 - rx * .10, y - fy * .06 - ry * .10, 0,
                       x + fx * .10, y + fy * .10, 0, navigation_color(1));
    }
}

static void draw_projected_marks(AmFrame *f, const Layout *L)
{
    int i, size = L->s, radius = size / 6 > 2 ? size / 6 : 2;
    for (i = 0; i < AM_W * AM_H; i++) {
        const AmCell *c = &L->lv->c[i];
        int sb = L->visibility[i], x = i % AM_W, y = i / AM_W, px, py, d;
        if (!(sb & SEEN)) continue;
        map_point(L, x + .5, y + .5, .03, &px, &py);
        if (layers & L_BUTTONS)
            for (d = 0; d < 4; d++) {
                uint32_t col = projected_face_mark_color(L, x, y, d);
                int ax, ay;
                if (!col) continue;
                map_point(L, x + .5 + DX[d] * .48, y + .5 + DY[d] * .48, .1, &ax, &ay);
                dr_fill(f, ax - radius / 2, ay - radius / 2, radius + 1, radius + 1, col);
            }
        if (L->floors[i]) {
            if (c->kind == AM_ILLUSION) {
                projected_line(f, L, x + .05, y + .05, .02, x + .95, y + .05, .02, C_ILL);
                projected_line(f, L, x + .95, y + .05, .02, x + .95, y + .95, .02, C_ILL);
                projected_line(f, L, x + .95, y + .95, .02, x + .05, y + .95, .02, C_ILL);
                projected_line(f, L, x + .05, y + .95, .02, x + .05, y + .05, .02, C_ILL);
            }
            if (c->kind == AM_DOOR) {
                int p[8];
                uint32_t col = c->open ? C_DOOR_OP : C_DOOR;
                projected_door_shape(L, x, y, c, p);
                dr_triangle(f, p[0], p[1], p[2], p[3], p[4], p[5], col);
                dr_triangle(f, p[0], p[1], p[4], p[5], p[6], p[7], col);
                dr_line(f, p[6], p[7], p[4], p[5], col);
            }
            if (c->feat & AM_PIT)
                dr_disc(f, px, py, radius + 1, C_PIT);
            else if (c->feat & AM_STAIRS) {
                int j, up = c->to_level >= 0 && c->to_level < L->lv->level;
                for (j = 0; j < 3; j++) {
                    int w = (j + 1) * radius / 2 + 1, yy = py + (up ? j - 1 : 1 - j) * 2;
                    dr_line(f, px - w, yy, px + w, yy, C_STAIRS);
                }
            } else if ((c->feat & AM_TELEPORT) && ((sb & VISITED) || reveal))
                dr_frame(f, px - radius, py - radius, radius * 2 + 1, radius * 2 + 1, 1, C_TELE);
            else if ((c->feat & AM_PLATE) && ((sb & VISITED) || reveal))
                dr_fill(f, px - radius / 2, py - radius / 2, radius + 1, radius + 1, C_PLATE);
        }
        if ((layers & L_NOTES) && note_at(L->key, i) >= 0)
            dr_fill(f, px + radius, py - radius * 2, radius + 1, radius + 1, C_NOTE);
    }
}

static void draw_level(AmFrame *f, const Layout *L)
{
    int x, y;
    if (L->projected) {
        am_oblique_draw_ground(f, &L->projection, L->lv, L->visibility, L->floors, L->materials,
                               colors == contrast_colors);
        draw_navigation_cues(f, L);
        am_oblique_draw_walls(f, &L->projection, L->lv, L->visibility, L->floors, L->materials,
                              colors == contrast_colors);
        draw_projected_marks(f, L);
    } else
        for (y = 0; y < AM_H; y++)
            for (x = 0; x < AM_W; x++)
                draw_cell(f, L, x, y);
    draw_things(f, L);
    if (L->key == now_key && now.valid)
        draw_party(f, L);
}

static void draw_help(AmFrame *f)
{
    static const char *const lines[] = {
        "Automap controls", "T: plain / oblique", "Q / E: rotate oblique left / right",
        "PgUp / PgDn / wheel: zoom", "Arrows: pan    Home: party",
        "[ / ]: browse visited levels", "M / I / N: monsters / items / notes",
        "W / B: illusion walls / buttons", "A: add or edit note under mouse",
        "Z: peek    Ctrl+M: export PNG", "Tab / Esc: close map", "F1 / Esc: close help"
    };
    int i, w = f->w < 350 ? f->w - 16 : 334, h = 156, x = (f->w - w) / 2, y = (f->h - h) / 2;
    dr_blend(f, x, y, w, h, 0xFF000000u, 240);
    dr_frame(f, x, y, w, h, 1, C_DIM);
    for (i = 0; i < (int)(sizeof lines / sizeof lines[0]); i++)
        dr_text(f, x + 8, y + 8 + i * 12, 1, i ? C_TEXT : C_NOTE, lines[i]);
}

/* ---- the debug tools (A7, section 4.6): the inspector's writes, by the game's rules -------------------------- */
static const char *const field_names[INSP_M_N] = { "Hit points", "Maximum hit points", "Food", "Strength",
                                                   "Intelligence", "Wisdom", "Dexterity", "Constitution", "Charisma" };

static void draw_debug(AmFrame *f)
{
    InspMember m[6];
    int n = insp_party(m, 6), w = 300, h = 14 * 11 + 70, x = f->w - w - 8, y = 22, r;
    char line[120];
    dr_blend(f, x, y, w, h, 0xFF000000u, 220);
    dr_frame(f, x, y, w, h, 1, C_NOTE);
    dr_text(f, x + 6, y + 6, 1, C_NOTE, "Debug tools (F2 closes)");
    snprintf(line, sizeof line, "Character %d of 1-6: %s", dbg_slot + 1,
             dbg_slot < n && (m[dbg_slot].flags & 1) ? m[dbg_slot].name : "(none)");
    dr_text(f, x + 6, y + 22, 1, C_TEXT, line);
    for (r = 0; r < INSP_M_N; r++) {
        int lo, hi, v = insp_member_get(dbg_slot, r, &lo, &hi);
        if (v == -1000)
            snprintf(line, sizeof line, "%c %-20s -", r == dbg_row ? '>' : ' ', field_names[r]);
        else
            snprintf(line, sizeof line, "%c %-20s %4d  (%d-%d)", r == dbg_row ? '>' : ' ', field_names[r], v, lo, hi);
        dr_text(f, x + 6, y + 38 + 11 * r, 1, r == dbg_row ? C_NOTE : C_TEXT, line);
    }
    dr_text(f, x + 6, y + h - 37, 1, C_DIM, "Up/Down field  Left/Right -/+ (Shift 10)");
    dr_text(f, x + 6, y + h - 25, 1, C_DIM, "H heal  S spells  I identify  R reveal");
    dr_text(f, x + 6, y + h - 13, 1, C_DIM, "G go to the square under the mouse");
}

static void debug_done(int rc, const char *ok, const char *no)
{
    if (!rc)
        debug_used = 1;
    say(rc ? no : ok);
}

static int debug_key(int key, int mods)
{
    int lo, hi, v;
    switch (key) {
    case AMK_F2: case AMK_ESC:
        debug_open = 0;
        return 1;
    case AMK_UP: dbg_row = (dbg_row + INSP_M_N - 1) % INSP_M_N; return 1;
    case AMK_DOWN: dbg_row = (dbg_row + 1) % INSP_M_N; return 1;
    case AMK_LEFT: case AMK_RIGHT:
        if ((v = insp_member_get(dbg_slot, dbg_row, &lo, &hi)) == -1000)
            return 1;
        v += (key == AMK_LEFT ? -1 : 1) * (mods & AMM_SHIFT ? 10 : 1);
        v = v < lo ? lo : v > hi ? hi : v;
        if (dbg_row == INSP_M_HP) {
            int mx = insp_member_get(dbg_slot, INSP_M_HPMAX, &lo, &hi);
            v = v > mx ? mx : v;
        }
        debug_done(insp_member_set(dbg_slot, dbg_row, v), "Changed.", "Not changed (the game's rules).");
        return 1;
    case 'h': {
        int mx = insp_member_get(dbg_slot, INSP_M_HPMAX, &lo, &hi);
        debug_done(mx == -1000 ? -1 : insp_member_set(dbg_slot, INSP_M_HP, mx), "Healed.", "No one to heal.");
        return 1;
    }
    case 's':
        debug_done(insp_spells_restore(dbg_slot), "Spells memorised again.", "No spells to restore.");
        return 1;
    case 'i':
        debug_done(insp_identify(), "The party's items identified.",
                   game == 3 ? "Identify is not available in EOB3." : "Nothing to identify.");
        return 1;
    case 'r': {
        Layout L;
        int i;
        if (!(L.lv = level_shown(&L.key)))
            return 1;
        for (i = 0; i < AM_W * AM_H; i++)
            seen[L.key][i] |= SEEN | 0x1E;
        debug_done(0, "The level revealed.", "");
        return 1;
    }
    case 'g': {
        Layout L;
        AmFrame g;
        int cell;
        g.w = last_w;
        g.h = last_h;
        L.lv = level_shown(&L.key);
        if (!L.lv || L.key != now_key) {
            say("Teleport works on the party's level.");
            return 1;
        }
        layout_full(&g, &L);
        if ((cell = hovered(&L)) < 0 || !passable(&L.lv->c[cell])) {
            say("Point at an open square.");
            return 1;
        }
        debug_done(insp_teleport(cell % AM_W, cell / AM_W), "Teleported.", "Teleport refused.");
        am_update();                    /* the party's new square now, not at the next frame */
        return 1;
    }
    }
    if (key >= '1' && key <= '6') {
        dbg_slot = key - '1';
        return 1;
    }
    return 1;                           /* the panel takes every key */
}

void am_draw(AmFrame *f)
{
    Layout L;
    char top[160], name[64], bottom[160];
    int cell;
    dr_fill(f, 0, 0, f->w, f->h, C_BG);
    last_w = f->w;
    last_h = f->h;
    if (!game)
        return;
    read_things();
    L.lv = level_shown(&L.key);
    if (!L.lv) {
        dr_text(f, 8, 8, 1, C_TEXT, now.valid ? "No map for this level." : "No game is running.");
        return;
    }
    layout_full(f, &L);
    draw_level(f, &L);
    cell = hovered(&L);
    level_name(L.key, L.lv, name, sizeof name);
    if (cell >= 0 && L.key == now_key && f->w >= 600)
        snprintf(top, sizeof top, "%s   Party %d,%d   Hover %d,%d%s", name, now.x, now.y,
                 cell % AM_W, cell / AM_W, peek ? "   PEEK" : "");
    else if (L.key == now_key)
        snprintf(top, sizeof top, "%s   Party %d,%d%s", name, now.x, now.y, peek ? "   PEEK" : "");
    else if (cell >= 0)
        snprintf(top, sizeof top, "%s   Hover %d,%d%s", name, cell % AM_W, cell / AM_W, peek ? "   PEEK" : "");
    else
        snprintf(top, sizeof top, "%s%s", name, peek ? "   PEEK" : "");
    dr_fill(f, 0, 0, f->w, 14, 0xFF000000u);
    dr_text(f, 4, 3, 1, C_TEXT, top);
    {
        char controls[48];
        int w, right = debug_used ? DR_TEXT_W("[debug]", 1) + 8 : 0;
        if (oblique)
            snprintf(controls, sizeof controls, "Q< %3d E>  T Plain  F1", rotation * 90);
        else
            snprintf(controls, sizeof controls, "T Oblique  F1");
        w = DR_TEXT_W(controls, 1) + 8;
        dr_fill(f, f->w - w - right, 0, w, 14, 0xFF000000u);
        dr_text(f, f->w - w - right + 4, 3, 1, C_NOTE, controls);
    }
    if (debug_used)
        dr_text(f, f->w - 4 - DR_TEXT_W("[debug]", 1), 3, 1, C_NOTE, "[debug]");
    snprintf(bottom, sizeof bottom, "Tab close  M monsters%s  I items%s  W walls%s  B buttons%s  N notes%s  A note  "
             "PgUp/PgDn zoom  [ ] levels  Z peek  Ctrl+M PNG",
             layers & L_MONSTERS ? "*" : "", layers & L_ITEMS ? "*" : "", layers & L_ILLUSION ? "*" : "",
             layers & L_BUTTONS ? "*" : "", layers & L_NOTES ? "*" : "");
    if (oblique)
        snprintf(bottom, sizeof bottom, "Tab close  T plain  Q/E rotate  PgUp/PgDn zoom  Arrows pan  A note  [ ] levels  F1 help");
    dr_fill(f, 0, f->h - 14, f->w, 14, 0xFF000000u);
    if (editing) {
        char e[120];
        snprintf(e, sizeof e, "Note at %d,%d: %s_", edit_cell % AM_W, edit_cell / AM_W, edit_buf);
        dr_text(f, 4, f->h - 11, 1, C_NOTE, e);
    } else if (message_frames > 0)
        dr_text(f, 4, f->h - 11, 1, C_NOTE, message);
    else
        dr_text(f, 4, f->h - 11, 1, C_DIM, bottom);
    if (cell >= 0 && !editing && !debug_open && !help_open)
        tooltip(f, &L, cell);
    if (debug_open)
        draw_debug(f);
    if (help_open)
        draw_help(f);
}

void am_draw_panel(AmFrame *f)
{
    Layout L;
    int span = 11, s;
    dr_fill(f, 0, 0, f->w, f->h, C_BG);
    if (!game || !now.valid)
        return;
    read_things();
    L.key = now_key;
    L.lv = live_ok ? &live : NULL;
    if (!L.lv)
        return;
    s = f->w < f->h ? f->w / span : f->h / span;
    if (s < 3)
        s = 3;
    L.s = s;
    L.ox = f->w / 2 - now.x * s - s / 2;
    L.oy = f->h / 2 - now.y * s - s / 2;
    L.projected = 0;
    if (oblique) {
        double x, y;
        prepare_projection(&L);
        L.projection.s = L.s;
        L.projection.ox = L.projection.oy = 0;
        am_oblique_project(&L.projection, now.x + .5, now.y + .5, 0, &x, &y);
        L.projection.ox = f->w / 2.0 - x;
        L.projection.oy = f->h / 2.0 - y;
    }
    draw_level(f, &L);
}

int am_export_png(const char *path)
{
    static uint32_t px[(AM_W * 8 + 16) * (AM_H * 8 + 30)];
    AmFrame f;
    Layout L;
    char name[64];
    if (oblique) {
        /* Textures need more resolution than the legacy eight-pixel plain-map export. */
        uint32_t *picture = (uint32_t *)malloc(1024u * 768u * sizeof *picture);
        int old_zoom = zoom, rc;
        if (!picture) return -1;
        f.px = picture; f.w = f.pitch = 1024; f.h = 768;
        L.lv = level_shown(&L.key);
        if (!L.lv) { free(picture); return -1; }
        dr_fill(&f, 0, 0, f.w, f.h, C_BG);
        read_things();
        zoom = 0;
        layout_full(&f, &L);
        zoom = old_zoom;
        draw_level(&f, &L);
        level_name(L.key, L.lv, name, sizeof name);
        dr_fill(&f, 0, 0, f.w, 14, 0xFF000000u);
        dr_text(&f, 8, 3, 1, C_TEXT, name);
        rc = dr_write_png(path, f.px, f.w, f.h, f.pitch);
        free(picture);
        return rc;
    }
    f.px = px;
    f.w = AM_W * 8 + 16;
    f.h = AM_H * 8 + 30;
    f.pitch = f.w;
    dr_fill(&f, 0, 0, f.w, f.h, C_BG);
    L.lv = level_shown(&L.key);
    if (!L.lv)
        return -1;
    read_things();
    L.s = 8;
    L.ox = 8;
    L.oy = 22;
    L.projected = 0;
    draw_level(&f, &L);
    level_name(L.key, L.lv, name, sizeof name);
    dr_text(&f, 8, 6, 1, C_TEXT, name);
    return dr_write_png(path, f.px, f.w, f.h, f.pitch);
}

int am_shot_png(const char *path, int w, int h, int panel)
{
    AmFrame f;
    int rc;
    f.px = (uint32_t *)malloc((size_t)w * h * sizeof *f.px);
    if (!f.px)
        return -1;
    f.w = w;
    f.h = h;
    f.pitch = w;
    if (panel)
        am_draw_panel(&f);
    else
        am_draw(&f);
    rc = dr_write_png(path, f.px, w, h, w);
    free(f.px);
    return rc;
}

/* am_script: the UI driven by a script (tests: tools/inspect/automap_ui.py) */
static int script_key(const char *w)
{
    static const struct { const char *name; int key; } names[] = {
        { "tab", AMK_TAB }, { "esc", AMK_ESC }, { "enter", AMK_ENTER }, { "backspace", AMK_BACKSPACE },
        { "left", AMK_LEFT }, { "right", AMK_RIGHT }, { "up", AMK_UP }, { "down", AMK_DOWN }, { "pgup", AMK_PGUP },
        { "pgdn", AMK_PGDN }, { "home", AMK_HOME }, { "f1", AMK_F1 }, { "f2", AMK_F2 }, { "space", ' ' } };
    size_t i;
    for (i = 0; i < sizeof names / sizeof names[0]; i++)
        if (!strcmp(w, names[i].name))
            return names[i].key;
    return strlen(w) == 1 ? (unsigned char)w[0] : 0;
}

int am_script(const char *path, const char *outdir)
{
    FILE *f = fopen(path, "r");
    char line[256];
    int rc = 0, w = 640, h = 400;
    if (!f)
        return -1;
    while (fgets(line, sizeof line, f)) {
        char a[64] = "", b[64] = "", c[64] = "";
        int n = sscanf(line, "%63s %63s %63s", a, b, c);
        if (n < 1 || a[0] == '#')
            continue;
        if (!strcmp(a, "size") && n == 3) {
            w = atoi(b);
            h = atoi(c);
            last_w = w;
            last_h = h;
        } else if (!strcmp(a, "key") && n >= 2) {
            int mods = strstr(line, " ctrl") ? AMM_CTRL : 0, k;
            mods |= strstr(line, " shift") ? AMM_SHIFT : 0;
            if ((k = script_key(b)) != 0)
                am_key(k, mods);
        } else if (!strcmp(a, "type") && n >= 2) {   /* the rest of the line, as keys */
            const char *t = strstr(line, "type") + 5;
            for (; *t && *t != '\n' && *t != '\r'; t++)
                am_key(isupper((unsigned char)*t) ? tolower((unsigned char)*t) : (unsigned char)*t,
                       isupper((unsigned char)*t) ? AMM_SHIFT : 0);
        } else if (!strcmp(a, "mouse") && n == 2 && !strcmp(b, "party")) {   /* over the party's square */
            Layout L;
            AmFrame g;
            g.w = last_w ? last_w : w;
            g.h = last_h ? last_h : h;
            L.lv = level_shown(&L.key);
            if (L.lv && now.valid) {
                layout_full(&g, &L);
                if (L.projected) {
                    int px, py;
                    map_point(&L, now.x + .5, now.y + .5, 0, &px, &py);
                    am_mouse(px, py, 0, 0);
                } else
                    am_mouse(L.ox + now.x * L.s + L.s / 2, L.oy + now.y * L.s + L.s / 2, 0, 0);
            }
        } else if (!strcmp(a, "mouse") && (!strcmp(b, "cell") || !strcmp(b, "ahead"))) {
            Layout L;                   /* over square X Y of the level shown, or the one before the party */
            AmFrame g;
            int cx = -1, cy = -1;
            if (!strcmp(b, "ahead")) {
                cx = now.valid ? now.x + DX[now.dir & 3] : -1;
                cy = now.valid ? now.y + DY[now.dir & 3] : -1;
            } else
                sscanf(line, "%*s %*s %d %d", &cx, &cy);
            g.w = last_w ? last_w : w;
            g.h = last_h ? last_h : h;
            L.lv = level_shown(&L.key);
            if (L.lv && cx >= 0 && cy >= 0) {
                layout_full(&g, &L);
                if (L.projected) {
                    int px, py;
                    map_point(&L, cx + .5, cy + .5, 0, &px, &py);
                    am_mouse(px, py, 0, 0);
                } else
                    am_mouse(L.ox + cx * L.s + L.s / 2, L.oy + cy * L.s + L.s / 2, 0, 0);
            }
        } else if (!strcmp(a, "mapstate") && n >= 2) {
            char out[700];
            FILE *o;
            Layout L;
            AmFrame g;
            int cell = -1, level, sub, i;
            snprintf(out, sizeof out, "%s/%s.txt", outdir, b);
            if (!(o = fopen(out, "wb"))) { rc = -1; continue; }
            g.w = w; g.h = h;
            L.lv = level_shown(&L.key);
            if (L.lv) { layout_full(&g, &L); cell = hovered(&L); }
            level_of(L.key, &level, &sub);
            fprintf(o, "style %s\nrotation %d\nlevel %d %d\nparty %d %d %d\nhover %d %d\n",
                    oblique ? "oblique" : "plain", rotation, level, sub, now.x, now.y, now.dir,
                    cell < 0 ? -1 : cell % AM_W, cell < 0 ? -1 : cell / AM_W);
            for (i = 0; i < nnotes; i++)
                if (notes[i].key == L.key)
                    fprintf(o, "note %d %d %s\n", notes[i].cell % AM_W, notes[i].cell / AM_W, notes[i].text);
            fclose(o);
        } else if (!strcmp(a, "contrast") && n == 2)
            am_set_contrast(atoi(b));
        else if (!strcmp(a, "mouse") && n == 3)
            am_mouse(atoi(b), atoi(c), 0, 0);
        else if (!strcmp(a, "debug") && n == 2)
            am_set_debug(atoi(b));
        else if (!strcmp(a, "file") && n == 3)       /* a file event as the hosts report it (a save: 1) */
            am_file_event(b, atoi(c));
        else if (!strcmp(a, "state") && n >= 2) {   /* the debug tools' fields and the party's square, read back */
            char out[700];
            FILE *o;
            int slot, fld, lo, hi;
            snprintf(out, sizeof out, "%s/%s.txt", outdir, b);
            if (!(o = fopen(out, "wb"))) {
                rc = -1;
                continue;
            }
            insp_refresh();
            fprintf(o, "pos %d %d %d %d %d debug %d\n", insp_pos()->valid, insp_pos()->level, insp_pos()->x,
                    insp_pos()->y, insp_pos()->dir, debug_used);
            for (slot = 0; slot < 6; slot++) {
                fprintf(o, "slot %d", slot);
                for (fld = 0; fld < INSP_M_N; fld++)
                    fprintf(o, " %d", insp_member_get(slot, fld, &lo, &hi));
                fputc('\n', o);
            }
            fclose(o);
        }
        else if (!strcmp(a, "reveal") && n == 2)
            am_reveal_all(atoi(b));
        else if (!strcmp(a, "level") && n >= 2)       /* any level, visited or not (the golden renders) */
            browse = key_of(atoi(b), n == 3 ? atoi(c) : 0);
        else if ((!strcmp(a, "shot") || !strcmp(a, "panel")) && n >= 2) {
            char out[700];
            snprintf(out, sizeof out, "%s/%s.png", outdir, b);
            if (am_shot_png(out, w, h, !strcmp(a, "panel")))
                rc = -1;
        } else if (!strcmp(a, "export") && n >= 2) {
            char out[700];
            snprintf(out, sizeof out, "%s/%s.png", outdir, b);
            if (am_export_png(out))
                rc = -1;
        }
    }
    fclose(f);
    return rc;
}

int am_has_map(void)
{
    return game && now.valid && live_ok;
}

/* ---- input -------------------------------------------------------------------------------------------------- */
static void next_level(int step)
{
    int k, cur = browse >= 0 ? browse : now_key, i;
    for (i = 1; i <= NKEY; i++) {
        int j, any = 0;
        k = ((cur + step * i) % NKEY + NKEY) % NKEY;
        for (j = 0; j < AM_W * AM_H && !any; j++)
            any = seen[k][j] != 0;
        if (any || k == now_key) {
            browse = k == now_key ? -1 : k;
            return;
        }
    }
}

static void set_note(int key, int cell, const char *text)
{
    int i = note_at(key, cell);
    if (!text[0]) {
        if (i >= 0)
            notes[i] = notes[--nnotes];
        return;
    }
    if (i < 0) {
        if (nnotes >= MAXNOTES)
            return;
        i = nnotes++;
        notes[i].key = key;
        notes[i].cell = cell;
    }
    snprintf(notes[i].text, sizeof notes[i].text, "%s", text);
}

static int layout_current(Layout *L)
{
    AmFrame f;
    L->lv = level_shown(&L->key);
    if (!L->lv) return 0;
    f.w = last_w; f.h = last_h;
    layout_full(&f, L);
    return 1;
}

/* Inverse of the continuous floor transform, before the plain renderer rounds its origin. */
static void layout_world(const Layout *L, double sx, double sy, double *x, double *y)
{
    if (L->projected)
        am_oblique_unproject(&L->projection, sx, sy, x, y);
    else {
        *x = (sx - L->fx) / L->s;
        *y = (sy - L->fy) / L->s;
    }
}

static void begin_pan(void)
{
    Layout L;
    if (!zoom && layout_current(&L)) {
        layout_world(&L, last_w / 2.0, last_h / 2.0, &pan_x, &pan_y);
        pan_x -= .5; pan_y -= .5;
        zoom = L.s;
    }
}

static void pan_step(int dx, int dy)
{
    int x = dx, y = dy;
    begin_pan();
    if (oblique)
        switch (rotation & 3) {
        case 1: x = dy; y = -dx; break;
        case 2: x = -dx; y = -dy; break;
        case 3: x = -dy; y = dx; break;
        }
    pan_x += x; pan_y += y;
}

static int fit_size(void)
{
    Layout L;
    AmFrame f;
    int old = zoom, size = 12;
    L.lv = level_shown(&L.key);
    if (L.lv) {
        f.w = last_w; f.h = last_h; zoom = 0;
        layout_full(&f, &L);
        size = L.s;
        zoom = old;
    }
    return size;
}

static void change_zoom(int direction, double anchor_x, double anchor_y)
{
    Layout L;
    double world_x, world_y, after_x, after_y;
    int size, minimum, maximum, fit;
    if (!layout_current(&L)) return;
    fit = fit_size();
    minimum = fit < L.s ? fit : L.s;
    maximum = fit * 4 > 64 ? fit * 4 : 64;
    if (maximum < L.s) maximum = L.s;
    size = L.s + (direction > 0 ? 4 : -4);
    if (size < minimum) size = minimum;
    if (size > maximum) size = maximum;
    if (size == L.s) return;            /* Limits must not change the centre or exit automatic fit. */
    layout_world(&L, anchor_x, anchor_y, &world_x, &world_y);
    zoom = size;
    pan_x = world_x - .5; pan_y = world_y - .5;
    layout_current(&L);
    layout_world(&L, anchor_x, anchor_y, &after_x, &after_y);
    pan_x += world_x - after_x; pan_y += world_y - after_y;
    /* Reaching the fitted scale preserves the anchor too; only Home deliberately centres on the party. */
}

int am_key(int key, int mods)
{
    if (!game)
        return 0;
    if (!open_) {
        if (key == AMK_TAB && now.valid) {
            am_set_open(1);
            return 1;
        }
        return 0;
    }
    if (debug_open)
        return debug_key(key, mods);
    if (help_open) {
        if (key == AMK_F1 || key == AMK_ESC) help_open = 0;
        else if (key == AMK_TAB) am_set_open(0);
        return 1;
    }
    if (key == AMK_F2 && debug_on && !editing) {
        debug_open = 1;
        return 1;
    }
    if (editing) {
        size_t n = strlen(edit_buf);
        if (key == AMK_ENTER) {
            set_note(edit_key, edit_cell, edit_buf);
            editing = 0;
        } else if (key == AMK_ESC)
            editing = 0;
        else if (key == AMK_BACKSPACE && n)
            edit_buf[n - 1] = 0;
        else if (key >= 32 && key < 127 && n < NOTE_LEN) {
            edit_buf[n] = (char)((mods & AMM_SHIFT) ? toupper(key) : key);
            edit_buf[n + 1] = 0;
        }
        return 1;
    }
    switch (key) {
    case AMK_F1:
        help_open = 1;
        break;
    case 't':
        oblique = !oblique;
        save_view();
        break;
    case 'q': case 'e':
        if (oblique) {
            rotation = (rotation + (key == 'e' ? 1 : 3)) & 3;
            save_view();
        }
        break;
    case AMK_TAB: case AMK_ESC:
        am_set_open(0);
        break;
    case 'm':
        if (mods & AMM_CTRL) {
            char path[700], dir[700];
            int k = browse >= 0 ? browse : now_key;
            snprintf(dir, sizeof dir, "%s/automap", savedir[0] ? savedir : ".");
            make_dir(dir);
            snprintf(path, sizeof path, "%s/%s_level%02d.png", dir, game == 1 ? "eob1" : game == 2 ? "eob2" : "eob3",
                     k);
            say(am_export_png(path) ? "The PNG could not be written." : path);
        } else
            layers ^= L_MONSTERS;
        break;
    case 'i': layers ^= L_ITEMS; break;
    case 'w': layers ^= L_ILLUSION; break;
    case 'b': layers ^= L_BUTTONS; break;
    case 'n': layers ^= L_NOTES; break;
    case 'z': peek = !peek; break;
    case 'a': {
        Layout L;
        int cell = -1;
        L.lv = level_shown(&L.key);
        if (!L.lv)
            break;
        if (mouse_x >= 0) {
            AmFrame g;
            g.w = last_w;
            g.h = last_h;
            layout_full(&g, &L);
            cell = hovered(&L);
        }
        if (cell < 0 && L.key == now_key)
            cell = now.y * AM_W + now.x;
        if (cell < 0)
            break;
        editing = 1;
        edit_key = L.key;
        edit_cell = cell;
        snprintf(edit_buf, sizeof edit_buf, "%s", note_at(L.key, cell) >= 0 ? notes[note_at(L.key, cell)].text : "");
        break;
    }
    case AMK_PGUP:
        change_zoom(1, last_w / 2.0, last_h / 2.0);
        break;
    case AMK_PGDN:
        change_zoom(-1, last_w / 2.0, last_h / 2.0);
        break;
    case AMK_LEFT: pan_step(-1, 0); break;
    case AMK_RIGHT: pan_step(1, 0); break;
    case AMK_UP: pan_step(0, -1); break;
    case AMK_DOWN: pan_step(0, 1); break;
    case '[': next_level(-1); break;
    case ']': next_level(1); break;
    case AMK_HOME:
        browse = -1;
        if (now.valid) {
            begin_pan();
            pan_x = now.x;
            pan_y = now.y;
        }
        break;
    default:
        break;
    }
    return 1;
}

void am_mouse(int x, int y, int buttons, int wheel)
{
    (void)buttons;
    mouse_x = x;
    mouse_y = y;
    if (open_ && wheel && !editing && !debug_open && !help_open) {
        int inside = x >= 0 && x < last_w && y >= 14 && y < last_h - 14;
        change_zoom(wheel > 0 ? 1 : -1, inside ? x : last_w / 2.0, inside ? y : last_h / 2.0);
    }
}
