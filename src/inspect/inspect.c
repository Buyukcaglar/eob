/* SPDX-License-Identifier: GPL-3.0-or-later */
/* inspect.c: the inspector of EOB1 and EOB2 (inspect.h). The state's bytes come from the running program
   (pc_inspect_read: the digest's variables and the rows of kind inspect, in the original's layout, a far pointer
   as 01 00 00 00 or 0); the offsets
   below are those of derived/dec/<game>/include/types.h and of the variables after currentLevel (its row covers
   currentLevel, [currentSub,] currentBlock, currentDirection ...). tools/inspect/views.py reads the same. */
#include <string.h>
#include "inspect.h"
#include "../platform/pc/pc.h"

typedef struct Layout {
    uint32_t party_size;                /* EoBCharacter */
    int hp16;                           /* hit points are 16 bits (EOB2) */
    int o_hp, o_hpmax, o_ac, o_race, o_class, o_food, o_level;
    int o_sub, o_block, o_dir;          /* in currentLevel's row; o_sub -1: none */
    uint32_t cell_size;                 /* LevelBlockProperty */
    int o_items, o_extra;               /* in the cell; flags is a byte (9-byte cell) or a word */
    uint32_t monster_size;              /* EoBMonsterInPlay */
} Layout;

static const Layout EOB1 = { 0xF3, 0, 0x1B, 0x1C, 0x1D, 0x1F, 0x20, 0x23, 0x24, -1, 2, 4, 9, 5, 7, 0x1C };
static const Layout EOB2 = { 0x159, 1, 0x1B, 0x1D, 0x1F, 0x21, 0x22, 0x25, 0x26, 2, 4, 6, 10, 6, 8, 0x1E };
#define ITEM_SIZE 0x0E

static const Layout *lay;
static char program[16];
static uint8_t buf[0x40000];
static size_t len;
static const uint8_t *v_level, *v_party, *v_items, *v_monsters, *v_map;
static uint32_t n_items, n_monsters, n_party;
static InspPos pos, last;
static int polled;
static unsigned pending;

void insp_init(const char *game_id)
{
    lay = !strcmp(game_id, "eob2") ? &EOB2 : !strcmp(game_id, "eob1") ? &EOB1 : NULL;
}

void insp_program(const char *dos_path)
{
    const char *b = dos_path, *p;
    size_t n = 0;
    program[0] = 0;
    if (dos_path) {
        for (p = dos_path; *p; p++)
            if (*p == '\\' || *p == '/' || *p == ':')
                b = p + 1;
        for (p = b; *p && *p != '.' && n + 1 < sizeof program; p++)
            program[n++] = (char)(*p >= 'A' && *p <= 'Z' ? *p + 32 : *p);
        program[n] = 0;
    }
    pending |= INSP_EV_PROGRAM;
}

static int s8(const uint8_t *p) { return (int8_t)p[0]; }
static int s16(const uint8_t *p) { return (int16_t)(p[0] | p[1] << 8); }
static int u16(const uint8_t *p) { return p[0] | p[1] << 8; }

int insp_refresh(void)
{
    const PcStateVar *v = pc_inspect_vars();
    size_t off = 0;
    memset(&pos, 0, sizeof pos);
    memcpy(pos.program, program, sizeof pos.program);
    v_level = v_party = v_items = v_monsters = v_map = NULL;
    len = 0;
    if (!lay || !v)
        return 0;
    len = pc_inspect_read(buf, sizeof buf);
    for (; v->name; off += v->size, v++) {
        const uint8_t *p = buf + off;
        if (off + v->size > len)
            break;
        if (!strcmp(v->name, "currentLevel"))
            v_level = p;
        else if (!strcmp(v->name, "party"))
            v_party = p, n_party = v->size / lay->party_size;
        else if (!strcmp(v->name, "items"))
            v_items = p, n_items = v->size / ITEM_SIZE;
        else if (!strcmp(v->name, "monsters"))
            v_monsters = p, n_monsters = v->size / lay->monster_size;
        else if (!strcmp(v->name, "levelMap") && v->size >= INSP_MAP_W * INSP_MAP_H * lay->cell_size)
            v_map = p;
    }
    if (!v_level || !v_map)
        return 0;
    pos.valid = 1;
    pos.level = s16(v_level);
    pos.sub = lay->o_sub >= 0 ? s16(v_level + lay->o_sub) : 0;
    pos.x = u16(v_level + lay->o_block) & 31;
    pos.y = (u16(v_level + lay->o_block) >> 5) & 31;
    pos.dir = s16(v_level + lay->o_dir) & 3;
    return 1;
}

