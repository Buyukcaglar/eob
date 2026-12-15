/* SPDX-License-Identifier: GPL-3.0-or-later */
/* eob12.c: the automap's model of an EOB1/EOB2 level from the game's own files (model.h).

   * The wall types: the executable's preset tables (wllWallFlags, specialWallTypes, wllVmpMap in DGROUP, read from
     the user's EOB.EXE / START.EXE at the offsets Phase 3 recorded), then the level's INF wall mapping (wall type,
     wall-set block, decoration, special type, flags; the game inverts the flags' bit 2 as it maps them). Flag 1:
     the party can pass; 8: a door. Special types: 1 a door's button, 2 a clickable shape, 3/4 a lever on/off, 5/6 a
     door that can or cannot be pried open, 10 a niche.
   * The squares: the level's MAZ (32 x 32 x 4 wall types).
   * The triggers: the INF's list (square, event flags, script offset); each script is scanned without running it,
     following both ways of every condition, for the commands that tell what the square is: a level change
     (stairs, pits), the party moved (teleporter), walls set or doors worked (pressure plate), a message, a turn,
     damage. The opcodes' operands are those of the game's script interpreter (EOB1 26 opcodes, EOB2 30).
   The script events: 1 the party enters, 2 leaves, 4 an item is put down, 8 taken, 0x10 an object flies in; the
   square's flags (bits 3-7) say which of them run its script. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "model.h"
#include "wwfile.h"

typedef struct ExeTables {
    const char *exe;
    uint16_t dgroup;                    /* paragraphs from the load image's start */
    uint16_t flags, special, vmp;       /* DGROUP offsets */
    uint8_t nflags, nvmp;
} ExeTables;

static const ExeTables TABLES[2] = {
    { "EOB.EXE", 0x212e, 0x194b, 0x1905, 0x1879, 70, 70 },
    { "START.EXE", 0x2b16, 0x2268, 0x2218, 0x2178, 80, 46 },
};

static int rd16(const uint8_t *p) { return (int16_t)(p[0] | p[1] << 8); }
static unsigned u16(const uint8_t *p) { return (unsigned)(p[0] | p[1] << 8); }

static int load_presets(AmLevel *lv, const char *dir, uint8_t *vmp)
{
    const ExeTables *t = &TABLES[lv->game - 1];
    uint32_t size, base;
    uint8_t *b = ww_read(dir, t->exe, &size);
    if (!b || size < 0x20) {
        free(b);
        return -1;
    }
    base = u16(b + 8) * 16u + t->dgroup * 16u;
    if (base + t->flags + t->nflags > size || base + t->special + t->nflags > size || base + t->vmp + t->nvmp > size) {
        free(b);
        return -1;
    }
    memcpy(lv->wflags, b + base + t->flags, t->nflags);
    memcpy(lv->wspecial, b + base + t->special, t->nflags);
    memcpy(vmp, b + base + t->vmp, t->nvmp);
    free(b);
    return 0;
}

/* ---- the script scan ------------------------------------------------------------------------------------- */
typedef struct Scan {
    const uint8_t *s;
    uint32_t n, base;                   /* the script space and the offset its addresses count from */
    uint16_t feat;
    int8_t to_level, to_sub;
    int16_t to_block;
    int self;                           /* the trigger's square */
} Scan;

/* the end of eval's condition (its -18), from q: EOB1's eval_v1 and EOB2's eval_v2 read their operands so */
static uint32_t eval_end(int game, const uint8_t *s, uint32_t q, uint32_t n)
{
    while (q < n && (int8_t)s[q] != -18) {
        int k = (int8_t)s[q++];
        if (q >= n)
            break;
        switch (k) {
        case -9: q += 2; break;
        case -11: q += game == 2 ? 4 : 3; break;
        case -13:
            if (game == 1)
                q += 2;
            else if ((int8_t)s[q++] == -1)
                q += 2;
            else {
                while (q < n && (int8_t)s[q] != -1)
                    q++;
                q++;
            }
            break;
        case -14: q += 4; break;
        case -15:
            if (game == 1)
                q += 2;
            else
                q += (int8_t)s[q] == -11 ? 5 : 3;
            break;
        case -16: case -17: q += 1; break;
        case -25:
            if (game == 2 && ((int8_t)s[q] == -48 || (int8_t)s[q] == -49))
                q += 2 + (q + 1 < n ? s[q + 1] : 0);
            else
                q += 1;
            break;
        case -23: q += 3; break;
        case -35: case -36: q += 1; break;
        case -37: q += 3; break;
        case -41: case -50: q += game == 2 ? 1 : 0; break;
        case -46: q += game == 2 ? 2 : 0; break;
        default: break;                                     /* a literal or an operator */
        }
    }
    return q + 1;
}

