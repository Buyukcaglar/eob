/* SPDX-License-Identifier: GPL-3.0-or-later */
/* eob3.c: the automap's model of an EOB3 level (model.h, docs/9a-phase6.md section 4.2). The map is the level's
   32x32 resource in EYE.RES (resources 5-18, the same bytes the game copies into dungeon.lvlmap: 0xFF open, else a
   wall); the things on it are the level's objects (1000-1999), each of a class whose ancestors say what it is
   (doors, teleporters, levers, ...; one table below for the classes that derive from features directly). An object
   stands on a square (region 15) or on sides of it (region bits 1 north, 2 east, 4 south, 8 west); decflags 0x8000
   marks it disabled (a wall that has opened, a teleporter not working yet). Statically (am_load_eob3) the objects
   come from the game's starting files, SAVEGAME\LVLnn_00.BIN (save_range: byte 0x1A, then per object u16 index,
   u32 class ordinal, u16 size and its statics, src/aesop/persist.c); in the game from the VM's objects
   (am3_begin, am3_object). Variables are found by the names the classes export, as src/inspect/inspect3.c does. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "model.h"

/* ---- the classification, shared by the static model and the game's --------------------------------------- */
enum { C_NONE, C_DOOR, C_TELEPORTER, C_LEVER, C_BUTTON, C_LOCK, C_NICHE, C_PLATE, C_WALL, C_FORCE, C_DECOR,
       C_ILLUSION, C_PASSAGE, C_OBSTACLE, C_DAMAGE };

/* by the class's ancestor below features, else by its own name */
static const struct { const char *name; int what; } classes[] = {
    { "doors", C_DOOR },
    { "teleporters", C_TELEPORTER },
    { "levers", C_LEVER },
    { "buttons", C_BUTTON },
    { "locks", C_LOCK },
    { "niches", C_NICHE },
    { "pressure plates", C_PLATE },
    { "solid wall", C_WALL },
    { "wall of force", C_FORCE },
    { "spell projectors", C_DECOR },
    { "grates", C_NONE },
    { "illusionary wall", C_ILLUSION },
    { "maze passage", C_PASSAGE },                  /* a wall square the party can walk through */
    { "tree", C_OBSTACLE },
    { "movable trees", C_OBSTACLE },
    { "ruins rubble", C_OBSTACLE },
    { "mausoleum secret button", C_BUTTON },
    { "marble secret button", C_BUTTON },
    { "mausoleum wall spikes", C_DAMAGE },
};

static int what_of(const char *base, const char *name)
{
    size_t i;
    for (i = 0; i < sizeof classes / sizeof classes[0]; i++)
        if (!strcmp(classes[i].name, base))
            return classes[i].what;
    for (i = 0; i < sizeof classes / sizeof classes[0]; i++)
        if (!strcmp(classes[i].name, name))
            return classes[i].what;
    return C_DECOR;
}

void am3_begin(AmLevel *lv, int level, const uint8_t lvlmap[AM_W * AM_H])
{
    int i, d;
    memset(lv, 0, sizeof *lv);
    lv->game = 3;
    lv->level = level;
    for (i = 0; i < AM_W * AM_H; i++) {
        AmCell *c = &lv->c[i];
        int open = lvlmap[i] == 0xFF;
        c->kind = open ? AM_FLOOR : AM_SOLID;
        c->to_level = -1;
        c->to_block = -1;
        for (d = 0; d < 4; d++) {
            c->face[d] = open ? AM_F_OPEN : AM_F_WALL;
            c->wall[d] = lvlmap[i];
        }
    }
}

static int contains(const char *s, const char *w)
{
    return strstr(s, w) != NULL;
}

