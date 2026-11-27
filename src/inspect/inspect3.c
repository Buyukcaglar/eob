/* SPDX-License-Identifier: GPL-3.0-or-later */
/* inspect3.c: the inspector of EOB3 (inspect.h) over the AESOP VM (src/aesop/). Nothing is at a fixed offset: an
   object's variables are found by the names its class and their ancestors export (EYE.RES's EXPT dictionaries,
   docs/10-aesop.md), at their offsets in the instance's statics, the root class's first (docs/9a-phase6.md section
   4.1). The party is kernel's party_x, party_y, party_fdir, party_lvl and player[6]; the map dungeon's lvlmap[1024]
   and lvlobj[3072]; the things of the level every object whose class has entities' x, y, lvl. The dictionaries are
   read from the file's bytes (res_data), not loaded into the VM's arena, so that the inspector never changes the
   game (exit criterion A6). tools/inspect/views.py (views3) reads the oracle's objects the same way. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "inspect.h"
#include "../aesop/aesop.h"

/* ---- EYE.RES's dictionaries, from the file's bytes ------------------------------------------------------- */
static const char *dict_find(uint32_t num, const char *key)
{
    uint32_t size, i, n;
    const uint8_t *b = res_data(num, &size);
    if (!b || size < 2)
        return NULL;
    n = b[0] | b[1] << 8;
    for (i = 0; i < n && 2 + 4 * i + 4 <= size; i++) {
        uint32_t p = b[2 + 4 * i] | b[3 + 4 * i] << 8 | (uint32_t)b[4 + 4 * i] << 16 | (uint32_t)b[5 + 4 * i] << 24;
        while (p && p + 2 <= size) {
            uint32_t ln = b[p] | b[p + 1] << 8, ln2;
            const char *tag;
            if (!ln)
                break;
            tag = (const char *)b + p + 2;
            p += 2 + ln;
            if (p + 2 > size)
                break;
            ln2 = b[p] | b[p + 1] << 8;
            if (!strncmp(tag, key, ln) && strlen(key) < ln && tag[strlen(key)] == 0)
                return (const char *)b + p + 2;
            p += 2 + ln2;
        }
    }
    return NULL;
}

static const char **cls_name;           /* ordinal -> name (ROED's first name for it) */
static uint32_t n_ord;

static void names_init(void)
{
    uint32_t size, i, n;
    const uint8_t *b;
    if (cls_name)
        return;
    n_ord = res_count();
    cls_name = (const char **)calloc(n_ord ? n_ord : 1, sizeof *cls_name);
    b = res_data(RES_ROED, &size);
    if (!b || !cls_name)
        return;
    n = b[0] | b[1] << 8;
    for (i = 0; i < n; i++) {
        uint32_t p = b[2 + 4 * i] | b[3 + 4 * i] << 8 | (uint32_t)b[4 + 4 * i] << 16 | (uint32_t)b[5 + 4 * i] << 24;
        while (p && p + 2 <= size) {
            uint32_t ln = b[p] | b[p + 1] << 8, ln2;
            const char *tag;
            long v;
            if (!ln)
                break;
            tag = (const char *)b + p + 2;
            p += 2 + ln;
            ln2 = b[p] | b[p + 1] << 8;
            v = strtol((const char *)b + p + 2, NULL, 10);
            /* the first name listed (the chains in hash order), as views.py's dict keeps it */
            if (v >= 0 && (uint32_t)v < n_ord && !cls_name[v])
                cls_name[v] = tag;
            p += 2 + ln2;
        }
    }
}

static long ordinal_of(const char *name)
{
    const char *d = dict_find(RES_ROED, name);
    return d ? strtol(d, NULL, 10) : -1;
}