const InspPos *insp_pos(void) { return &pos; }

int insp_cell(int x, int y, InspCell *c)
{
    const uint8_t *p;
    if (!pos.valid || x < 0 || y < 0 || x >= INSP_MAP_W || y >= INSP_MAP_H)
        return 0;
    p = v_map + (uint32_t)(y * INSP_MAP_W + x) * lay->cell_size;
    memcpy(c->wall, p, 4);
    c->flags = (uint16_t)(lay->cell_size == 9 ? p[4] : u16(p + 4));
    c->items = (uint16_t)u16(p + lay->o_items);
    c->extra = (uint16_t)u16(p + lay->o_extra);
    return 1;
}

int insp_monsters(InspMonster *out, int max)
{
    uint32_t i;
    int n = 0;
    if (!pos.valid || !v_monsters)
        return 0;
    for (i = 0; i < n_monsters && n < max; i++) {
        const uint8_t *p = v_monsters + i * lay->monster_size;
        InspMonster *m = &out[n];
        int block = u16(p + 2);
        if (!block)
            continue;
        m->index = (int)i;
        m->type = s8(p);
        m->unit = s8(p + 1);
        m->x = block & 31;
        m->y = (block >> 5) & 31;
        m->pos = s8(p + 4);
        m->dir = s8(p + 5);
        m->mode = s8(p + 8);
        m->hpmax = s16(p + 0x0C);
        m->hp = s16(p + 0x0E);
        m->flags = p[0x16];
        m->name[0] = 0;
        n++;
    }
    return n;
}

int insp_items(InspItem *out, int max)
{
    uint32_t i;
    int n = 0;
    if (!pos.valid || !v_items)
        return 0;
    for (i = 1; i < n_items && n < max; i++) {
        const uint8_t *p = v_items + i * ITEM_SIZE;
        int block = s16(p + 6);
        InspItem *it = &out[n];
        if (s8(p + 0x0C) != pos.level || block <= 0)
            continue;
        it->index = (int)i;
        it->type = s8(p + 4);
        it->icon = s8(p + 3);
        it->flags = p[2];
        it->x = block & 31;
        it->y = (block >> 5) & 31;
        it->pos = s8(p + 5);
        it->name_unid = p[0];
        it->name_id = p[1];
        it->name[0] = 0;
        n++;
    }
    return n;
}

int insp_features(InspFeature *out, int max)
{
    (void)out; (void)max;
    return 0;
}

int insp_visible(int *xs, int *ys, int max)
{
    (void)xs; (void)ys; (void)max;
    return 0;
}

int insp_party(InspMember *out, int max)
{
    uint32_t i;
    int n = 0;
    if (!pos.valid || !v_party)
        return 0;
    for (i = 0; i < n_party && n < max; i++, n++) {
        const uint8_t *p = v_party + i * lay->party_size;
        InspMember *m = &out[n];
        int k;
        memset(m, 0, sizeof *m);
        m->slot = (int)i;
        m->flags = p[1];
        memcpy(m->name, p + 2, 11);
        m->name[11] = 0;
        m->hp = lay->hp16 ? s16(p + lay->o_hp) : s8(p + lay->o_hp);
        m->hpmax = lay->hp16 ? s16(p + lay->o_hpmax) : s8(p + lay->o_hpmax);
        m->ac = s8(p + lay->o_ac);
        m->race_sex = s8(p + lay->o_race);
        m->cls = s8(p + lay->o_class);
        m->food = p[lay->o_food];
        for (k = 0; k < 3; k++)
            m->level[k] = s8(p + lay->o_level + k);
    }
    return n;
}