/* the operands of EOB2's movePartyOrObject for items (a level or -21, a square, twice) */
static int item_move_len(const uint8_t *d)
{
    int k = ((int8_t)d[0] == -21 ? 1 : 2) + 2;
    return k + ((int8_t)d[k] == -21 ? 1 : 2) + 2;
}

static void scan(Scan *sc, int game, uint32_t start)
{
    uint32_t todo[64], ntodo = 0;
    uint8_t *seen = (uint8_t *)calloc(sc->n ? sc->n : 1, 1);
    if (!seen)
        return;
    todo[ntodo++] = start;
    while (ntodo) {
        uint32_t p = todo[--ntodo];
        while (p < sc->n && !seen[p]) {
            const uint8_t *d;
            int c, op, sub, len = 0;
            seen[p] = 1;
            c = (int8_t)sc->s[p++];
            if (c >= 0 || c <= (game == 2 ? -31 : -27))
                continue;
            op = -(c + 1);
            d = sc->s + p;
            if (p + 24 > sc->n)
                break;
            sub = (int8_t)d[0];
            switch (op) {
            case 0:                                             /* setWallType */
                len = sub == -9 ? 4 : sub == -23 ? 5 : sub == -19 ? 2 : 1;
                if (sub == -9 || sub == -23)
                    sc->feat |= AM_PLATE;
                break;
            case 1:                                             /* toggleWallState */
                len = sub == -9 ? 5 : sub == -23 && game == 2 ? 6 : sub == -22 ? 3 : 1;
                sc->feat |= AM_PLATE;
                break;
            case 2: case 3:                                     /* openDoor, closeDoor */
                len = 2;
                sc->feat |= AM_PLATE;
                break;
            case 4:                                             /* replaceMonster */
                len = 14;
                break;
            case 5:                                             /* movePartyOrObject */
                if (game == 2 && sub == -31)
                    len = 3 + item_move_len(d + 3);
                else if (game == 2 && sub == -11)
                    len = 1 + item_move_len(d + 1);
                else
                    len = sub == -15 ? 3 : 5;
                if (sub == -24) {
                    sc->feat |= AM_TELEPORT;
                    sc->to_block = (int16_t)u16(d + 3);
                }
                break;
            case 6:                                             /* moveInventoryItemToBlock */
                len = 4;
                break;
            case 7:                                             /* printMessage */
                if (game == 2)
                    len = 4;
                else {
                    uint32_t e = p;
                    while (e < sc->n && sc->s[e])
                        e++;
                    len = (int)(e + 1 - p) + 2;
                }
                sc->feat |= AM_MESSAGE;
                break;
            case 8:                                             /* setFlags */
                len = sub == -17 || sub == -16 ? 2 : sub == -13 ? 3 : 1;
                break;
            case 9:                                             /* playSoundEffect */
                len = 3;
                break;
            case 10: case 11:                                   /* removeFlags, modifyCharacterHitPoints */
                len = 2;
                break;
            case 12:                                            /* calcAndInflictCharDamage */
                len = game == 2 ? 7 : 4;
                sc->feat |= AM_DAMAGE;
                break;
            case 13:                                            /* jump */
                p = u16(d);
                continue;
            case 14: case 15:                                   /* end, return */
                p = sc->n;
                continue;
            case 16:                                            /* callSubroutine */
                if (ntodo < 64)
                    todo[ntodo++] = u16(d);
                len = 2;
                break;
            case 17: {                                          /* eval: a condition, then where to go if not */
                uint32_t q = eval_end(game, sc->s, p, sc->n);
                if (q + 2 > sc->n) {
                    p = sc->n;
                    continue;
                }
                if (ntodo < 64)
                    todo[ntodo++] = u16(sc->s + q);
                len = (int)(q + 2 - p);
                break;
            }
            case 18:                                            /* deleteItem */
                len = sub == -1 ? 1 : 3;
                break;
            case 19:                                            /* loadNewLevelOrMonsters */
                if (game == 1 || sub == -27) {
                    sc->feat |= AM_STAIRS;
                    sc->to_level = (int8_t)d[1];
                    sc->to_block = (int16_t)u16(d + (game == 1 ? 2 : 3));
                    if (game == 2)
                        sc->to_sub = (int8_t)d[2];
                    p = sc->n;
                    continue;
                }
                len = 16;                                       /* EOB2: a monster shape set */
                break;
            case 20:                                            /* increasePartyExperience */
                len = sub == -30 ? 3 : 1;
                break;
            case 21:                                            /* createItem */
                if (game == 1)
                    len = 5;
                else
                    len = 6 + (d[5] & 1) + (d[5] >> 1 & 1) + (d[5] >> 2 & 1);
                break;
            case 22:                                            /* launchObject */
                len = 7;
                break;
            case 23:                                            /* changeDirection */
                len = 2;
                if (sub == -15)
                    sc->feat |= AM_SPINNER;
                break;
            case 24:                                            /* identifyItems */
                len = 2;
                break;
            case 25:                                            /* sequence */
                len = 1;
                break;
            case 26:                                            /* EOB2: delay */
                len = 2;
                break;
            case 27:                                            /* drawScene */
                len = 0;
                break;
            case 28:                                            /* dialogue */
                len = sub == -8 || sub == -42 || sub == -43 || sub == -44 ? 5 : sub == -45 ? 21 :
                      sub == -40 ? 9 : 1;
                sc->feat |= AM_MESSAGE;
                break;
            case 29:                                            /* specialEvent */
                len = 2;
                break;
            default:
                p = sc->n;
                continue;
            }
            p += (uint32_t)len;
        }
    }
    free(seen);
}