/* the variables the inspector reads */
enum { V_PARTY_X, V_PARTY_Y, V_PARTY_FDIR, V_PARTY_LVL, V_PLAYER, V_LVLMAP, V_LVLOBJ, V_X, V_Y, V_LVL, V_PLACE,
       V_REGION, V_HITPTS, V_NAME, V_HPTS, V_HMAX, V_RACE, V_CLASSES, V_LEVELS, V_FOOD, V_DECFLAGS, V_VIEW_X,
       V_VIEW_Y, V_VISIBLE, V_WALLSET, V_STR, V_INT, V_WIS, V_DEX, V_CON, V_CHA, V_SPELL_CNT, V_SPELL_STAT,
       V_UPDATE, V_PLR_UPDATE, NV };
static const char *const var_names[NV] = {
    "party_x", "party_y", "party_fdir", "party_lvl", "player", "lvlmap", "lvlobj", "x", "y", "lvl", "place",
    "region", "hitpts", "name", "hpts", "hmax", "race", "classes", "levels", "food", "decflags", "view_X", "view_Y", "visible",
    "wallset", "str", "int", "wis", "dex", "con", "cha", "spell_cnt", "spell_stat", "update", "plr_update" };

typedef struct { int8_t done, type; int32_t off, count; } VarAt;   /* type 0: none, 1 B, 2 W, 4 L */
static VarAt *var_at;                  /* [ordinal * NV + var] */

static const VarAt *lookup(uint32_t cls, int var)
{
    VarAt *v;
    const char *chain[64];
    int n = 0, k;
    int32_t base = 0;
    if (cls >= n_ord)
        return NULL;
    if (!var_at && !(var_at = (VarAt *)calloc((size_t)n_ord * NV, sizeof *var_at)))
        return NULL;
    v = &var_at[(size_t)cls * NV + var];
    if (v->done)
        return v->type ? v : NULL;
    v->done = 1;
    {
        const char *name = cls_name[cls];
        while (name && n < 64) {
            char key[300];
            long ex;
            const char *parent;
            for (k = 0; k < n; k++)
                if (chain[k] == name)
                    break;
            if (k < n)
                break;
            snprintf(key, sizeof key, "%s.EXPT", name);
            if ((ex = ordinal_of(key)) < 0)
                break;
            chain[n++] = name;
            parent = dict_find((uint32_t)ex, "N:PARENT");
            if (!parent || !*parent)
                break;
            if ((*parent >= '0' && *parent <= '9') || *parent == '-') {
                long o = strtol(parent, NULL, 10);
                name = o >= 0 && (uint32_t)o < n_ord ? cls_name[o] : NULL;
            } else
                name = parent;
        }
    }
    for (k = n - 1; k >= 0; k--) {               /* the root class first */
        char key[300];
        long ex, cl;
        uint32_t size;
        const uint8_t *cb;
        snprintf(key, sizeof key, "%s.EXPT", chain[k]);
        ex = ordinal_of(key);
        if (!v->type) {
            static const char tc[3] = { 'B', 'W', 'L' };
            int t;
            for (t = 0; t < 3 && !v->type; t++) {
                const char *d;
                snprintf(key, sizeof key, "%c:%s", tc[t], var_names[var]);
                if ((d = dict_find((uint32_t)ex, key)) != NULL) {
                    const char *c = strchr(d, ',');
                    v->type = (int8_t)(t == 0 ? 1 : t == 1 ? 2 : 4);
                    v->off = base + (int32_t)strtol(d, NULL, 10);
                    v->count = c ? (int32_t)strtol(c + 1, NULL, 10) : 1;
                }
            }
        }
        cl = ordinal_of(chain[k]);
        cb = cl >= 0 ? res_data((uint32_t)cl, &size) : NULL;
        if (cb && size >= 2)
            base += cb[0] | cb[1] << 8;
    }
    return v->type ? v : NULL;
}