/* ---- the debug tools (A7): through pc_inspect_write, into the variables the views are read from ----------------- */
static int put(const char *name, uint32_t off, const void *src, uint32_t n)
{
    int rc = pc_inspect_write(name, off, (const uint8_t *)src, n);
    insp_refresh();
    return rc;
}

/* the field's offset and size in EoBCharacter, and its range */
static int field_of(int field, int *off, int *size, int *lo, int *hi)
{
    static const int stat[6] = { 0x0D, 0x11, 0x13, 0x15, 0x17, 0x19 };    /* strengthCur ... charismaCur */
    *size = 1;
    switch (field) {
    case INSP_M_HP: case INSP_M_HPMAX:
        *off = field == INSP_M_HP ? lay->o_hp : lay->o_hpmax;
        *size = lay->hp16 ? 2 : 1;
        *lo = field == INSP_M_HP ? -10 : 1;
        *hi = lay->hp16 ? 999 : 127;
        return 0;
    case INSP_M_FOOD:
        *off = lay->o_food;
        *lo = 0;
        *hi = 100;
        return 0;
    default:
        if (field < INSP_M_STR || field >= INSP_M_N)
            return -1;
        *off = stat[field - INSP_M_STR];
        *lo = 3;
        *hi = 25;
        return 0;
    }
}

static const uint8_t *member(int slot)
{
    if (!lay || !pos.valid || !v_party || slot < 0 || (uint32_t)slot >= n_party)
        return NULL;
    return v_party + slot * lay->party_size;
}

int insp_member_get(int slot, int field, int *lo, int *hi)
{
    const uint8_t *p = member(slot);
    int off, size;
    if (!p || !(p[1] & 1) || field_of(field, &off, &size, lo, hi))
        return -1000;
    return size == 2 ? s16(p + off) : field == INSP_M_FOOD ? p[off] : s8(p + off);
}

int insp_member_set(int slot, int field, int value)
{
    const uint8_t *p = member(slot);
    int off, size, lo, hi, rc;
    uint8_t b[2];
    if (!p || !(p[1] & 1) || field_of(field, &off, &size, &lo, &hi) || value < lo || value > hi)
        return -1;
    if (field == INSP_M_HP && value > (lay->hp16 ? s16(p + lay->o_hpmax) : s8(p + lay->o_hpmax)))
        return -1;
    b[0] = (uint8_t)value;
    b[1] = (uint8_t)(value >> 8);
    rc = put("party", (uint32_t)(slot * lay->party_size + off), b, (uint32_t)size);
    if (!rc && field >= INSP_M_STR)                             /* the maximum too */
        rc = put("party", (uint32_t)(slot * lay->party_size + off + 1), b, 1);
    if (!rc && field == INSP_M_HPMAX && insp_member_get(slot, INSP_M_HP, &lo, &hi) > value)
        rc = insp_member_set(slot, INSP_M_HP, value);
    return rc;
}

/* EoBCharacter's inventory (27 item numbers) and spells (mage then cleric) */
static int o_inventory(void) { return lay->hp16 ? 0xDD : 0x77; }
static int o_spells(void) { return lay->hp16 ? 0x39 : 0x37; }
static int n_spells(void) { return lay->hp16 ? 160 : 60; }

int insp_identify(void)
{
    uint32_t s;
    int k, done = 0;
    if (!lay || !pos.valid || !v_party || !v_items)
        return -1;
    for (s = 0; s < n_party; s++) {
        const uint8_t *p = v_party + s * lay->party_size;
        if (!(p[1] & 1))
            continue;
        for (k = 0; k < 27; k++) {
            int it = s16(p + o_inventory() + 2 * k);
            uint8_t f;
            if (it <= 0 || (uint32_t)it >= n_items)
                continue;
            f = v_items[it * ITEM_SIZE + 2];
            if (f & 0x40)
                continue;
            f |= 0x40;
            if (!put("items", (uint32_t)(it * ITEM_SIZE + 2), &f, 1))
                done++;
            p = v_party + s * lay->party_size;          /* refreshed */
        }
    }
    return done ? 0 : -1;
}