/* ---- EOB1's INF ------------------------------------------------------------------------------------------- */
static int parse_eob1(AmLevel *lv, const uint8_t *inf, uint32_t n, const uint8_t *vmp_preset, uint8_t *vmp)
{
    uint32_t p = 2, k;
    int i, ndec;
    if (n < 0x40)
        return -1;
    memcpy(lv->maze, inf + p, 12);
    lv->maze[12] = 0;
    p += 12;
    memcpy(lv->wallset, inf + p, 12);
    lv->wallset[12] = 0;
    p += 0x18;                                                  /* the wall set's names */
    p += 4 + 1 + 2 + 2;                                         /* door shapes, script timer */
    for (k = 0; k < 2; k++) {                                   /* two monster shape sets */
        int s = (int8_t)inf[p++];
        (void)s;
        p += 12;
    }
    while (p < n && (int8_t)inf[p++] != -1)                     /* timers */
        p++;
    p += 30 * 14;                                               /* the monsters */
    if (p + 2 > n)
        return -1;
    ndec = rd16(inf + p);
    p += 2;
    memcpy(vmp, vmp_preset, 70);
    for (i = 0; i < ndec && p < n; i++) {
        if (inf[p++] == 0xEC) {                                 /* decoration files */
            p += 24;
            continue;
        }
        if (p + 5 > n)
            return -1;
        lv->wflags[inf[p]] = (uint8_t)(inf[p + 4] ^ 4);
        lv->wspecial[inf[p]] = (int8_t)inf[p + 3];
        lv->wdecor[inf[p]] = (int8_t)inf[p + 2] != -1;
        vmp[inf[p]] = inf[p + 1];
        p += 5;
    }
    return 0;
}