/* ---- objects ---------------------------------------------------------------------------------------------- */
static int obj_statics(int i, uint32_t *cls, const uint8_t **st, uint32_t *len)
{
    HRES h;
    uint32_t size;
    if (i < 0 || i >= NUM_OBJECTS || (h = objlist[i]) == HNONE || h == 0)
        return 0;
    size = h_size(h);
    *cls = rd32(h + 8);
    *len = size > 4 ? size - 4 : 0;
    *st = *len ? (const uint8_t *)vm_ptr(h_addr(h) + 4, *len) : NULL;
    return 1;
}

static int has(int i, int var)
{
    uint32_t cls, len;
    const uint8_t *st;
    return obj_statics(i, &cls, &st, &len) && lookup(cls, var) != NULL;
}

/* the k-th element of an object's variable, signed; *ok 0 when it has none */
static int32_t get(int i, int var, int k, int *ok)
{
    uint32_t cls, len;
    const uint8_t *st, *p;
    const VarAt *v;
    *ok = 0;
    if (!obj_statics(i, &cls, &st, &len) || !(v = lookup(cls, var)) || k >= v->count)
        return 0;
    if ((uint32_t)(v->off + (k + 1) * v->type) > len)
        return 0;
    p = st + v->off + k * v->type;
    *ok = 1;
    if (v->type == 1)
        return (int8_t)p[0];
    if (v->type == 2)
        return (int16_t)(p[0] | p[1] << 8);
    return (int32_t)(p[0] | p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24);
}

/* the debug tools' write (A7): the k-th element of an object's variable; 0 on success */
static int set(int i, int var, int k, int32_t value)
{
    uint32_t cls, len;
    const uint8_t *st;
    uint8_t *p;
    const VarAt *v;
    int b;
    if (!obj_statics(i, &cls, &st, &len) || !(v = lookup(cls, var)) || k < 0 || k >= v->count ||
        (uint32_t)(v->off + (k + 1) * v->type) > len)
        return -1;
    p = (uint8_t *)st + v->off + k * v->type;
    for (b = 0; b < v->type; b++)
        p[b] = (uint8_t)((uint32_t)value >> (8 * b));
    return 0;
}

static int32_t g0(int i, int var)
{
    int ok;
    return get(i, var, 0, &ok);
}

static int find(int var)
{
    int i;
    for (i = 0; i < NUM_OBJECTS; i++)
        if (has(i, var))
            return i;
    return -1;
}

/* ---- the views -------------------------------------------------------------------------------------------- */
static InspPos pos, last;
static int kern = -1, dung = -1, polled;
static unsigned pending;

void insp_init(const char *game_id) { (void)game_id; }

void insp_program(const char *dos_path)
{
    (void)dos_path;
    pending |= INSP_EV_PROGRAM;
}

int insp_refresh(void)
{
    memset(&pos, 0, sizeof pos);
    strcpy(pos.program, "eob3");
    if (!res_count())
        return 0;
    names_init();
    kern = find(V_PARTY_LVL);
    dung = find(V_LVLMAP);
    if (kern < 0 || dung < 0)
        return 0;
    pos.valid = 1;
    pos.level = g0(kern, V_PARTY_LVL) & 255;
    pos.x = g0(kern, V_PARTY_X) & 255;
    pos.y = g0(kern, V_PARTY_Y) & 255;
    pos.dir = g0(kern, V_PARTY_FDIR) & 255;
    pos.wallset = (int)g0(dung, V_WALLSET);
    return 1;
}

const InspPos *insp_pos(void) { return &pos; }

int insp_cell(int x, int y, InspCell *c)
{
    int ok, c0 = y * INSP_MAP_W + x;
    uint8_t m;
    if (!pos.valid || x < 0 || y < 0 || x >= INSP_MAP_W || y >= INSP_MAP_H)
        return 0;
    m = (uint8_t)get(dung, V_LVLMAP, c0, &ok);
    memset(c->wall, m, 4);              /* EOB3's map has one byte per square (0xFF: open) */
    c->flags = (uint16_t)get(dung, V_LVLOBJ, 3 * c0, &ok);
    c->items = (uint16_t)get(dung, V_LVLOBJ, 3 * c0 + 1, &ok);
    c->extra = (uint16_t)get(dung, V_LVLOBJ, 3 * c0 + 2, &ok);
    return 1;
}