void am3_object(AmLevel *lv, const Am3Object *o)
{
    AmCell *c;
    int what, d, sides, off;
    if (o->x < 0 || o->x >= AM_W || o->y < 0 || o->y >= AM_H || o->lvl != lv->level)
        return;
    c = &lv->c[o->y * AM_W + o->x];
    what = what_of(o->base ? o->base : "", o->name ? o->name : "");
    sides = o->region == 15 ? 0 : o->region & 15;
    off = (o->decflags & 0x8000) != 0;
    switch (what) {
    case C_DOOR:
        c->kind = AM_DOOR;
        for (d = 0; d < 4; d++)
            if (sides >> d & 1)
                c->face[d] = AM_F_DOOR;
        break;
    case C_TELEPORTER:
        if (off)
            break;
        if (o->dest_lvl != o->lvl && o->dest_lvl > 0) {
            c->feat |= AM_STAIRS;
            c->to_level = (int8_t)o->dest_lvl;
        } else if (contains(o->name, "stairs"))
            c->feat |= AM_STAIRS;
        else
            c->feat |= AM_TELEPORT;
        if (contains(o->name, "pit"))
            c->feat |= AM_PIT;
        if (o->dest_x >= 0 && o->dest_y >= 0)
            c->to_block = (int16_t)(o->dest_y * AM_W + o->dest_x);
        if (c->feat & AM_STAIRS && c->to_level < 0)
            c->to_level = (int8_t)o->lvl;
        break;
    case C_PLATE:
        c->feat |= AM_PLATE;
        break;
    case C_DAMAGE:
        c->feat |= AM_DAMAGE;
        break;
    case C_WALL:
    case C_FORCE:
        if (off)
            break;
        if (!sides) {
            c->kind = AM_SOLID;
            for (d = 0; d < 4; d++)
                c->face[d] = AM_F_WALL;
        } else
            for (d = 0; d < 4; d++)
                if (sides >> d & 1)
                    c->face[d] = AM_F_WALL;
        break;
    case C_OBSTACLE:
        if (!off && c->kind == AM_FLOOR) {
            c->kind = AM_SOLID;
            for (d = 0; d < 4; d++)
                c->face[d] = AM_F_DECOR;
        }
        break;
    case C_ILLUSION:
    case C_PASSAGE:
        if (off)
            break;
        c->kind = AM_ILLUSION;
        for (d = 0; d < 4; d++)
            c->face[d] = AM_F_ILLUSION;
        break;
    case C_LEVER: case C_BUTTON: case C_LOCK: case C_NICHE: case C_DECOR:
        if (c->kind == AM_DOOR || !sides)                       /* a door's own button, a thing on the floor */
            break;
        for (d = 0; d < 4; d++)
            if (sides >> d & 1)
                c->face[d] = (uint8_t)(what == C_LEVER ? AM_F_LEVER : what == C_NICHE ? AM_F_NICHE :
                                       what == C_DECOR ? AM_F_DECOR : AM_F_BUTTON);
        break;
    default:
        break;
    }
}

/* ---- EYE.RES and the starting objects, from the files ------------------------------------------------------ */
typedef struct {
    uint8_t *d;
    uint32_t n;
    uint32_t *off, *size, count;
} Res;