/* ---- EOB2's INF: sub-levels, each with its maze, wall set, doors, monster types and wall mapping ---------- */
static int parse_eob2(AmLevel *lv, const uint8_t *inf, uint32_t n, int sub, const uint8_t *vmp_preset, uint8_t *vmp)
{
    uint32_t data = 2, p = 2;
    int i, k, nmap;
    memcpy(vmp, vmp_preset, 46);
    for (i = 0, p = data; i < sub; i++) {                      /* the sub-levels chain up to the triggers */
        p = data + u16(inf + p);
        if (p + 2 > n || p >= u16(inf))
            return -1;
    }
    for (i = 0; i <= sub; i++) {                                /* the sub-levels before it, then its own */
        p = data;
        for (k = 0; k < i; k++)
            p = data + u16(inf + p);
        if (p + 2 > n)
            return -1;
        p += 2;
        if (p >= n)
            return -1;
        if (inf[p++] == 0xEC) {
            if (n - p < 27)                                      /* two 13-byte names and palette marker */
                return -1;
            lv->palette[0] = 0;                                  /* a new wall set defaults to its own palette */
            memcpy(lv->maze, inf + p, 12);
            lv->maze[12] = 0;
            p += 13;
            memcpy(lv->wallset, inf + p, 12);
            lv->wallset[12] = 0;
            p += 13;
            if (p >= n)
                return -1;
            if ((int8_t)inf[p++] != -1) {
                if (p + 13 > n)
                    return -1;
                memcpy(lv->palette, inf + p, 12);
                lv->palette[12] = 0;
                p += 13;                                        /* an explicit palette, inherited by later sub-levels */
            }
        }
        p += 13;                                                /* the sound file */
        for (k = 0; k < 2; k++) {                               /* the door types */
            if (p + 64 > n)
                return -1;
            if (inf[p] == 0xEC || inf[p] == 0xEA) {
                int w = inf[p + 14], t, on = inf[p] == 0xEA;
                for (t = 0; t < 9; t++)                         /* toggleWallState: flag 2 of the door's sizes */
                    if (t != 4 && w * 10 + 3 + t < 256)
                        lv->wflags[w * 10 + 3 + t] = (uint8_t)(on ? lv->wflags[w * 10 + 3 + t] | 2
                                                                  : lv->wflags[w * 10 + 3 + t] & 0xFD);
                p += 1 + 16 + 48;
            } else
                p++;
        }
        p += 2;                                                 /* levelCounterLimit */
        for (k = 0; k < 2; k++)                                 /* the monster shape sets */
            if (p < n && inf[p++] == 0xEC)
                p += 16;
        while (p < n && (int8_t)inf[p] != -1) {                 /* the monster types */
            p += 1 + 7 + 9 + 8 + 4;
            if (p < n && (int8_t)inf[p++] != -1)
                p += 2 + 2 * (p + 1 < n ? inf[p + 1] : 0);
            p += 2 + 3;
        }
        p++;
        if (p < n && inf[p++] == 0xEC) {                        /* the wall mapping */
            nmap = rd16(inf + p);
            p += 2;
            for (k = 0; k < nmap && p < n; k++) {
                if (inf[p++] == 0xEC) {
                    p += 26;
                    continue;
                }
                if (p + 5 > n)
                    return -1;
                lv->wflags[inf[p]] = (uint8_t)(inf[p + 4] ^ 4);
                lv->wspecial[inf[p]] = (int8_t)inf[p + 3];
                lv->wdecor[inf[p]] = (int8_t)inf[p + 2] != -1;
                vmp[inf[p]] = inf[p + 1];
                p += 5;
            }
        }
    }
    return lv->maze[0] ? 0 : -1;
}

/* the triggers at table (EOB1 u16 square, u8 flags, u16 offset; EOB2 (wide) three words), their scripts' offsets
   counting from base */
static void triggers(AmLevel *lv, const uint8_t *inf, uint32_t n, uint32_t table, uint32_t base, int wide)
{
    uint32_t p = table, k, count;
    Scan sc;
    if (p + 2 > n)
        return;
    count = u16(inf + p);
    p += 2;
    for (k = 0; k < count && p + (wide ? 6u : 5u) <= n; k++) {
        unsigned blk = u16(inf + p) & 1023, fl, off;
        AmCell *c = &lv->c[blk];
        fl = wide ? u16(inf + p + 2) : inf[p + 2];
        off = wide ? u16(inf + p + 4) : u16(inf + p + 3);
        p += wide ? 6 : 5;
        if (!off)
            continue;
        memset(&sc, 0, sizeof sc);
        sc.s = inf + base;
        sc.n = n - base;
        sc.base = 0;
        sc.to_level = -1;
        sc.to_sub = 0;
        sc.to_block = -1;
        sc.self = (int)blk;
        scan(&sc, lv->game, off);
        if (fl & 0x18)                                          /* party enters (bit 3) or leaves (bit 4) */
            c->feat |= sc.feat & (AM_STAIRS | AM_TELEPORT | AM_PLATE | AM_MESSAGE | AM_SPINNER | AM_DAMAGE);
        if (fl & 0x60)                                          /* an item put down or taken */
            c->feat |= AM_ITEM_TRIGGER;
        if ((fl & 0x18) && !(c->feat & (AM_STAIRS | AM_TELEPORT | AM_PLATE)))
            c->feat |= AM_TRIGGER;
        if ((fl & 0x18) && (sc.feat & (AM_STAIRS | AM_TELEPORT))) {
            if (sc.feat & AM_STAIRS) {
                c->to_level = sc.to_level;
                c->to_sub = sc.to_sub;
            }
            c->to_block = sc.to_block;
            /* a pit: down one level onto the same square (stairs land beside them) */
            if ((sc.feat & AM_STAIRS) && sc.to_level == lv->level + 1 && sc.to_block == (int)blk)
                c->feat |= AM_PIT;
        }
    }
}