/* the objects of the level with hit points (NPCs) */
int insp_monsters(InspMonster *out, int max)
{
    int i, n = 0, ok;
    if (!pos.valid)
        return 0;
    for (i = 0; i < NUM_OBJECTS && n < max; i++) {
        int32_t hp;
        if (i == kern || i == dung || !has(i, V_LVL) || (g0(i, V_LVL) & 255) != pos.level)
            continue;
        hp = get(i, V_HITPTS, 0, &ok);
        if (!ok)
            continue;
        memset(&out[n], 0, sizeof out[n]);
        out[n].index = i;
        out[n].type = (int)obj_class(i);
        if (obj_class(i) < n_ord && cls_name[obj_class(i)])
            snprintf(out[n].name, sizeof out[n].name, "%s", cls_name[obj_class(i)]);
        out[n].x = g0(i, V_X) & 255;
        out[n].y = g0(i, V_Y) & 255;
        out[n].pos = g0(i, V_REGION) & 255;
        out[n].hp = hp;
        n++;
    }
    return n;
}

/* the other objects of the level (items, doors, levers ...: whatever has a square) */
int insp_items(InspItem *out, int max)
{
    int i, n = 0, ok;
    if (!pos.valid)
        return 0;
    for (i = 0; i < NUM_OBJECTS && n < max; i++) {
        if (i == kern || i == dung || !has(i, V_LVL) || (g0(i, V_LVL) & 255) != pos.level)
            continue;
        get(i, V_HITPTS, 0, &ok);
        if (ok)
            continue;
        memset(&out[n], 0, sizeof out[n]);
        out[n].index = i;
        out[n].type = (int)obj_class(i);
        if (obj_class(i) < n_ord && cls_name[obj_class(i)])
            snprintf(out[n].name, sizeof out[n].name, "%s", cls_name[obj_class(i)]);
        out[n].x = g0(i, V_X) & 255;
        out[n].y = g0(i, V_Y) & 255;
        out[n].pos = g0(i, V_REGION) & 255;
        n++;
    }
    return n;
}

int insp_features(InspFeature *out, int max)
{
    int i, n = 0, ok;
    if (!pos.valid)
        return 0;
    for (i = 1000; i < 2000 && i < NUM_OBJECTS && n < max; i++) {
        int32_t df;
        if (!has(i, V_LVL) || (g0(i, V_LVL) & 255) != pos.level)
            continue;
        df = get(i, V_DECFLAGS, 0, &ok);
        if (!ok)
            continue;
        out[n].index = i;
        out[n].x = g0(i, V_X) & 255;
        out[n].y = g0(i, V_Y) & 255;
        out[n].region = g0(i, V_REGION) & 255;
        out[n].decflags = (int)(df & 0xFFFF);
        n++;
    }
    return n;
}

int insp_visible(int *xs, int *ys, int max)
{
    int k, n = 0, ok;
    if (!pos.valid || dung < 0)
        return 0;
    for (k = 0; k < 18 && n < max; k++) {
        int vx = get(dung, V_VIEW_X, k, &ok) & 255, vy;
        if (!ok)
            return n;
        vy = get(dung, V_VIEW_Y, k, &ok) & 255;
        if (!get(dung, V_VISIBLE, k, &ok) || vx >= INSP_MAP_W || vy >= INSP_MAP_H)
            continue;
        xs[n] = vx;
        ys[n] = vy;
        n++;
    }
    return n;
}