int insp_spells_restore(int slot)
{
    const uint8_t *p = member(slot);
    int k, done = 0;
    if (!p || !(p[1] & 1))
        return -1;
    for (k = 0; k < n_spells(); k++) {
        int8_t v;
        p = member(slot);
        v = (int8_t)p[o_spells() + k];
        if (v < 0) {
            v = (int8_t)-v;
            if (!put("party", (uint32_t)(slot * lay->party_size + o_spells() + k), &v, 1))
                done++;
        }
    }
    return done ? 0 : -1;
}

int insp_teleport(int x, int y)
{
    uint8_t b[2], one = 1;
    int block = (y & 31) << 5 | (x & 31);
    if (!lay || !pos.valid || x < 0 || y < 0 || x >= INSP_MAP_W || y >= INSP_MAP_H)
        return -1;
    b[0] = (uint8_t)block;
    b[1] = (uint8_t)(block >> 8);
    if (put("currentLevel", (uint32_t)lay->o_block, b, 2))
        return -1;
    put("sceneUpdateRequired", 0, &one, 1);
    return 0;
}

unsigned insp_poll(void)
{
    unsigned ev;
    insp_refresh();
    ev = pending;
    if (polled && pos.valid) {
        if (!last.valid || pos.level != last.level || pos.sub != last.sub)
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

/* the text both sides write (tools/inspect/views.py): one block per mark */
void insp_write(FILE *f, const char *mark)
{
    static InspMonster mon[64];
    static InspItem it[1024];
    InspMember pm[8];
    int i, n, x, y;
    insp_refresh();
    fprintf(f, "mark %s program %s\n", mark, pos.program[0] ? pos.program : "-");
    if (!pos.valid) {
        fprintf(f, "nogame\n");
        return;
    }
    fprintf(f, "pos level %d sub %d x %d y %d dir %d\n", pos.level, pos.sub, pos.x, pos.y, pos.dir);
    for (y = 0; y < INSP_MAP_H; y++) {
        fprintf(f, "row %02d", y);
        for (x = 0; x < INSP_MAP_W; x++) {
            InspCell c;
            insp_cell(x, y, &c);
            fprintf(f, " %02x%02x%02x%02x.%x.%x.%x", c.wall[0], c.wall[1], c.wall[2], c.wall[3], c.flags, c.items,
                    c.extra);
        }
        fputc('\n', f);
    }
    n = insp_monsters(mon, 64);
    for (i = 0; i < n; i++)
        fprintf(f, "monster %d type %d unit %d at %d,%d pos %d dir %d mode %d flags %x hp %d/%d\n", mon[i].index,
                mon[i].type, mon[i].unit, mon[i].x, mon[i].y, mon[i].pos, mon[i].dir, mon[i].mode, mon[i].flags,
                mon[i].hp, mon[i].hpmax);
    n = insp_items(it, 1024);
    for (i = 0; i < n; i++)
        fprintf(f, "item %d type %d icon %d flags %x at %d,%d pos %d\n", it[i].index, it[i].type, it[i].icon,
                it[i].flags, it[i].x, it[i].y, it[i].pos);
    n = insp_party(pm, 8);
    for (i = 0; i < n; i++) {
        char name[12];
        int k;
        if (!(pm[i].flags & 1))
            continue;
        for (k = 0; pm[i].name[k]; k++)         /* the name as printable ASCII, as views.py writes it */
            name[k] = pm[i].name[k] > 32 && pm[i].name[k] < 127 ? pm[i].name[k] : '_';
        name[k] = 0;
        fprintf(f, "member %d flags %x name %s hp %d/%d ac %d race %d class %d level %d/%d/%d food %d\n", pm[i].slot,
                pm[i].flags, k ? name : "-", pm[i].hp, pm[i].hpmax, pm[i].ac, pm[i].race_sex, pm[i].cls,
                pm[i].level[0], pm[i].level[1], pm[i].level[2], pm[i].food);
    }
}