/* ---- the squares ------------------------------------------------------------------------------------------ */
static int face_of(const AmLevel *lv, int w)
{
    uint8_t f = lv->wflags[w];
    int s = lv->wspecial[w];
    if (f & 8)
        return AM_F_DOOR;
    if (f & 1)
        return w && lv->wvmp[w] ? AM_F_ILLUSION : AM_F_OPEN;
    switch (s) {
    case 1: case 2: return AM_F_BUTTON;
    case 3: case 4: return AM_F_LEVER;
    case 10: return AM_F_NICHE;
    }
    return lv->wdecor[w] ? AM_F_DECOR : AM_F_WALL;
}

void am_set_walls(AmLevel *lv, const uint8_t walls[AM_W * AM_H][4])
{
    int i, d;
    for (i = 0; i < AM_W * AM_H; i++) {
        AmCell *c = &lv->c[i];
        int open = 0, door = 0, ill = 0, dopen = 0;
        memcpy(c->wall, walls[i], 4);
        for (d = 0; d < 4; d++) {
            c->face[d] = (uint8_t)face_of(lv, c->wall[d]);
            open += c->face[d] == AM_F_OPEN;
            ill += c->face[d] == AM_F_ILLUSION;
            if (c->face[d] == AM_F_DOOR) {
                door++;
                dopen += lv->wflags[c->wall[d]] & 1;
            }
        }
        c->kind = door ? AM_DOOR : open + ill == 4 ? (ill ? AM_ILLUSION : AM_FLOOR) : AM_SOLID;
        c->open = door && dopen == door;
    }
}

int am_load_eob12(AmLevel *lv, int game, const char *dir, int level, int sub)
{
    char name[32];
    uint8_t *raw, *inf, *maz, vmp_preset[256];
    uint32_t rsize, n, msize;
    static uint8_t walls[AM_W * AM_H][4];
    int i, rc;
    memset(lv, 0, sizeof *lv);
    memset(vmp_preset, 0, sizeof vmp_preset);
    lv->game = game;
    lv->level = level;
    lv->sub = sub;
    if (game != 1 && game != 2)
        return -1;
    if (load_presets(lv, dir, vmp_preset))
        return -1;
    snprintf(name, sizeof name, "LEVEL%d.INF", level);
    if (!(raw = ww_read(dir, name, &rsize)))
        return -1;
    inf = ww_cps(raw, rsize, &n);
    free(raw);
    if (!inf)
        return -1;
    rc = game == 1 ? parse_eob1(lv, inf, n, vmp_preset, lv->wvmp) :
                     parse_eob2(lv, inf, n, sub, vmp_preset, lv->wvmp);
    for (i = 0; i < AM_W * AM_H; i++) {
        lv->c[i].to_level = -1;
        lv->c[i].to_block = -1;
    }
    if (!rc) {
        snprintf(name, sizeof name, "%s", lv->maze);
        if (!(maz = ww_read(dir, name, &msize)) || msize < 6 + AM_W * AM_H * 4) {
            free(maz);
            rc = -1;
        } else {
            memcpy(walls, maz + 6, sizeof walls);
            free(maz);
            am_set_walls(lv, (const uint8_t(*)[4])walls);
            if (game == 1)
                triggers(lv, inf, n, u16(inf), 0, 0);
            else {
                /* after the sub-levels: the end of the script space, the timers and monsters, the script */
                uint32_t t = u16(inf), q = t + 2, end = t + 2 <= n ? u16(inf + t) : 0;
                if (q < n && inf[q++] == 0xEC) {
                    while (q < n && (int8_t)inf[q++] != -1)
                        q++;
                    q += 30 * 14;
                }
                if (end && end < n && q < end)
                    triggers(lv, inf, n, end, q, 1);
            }
        }
    }
    free(inf);
    return rc;
}