int insp_party(InspMember *out, int max)
{
    int s, n = 0, ok;
    if (!pos.valid)
        return 0;
    for (s = 0; s < 6 && n < max; s++) {
        int32_t p = get(kern, V_PLAYER, s, &ok);
        InspMember *m = &out[n++];
        int k;
        memset(m, 0, sizeof *m);
        m->slot = s;
        if (!ok || p <= 0 || !has(p, V_HPTS))
            continue;
        m->flags = 1;
        for (k = 0; k < 11; k++)
            m->name[k] = (char)get(p, V_NAME, k, &ok);
        m->name[11] = 0;
        m->hp = g0(p, V_HPTS);
        m->hpmax = g0(p, V_HMAX);
        m->race_sex = g0(p, V_RACE) & 255;
        m->cls = g0(p, V_CLASSES) & 255;
        for (k = 0; k < 3; k++)
            m->level[k] = get(p, V_LEVELS, k, &ok) & 255;
        m->food = g0(p, V_FOOD);
    }
    return n;
}

/* ---- the debug tools (A7): the VM's statics, by the variables' export names ------------------------------------ */
static int pc_object(int slot)
{
    int ok;
    int32_t p;
    if (!pos.valid || slot < 0 || slot >= 6)
        return -1;
    p = get(kern, V_PLAYER, slot, &ok);
    return ok && p > 0 && has(p, V_HPTS) ? p : -1;
}

static int var_of(int field, int *lo, int *hi)
{
    static const int stat[6] = { V_STR, V_INT, V_WIS, V_DEX, V_CON, V_CHA };
    switch (field) {
    case INSP_M_HP: *lo = -10; *hi = 999; return V_HPTS;
    case INSP_M_HPMAX: *lo = 1; *hi = 999; return V_HMAX;
    case INSP_M_FOOD: *lo = 0; *hi = 100; return V_FOOD;
    }
    if (field < INSP_M_STR || field >= INSP_M_N)
        return -1;
    *lo = 3;
    *hi = 25;
    return stat[field - INSP_M_STR];
}

int insp_member_get(int slot, int field, int *lo, int *hi)
{
    int p = pc_object(slot), v = var_of(field, lo, hi), ok;
    int32_t x;
    if (p < 0 || v < 0)
        return -1000;
    x = get(p, v, 0, &ok);
    return ok ? (int)(v == V_FOOD || v == V_HPTS || v == V_HMAX ? x : x & 255) : -1000;
}

int insp_member_set(int slot, int field, int value)
{
    int p = pc_object(slot), lo, hi, v = var_of(field, &lo, &hi);
    if (p < 0 || v < 0 || value < lo || value > hi)
        return -1;
    if (field == INSP_M_HP && value > g0(p, V_HMAX))
        return -1;
    if (set(p, v, 0, value))
        return -1;
    if (field == INSP_M_HPMAX && g0(p, V_HPTS) > value)
        set(p, V_HPTS, 0, value);
    return 0;
}

int insp_identify(void)
{
    return -1;                          /* the identified bit of items.itmflags is not known (docs/9a-phase6.md A7) */
}

int insp_spells_restore(int slot)
{
    int p = pc_object(slot), k, ok, done = 0;
    if (p < 0)
        return -1;
    for (k = 0; k < 200; k++) {         /* spell_cnt[2][10][10] memorised, spell_stat the copies asked for (0xFF none) */
        int32_t want = get(p, V_SPELL_STAT, k, &ok) & 255, have;
        if (!ok)
            break;
        have = get(p, V_SPELL_CNT, k, &ok) & 255;
        if (want != 0xFF && have != want && !set(p, V_SPELL_CNT, k, want))
            done++;
    }
    return done ? 0 : -1;
}