static uint32_t r32(const uint8_t *p) { return p[0] | p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint32_t r16(const uint8_t *p) { return p[0] | p[1] << 8; }

static uint8_t *read_all(const char *path, uint32_t *n)
{
    FILE *f = fopen(path, "rb");
    uint8_t *b;
    long len;
    if (!f)
        return NULL;
    if (fseek(f, 0, SEEK_END)) {
        fclose(f);
        return NULL;
    }
    len = ftell(f);
    if (len <= 0 || len > 128L * 1024 * 1024) {
        fclose(f);
        return NULL;
    }
    fseek(f, 0, SEEK_SET);
    b = len > 0 ? (uint8_t *)malloc((size_t)len) : NULL;
    if (b && fread(b, 1, (size_t)len, f) != (size_t)len) {
        free(b);
        b = NULL;
    }
    fclose(f);
    *n = b ? (uint32_t)len : 0;
    return b;
}

static int res_open(Res *r, const char *path)
{
    uint32_t blk, k = 0, i;
    memset(r, 0, sizeof *r);
    if (!(r->d = read_all(path, &r->n)) || r->n < 28)
        return -1;
    for (blk = r32(r->d + 24); blk; blk = r32(r->d + blk), k++) {
        if (r->n < 644 || blk > r->n - 644 || k >= 512)
            return -1;                  /* bounded directory traversal, including corrupt cycles */
        uint32_t *o = (uint32_t *)realloc(r->off, (k + 1) * 128 * sizeof *o);
        uint32_t *s = (uint32_t *)realloc(r->size, (k + 1) * 128 * sizeof *s);
        if (!o || !s) {
            free(o ? o : r->off);
            free(s ? s : r->size);
            r->off = r->size = NULL;
            return -1;
        }
        r->off = o;
        r->size = s;
        for (i = 0; i < 128; i++) {
            uint32_t e = r32(r->d + blk + 132 + 4 * i);
            r->off[k * 128 + i] = r->size[k * 128 + i] = 0;
            if (!r->d[blk + 4 + i] && e && e <= r->n - 12) {
                r->off[k * 128 + i] = e + 12;
                r->size[k * 128 + i] = r32(r->d + e + 8);
                if (r->size[k * 128 + i] > r->n - e - 12)
                    r->off[k * 128 + i] = r->size[k * 128 + i] = 0;
            }
        }
    }
    r->count = k * 128;
    return 0;
}

static const uint8_t *res_get(const Res *r, uint32_t o, uint32_t *size)
{
    if (o >= r->count || !r->off[o])
        return NULL;
    *size = r->size[o];
    return r->d + r->off[o];
}

/* a dictionary's value for key (NUL-terminated in the file), NULL if none */
static const char *dict(const Res *r, uint32_t o, const char *key)
{
    uint32_t size, i, n;
    const uint8_t *b = res_get(r, o, &size);
    size_t kl = strlen(key);
    if (!b || size < 2)
        return NULL;
    n = r16(b);
    for (i = 0; i < n && 2 + 4 * i + 4 <= size; i++) {
        uint32_t p = r32(b + 2 + 4 * i);
        while (p && p <= size - 2) {
            uint32_t ln = r16(b + p), ln2;
            const char *tag;
            if (!ln || ln > size - p - 2 || size - p - 2 - ln < 2)
                break;
            tag = (const char *)b + p + 2;
            p += 2 + ln;
            ln2 = r16(b + p);
            if (ln2 > size - p - 2 || !ln2 || !memchr(b + p + 2, 0, ln2))
                break;
            if (kl < ln && !strncmp(tag, key, kl) && tag[kl] == 0)
                return (const char *)b + p + 2;
            p += 2 + ln2;
        }
    }
    return NULL;
}

/* the first name ROED lists for an ordinal (as inspect3.c and tools/inspect/eyeres.py take it) */
static const char *name_of(const Res *r, uint32_t ord)
{
    uint32_t size, i, n;
    const uint8_t *b = res_get(r, 0, &size);
    if (!b || size < 2)
        return NULL;
    n = r16(b);
    for (i = 0; i < n && 2 + 4 * i + 4 <= size; i++) {
        uint32_t p = r32(b + 2 + 4 * i);
        while (p && p <= size - 2) {
            uint32_t ln = r16(b + p), ln2;
            const char *tag;
            if (!ln || ln > size - p - 2 || size - p - 2 - ln < 2)
                break;
            tag = (const char *)b + p + 2;
            p += 2 + ln;
            ln2 = r16(b + p);
            if (ln2 > size - p - 2 || !ln2 || !memchr(tag, 0, ln) ||
                !memchr(b + p + 2, 0, ln2))
                break;
            if (strtoul((const char *)b + p + 2, NULL, 10) == ord && ln2 && ((const char *)b)[p + 2] >= '0' &&
                ((const char *)b)[p + 2] <= '9')
                return tag;
            p += 2 + ln2;
        }
    }
    return NULL;
}

static long ordinal(const Res *r, const char *name)
{
    const char *v = dict(r, 0, name);
    return v ? strtol(v, NULL, 10) : -1;
}

#define MAXCHAIN 16
typedef struct {
    int n;
    const char *name[MAXCHAIN];             /* the class first, its root (entities) last */
    long expt[MAXCHAIN];
} Chain;

static void chain_of(const Res *r, uint32_t cls, Chain *c)
{
    const char *name = name_of(r, cls);
    c->n = 0;
    while (name && c->n < MAXCHAIN) {
        char key[300];
        const char *parent;
        int k;
        for (k = 0; k < c->n; k++)
            if (!strcmp(c->name[k], name))
                return;
        snprintf(key, sizeof key, "%s.EXPT", name);
        if ((c->expt[c->n] = ordinal(r, key)) < 0)
            return;
        c->name[c->n++] = name;
        parent = dict(r, (uint32_t)c->expt[c->n - 1], "N:PARENT");
        if (!parent || !*parent)
            return;
        if ((*parent >= '0' && *parent <= '9') || *parent == '-') {
            long o = strtol(parent, NULL, 10);
            name = o >= 0 ? name_of(r, (uint32_t)o) : NULL;
        } else
            name = parent;
    }
}

/* where an exported variable is in an instance's statics: *w its width (0: none) and *off */
static void var_loc(const Res *r, const Chain *c, const char *v, int *w, uint32_t *off)
{
    int k, t;
    uint32_t base = 0;
    *w = 0;
    for (k = c->n - 1; k >= 0; k--) {           /* the root class's statics first */
        static const char tc[3] = { 'B', 'W', 'L' };
        uint32_t size;
        const uint8_t *cb;
        long cl;
        for (t = 0; t < 3; t++) {
            char key[64];
            const char *d;
            snprintf(key, sizeof key, "%c:%s", tc[t], v);
            if ((d = dict(r, (uint32_t)c->expt[k], key)) != NULL) {
                *off = base + (uint32_t)strtoul(d, NULL, 10);
                *w = t == 0 ? 1 : t == 1 ? 2 : 4;
                return;
            }
        }
        cl = ordinal(r, c->name[k]);
        cb = cl >= 0 ? res_get(r, (uint32_t)cl, &size) : NULL;
        if (cb && size >= 2)
            base += r16(cb);
    }
}

enum { V_X, V_Y, V_LVL, V_REGION, V_DECFLAGS, V_DEST_X, V_DEST_Y, V_DEST_LVL, NV };
static const char *const var_names[NV] = { "x", "y", "lvl", "region", "decflags", "dest_x", "dest_y", "dest_lvl" };

typedef struct {                            /* what a class is, found once */
    uint32_t cls;
    int feature;                            /* derives from features */
    const char *name, *base;
    int w[NV];
    uint32_t off[NV];
} ClassInfo;

static const ClassInfo *class_info(const Res *r, uint32_t cls, ClassInfo **cache, int *n)
{
    ClassInfo *ci, *grown;
    Chain c;
    int k;
    for (k = 0; k < *n; k++)
        if ((*cache)[k].cls == cls)
            return &(*cache)[k];
    if (!(grown = (ClassInfo *)realloc(*cache, (size_t)(*n + 1) * sizeof **cache)))
        return NULL;
    *cache = grown;
    ci = &grown[(*n)++];
    memset(ci, 0, sizeof *ci);
    ci->cls = cls;
    chain_of(r, cls, &c);
    ci->name = ci->base = c.n ? c.name[0] : "";
    for (k = 0; k + 1 < c.n; k++) {
        if (!strcmp(c.name[k + 1], "features"))
            ci->base = c.name[k];
        if (!strcmp(c.name[k + 1], "features") || !strcmp(c.name[k], "features"))
            ci->feature = 1;
    }
    if (ci->feature)
        for (k = 0; k < NV; k++)
            var_loc(r, &c, var_names[k], &ci->w[k], &ci->off[k]);
    return ci;
}

static int32_t get(const ClassInfo *ci, int v, const uint8_t *st, uint32_t len, int32_t def)
{
    uint32_t o = ci->off[v];
    int w = ci->w[v];
    if (!w || o + (uint32_t)w > len)
        return def;
    return w == 1 ? (int8_t)st[o] : w == 2 ? (int16_t)r16(st + o) : (int32_t)r32(st + o);
}

/* the files, read once: EYE.RES of dir, the classes met, per level its map, name and starting feature objects */
static Res res;
static char res_dir[600];
static ClassInfo *classes_met;
static int nclasses_met;
static struct {
    int loaded, n;
    uint8_t map[AM_W * AM_H];
    char name[16];
    Am3Object *o;
    int *index;
} start[15];

void am3_free(void)
{
    int l;
    for (l = 0; l < 15; l++) {
        free(start[l].o);
        free(start[l].index);
    }
    memset(start, 0, sizeof start);
    free(classes_met);
    classes_met = NULL;
    nclasses_met = 0;
    free(res.d);
    free(res.off);
    free(res.size);
    memset(&res, 0, sizeof res);
    res_dir[0] = 0;
}

static int open_res(const char *dir)
{
    char path[700];
    if (strcmp(dir, res_dir)) {
        am3_free();
        snprintf(path, sizeof path, "%s/EYE.RES", dir);
        if (res_open(&res, path)) {
            am3_free();
            return -1;
        }
        snprintf(res_dir, sizeof res_dir, "%s", dir);
    }
    return 0;
}

const uint8_t *am3_resource(const char *dir, int ord, const char *name, uint32_t *size, const char **res_name)
{
    long o = ord;
    if (size)
        *size = 0;
    if (res_name)
        *res_name = NULL;
    if (!dir || !*dir || strlen(dir) >= sizeof res_dir || !size || open_res(dir))
        return NULL;
    if (o < 0)
        o = name ? ordinal(&res, name) : -1;
    if (o < 0 || (unsigned long)o >= res.count)
        return NULL;
    if (res_name)
        *res_name = name_of(&res, (uint32_t)o);
    return res_get(&res, (uint32_t)o, size);
}

static int load_start(const char *dir, int level)
{
    char path[600];
    uint8_t *objs;
    const uint8_t *map;
    uint32_t msize, n, p;
    if (open_res(dir))
        return -1;
    if (start[level].loaded)
        return 0;
    if (!(map = res_get(&res, (uint32_t)(4 + level), &msize)) || msize < AM_W * AM_H)
        return -1;
    memcpy(start[level].map, map, AM_W * AM_H);
    {
        const char *nm = name_of(&res, (uint32_t)(4 + level));
        snprintf(start[level].name, sizeof start[level].name, "%s", nm ? nm : "-");
    }
    snprintf(path, sizeof path, "%s/SAVEGAME/LVL%02d_00.BIN", dir, level);
    if (!(objs = read_all(path, &n)) || n < 1 || objs[0] != 0x1A) {
        free(objs);
        return -1;
    }
    start[level].o = (Am3Object *)calloc(2000, sizeof *start[level].o);
    start[level].index = (int *)calloc(2000, sizeof *start[level].index);
    if (!start[level].o || !start[level].index) {
        free(objs);
        return -1;
    }
    for (p = 1; p + 8 <= n;) {
        uint32_t index = r16(objs + p), cls = r32(objs + p + 2), size = r16(objs + p + 6);
        const uint8_t *st = objs + p + 8;
        p += 8;
        if (p + size > n)
            break;
        p += size;
        if (cls != 0xFFFFFFFFu && start[level].n < 2000) {
            const ClassInfo *ci = class_info(&res, cls, &classes_met, &nclasses_met);
            Am3Object *o = &start[level].o[start[level].n];
            if (!ci || !ci->feature)                    /* monsters, items */
                continue;
            o->name = ci->name;
            o->base = ci->base;
            o->x = get(ci, V_X, st, size, -1);
            o->y = get(ci, V_Y, st, size, -1);
            o->lvl = get(ci, V_LVL, st, size, -1);
            o->region = get(ci, V_REGION, st, size, 15);
            o->decflags = get(ci, V_DECFLAGS, st, size, 0) & 0xFFFF;
            o->dest_x = get(ci, V_DEST_X, st, size, -1);
            o->dest_y = get(ci, V_DEST_Y, st, size, -1);
            o->dest_lvl = get(ci, V_DEST_LVL, st, size, -1);
            start[level].index[start[level].n++] = (int)index;
        }
    }
    free(objs);
    start[level].loaded = 1;
    return 0;
}

int am_load_eob3(AmLevel *lv, const char *dir, int level, const Am3Live *live, int nlive)
{
    static short at[2000];                      /* live's entry + 1 by object index */
    int k;
    memset(lv, 0, sizeof *lv);
    if (level < 1 || level > 14 || load_start(dir, level))
        return -1;
    am3_begin(lv, level, start[level].map);
    snprintf(lv->maze, sizeof lv->maze, "%s", start[level].name);
    snprintf(lv->wallset, sizeof lv->wallset, "-");
    memset(at, 0, sizeof at);
    for (k = 0; live && k < nlive; k++)
        if (live[k].index >= 0 && live[k].index < 2000)
            at[live[k].index] = (short)(k + 1);
    for (k = 0; k < start[level].n; k++) {
        Am3Object o = start[level].o[k];
        int i = start[level].index[k];
        if (live) {
            const Am3Live *now;
            if (i < 0 || i >= 2000 || !at[i])           /* no longer on the level */
                continue;
            now = &live[at[i] - 1];
            o.x = now->x;
            o.y = now->y;
            o.lvl = level;
            o.region = now->region;
            o.decflags = now->decflags;
        }
        am3_object(lv, &o);
    }
    return 0;
}