int insp_teleport(int x, int y)
{
    if (!pos.valid || x < 0 || y < 0 || x >= INSP_MAP_W || y >= INSP_MAP_H || set(kern, V_PARTY_X, 0, x) ||
        set(kern, V_PARTY_Y, 0, y))
        return -1;
    {
        int k, o;
        for (k = 0; k < 6; k++)         /* the characters, where they are entities, stand on the party's square */
            if ((o = pc_object(k)) >= 0 && has(o, V_X) && has(o, V_Y)) {
                set(o, V_X, 0, x);
                set(o, V_Y, 0, y);
            }
    }
    set(kern, V_UPDATE, 0, 1);          /* the view and the party's panel refresh (60-ase3.md section 10) */
    set(kern, V_PLR_UPDATE, 0, 1);
    insp_refresh();
    return 0;
}

unsigned insp_poll(void)
{
    unsigned ev;
    insp_refresh();
    ev = pending;
    if (polled && pos.valid) {
        if (!last.valid || pos.level != last.level)
            ev |= INSP_EV_LEVEL;
        else if (pos.x != last.x || pos.y != last.y)
            ev |= INSP_EV_MOVED;
        if (pos.dir != last.dir)
            ev |= INSP_EV_TURNED;
    }
    polled = 1;
    last = pos;
    pending = 0;
    return ev;
}

void insp_write(FILE *f, const char *mark)
{
    int i, x, y, ok;
    insp_refresh();
    fprintf(f, "mark %s program eob3\n", mark);
    if (!pos.valid) {
        fprintf(f, "nogame\n");
        return;
    }
    fprintf(f, "pos level %d sub 0 x %d y %d dir %d\n", pos.level, pos.x, pos.y, pos.dir);
    for (y = 0; y < INSP_MAP_H; y++) {
        fprintf(f, "row %02d", y);
        for (x = 0; x < INSP_MAP_W; x++) {
            InspCell c;
            insp_cell(x, y, &c);
            fprintf(f, " %02x.%x.%x.%x", c.wall[0], c.flags, c.items, c.extra);
        }
        fputc('\n', f);
    }
    for (i = 0; i < NUM_OBJECTS; i++) {
        int32_t hp;
        if (i == kern || i == dung || !has(i, V_LVL) || (g0(i, V_LVL) & 255) != pos.level)
            continue;
        hp = get(i, V_HITPTS, 0, &ok);
        fprintf(f, "object %d at %d,%d place %d region %d hp ", i, g0(i, V_X) & 255, g0(i, V_Y) & 255,
                (int)g0(i, V_PLACE), (int)(g0(i, V_REGION) & 255));
        if (ok)
            fprintf(f, "%d", (int)hp);
        else
            fputc('-', f);
        hp = get(i, V_DECFLAGS, 0, &ok);                    /* features: disabled (0x8000), a door's state */
        if (ok)
            fprintf(f, " flags %x", (unsigned)(hp & 0xFFFF));
        fprintf(f, " class %s\n", obj_class(i) < n_ord && cls_name[obj_class(i)] ? cls_name[obj_class(i)] : "?");
    }
    for (i = 0; i < 6; i++) {
        int32_t p = get(kern, V_PLAYER, i, &ok);
        char name[21];
        int k, nk = 0;
        if (!ok || p <= 0 || !has(p, V_HPTS))
            continue;
        for (k = 0; k < 20; k++) {
            int c = get(p, V_NAME, k, &ok) & 255;
            if (!c)
                break;
            name[nk++] = (char)(c > 32 && c < 127 ? c : '_');
        }
        name[nk] = 0;
        fprintf(f, "member %d object %d name %s hp %d/%d race %d class %d level %d/%d/%d food %d\n", i, (int)p,
                nk ? name : "-", (int)g0(p, V_HPTS), (int)g0(p, V_HMAX), (int)(g0(p, V_RACE) & 255),
                (int)(g0(p, V_CLASSES) & 255), (int)(get(p, V_LEVELS, 0, &ok) & 255),
                (int)(get(p, V_LEVELS, 1, &ok) & 255), (int)(get(p, V_LEVELS, 2, &ok) & 255), (int)g0(p, V_FOOD));
    }
}
