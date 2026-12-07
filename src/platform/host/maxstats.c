/* SPDX-License-Identifier: GPL-3.0-or-later */
/* maxstats.c: new characters at their best (owner's request, 2026-12-03). The three games' character generators let
   the player change a rolled character's stats in Modify, within the limits of its race and class; with this setting
   (eob.ini all three sections, max_stats, on by default; the launcher's "Max stats" row) a character comes out of
   the roll with every stat at those limits: strength (with its percentile where the race and class allow 18/00),
   intelligence, wisdom, dexterity, constitution and charisma at the game's own chargenMaxStats, which generateStats
   has just set from the race's and the class's tables (setStatLimits); the armour class the game's own for that
   dexterity (10 + getDexArmorClassModifier); the hit points the most Modify allows (EOB1's maxHitpoints, EOB2's and
   EOB3's getCharacterMaxHp, of the class, the constitution and the levels). Modify and Reroll work as before.

   The game's own code does the reckoning; the host only writes the result into the character, at safe points
   (hooks.tsv): id 2 at generateStats' start marks a roll, id 4 at statsAndFacesMenu's start (which only a new
   character's first roll leads to) sets the stats before they are drawn, id 3 at printStats ends the mark: a
   Reroll (generateStats, then printStats, inside the menu) rolls the dice as the original does (owner, 2026-12-03),
   and a character only viewed again is left as it is. The record's layout is told by its size (sched.tsv's
   party row): EOB1's 0F3h bytes (hit points one byte each), EOB2's and EOB3's CHGEN's 159h. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "maxstats.h"

static int on, rolled;

void ms_init(int enable)
{
    const char *t = getenv("EOB_MAX_STATS");      /* checks: 1 on, 0 off, whatever the setting */
    on = t && *t ? atoi(t) != 0 : enable;
}

static const PcRule *rule(const PcRule *r, const char *name)
{
    for (; r && r->name; r++)
        if (!strcmp(r->name, name))
            return r;
    return NULL;
}

/* record i's byte at the original's offset o, in the host's layout (wider pointers, as allattack.c at) */
static uint8_t *at(const PcRule *v, int i, uint32_t o)
{
    uint32_t hsize = v->rec, h = 0, k;
    if (!v->rec)
        return (uint8_t *)v->p + o;
    for (k = 0; k < v->nptr; k++)
        hsize += (uint32_t)(sizeof(void *) - 4);
    for (k = 0; k < v->nptr; k++)
        if (o >= v->ptr[k] + 4u)
            h += (uint32_t)(sizeof(void *) - 4);
    return (uint8_t *)v->p + (size_t)i * hsize + o + h;
}

static int s16at(const uint8_t *p)
{
    return (int16_t)(p[0] | p[1] << 8);
}

static void put16(uint8_t *p, int v)
{
    p[0] = (uint8_t)v;
    p[1] = (uint8_t)(v >> 8);
}

void ms_hook(int id, void *(*call)(const char *), const PcRule *rules)
{
    const PcRule *party, *box, *maxs;
    int16_t (*dexac)(char), (*maxhp)(char, char, char, char, char);
    int c, i, wide, str, hp, cls, lv;
    uint8_t *p;
    if (!on)
        return;
    if (id == 2 || id == 3) {           /* a roll marked; the stats shown: a Reroll's, left to the dice */
        rolled = id == 2;
        return;
    }
    if (id != 4 || !rolled)
        return;
    rolled = 0;
    party = rule(rules, "party");
    box = rule(rules, "activeBox");
    maxs = rule(rules, "chargenMaxStats");
    dexac = (int16_t (*)(char))call("getDexArmorClassModifier");
    maxhp = (int16_t (*)(char, char, char, char, char))call("getCharacterMaxHp");
    if (!maxhp)
        maxhp = (int16_t (*)(char, char, char, char, char))call("maxHitpoints");
    if (!party || !box || !maxs || !dexac || !maxhp || (party->rec != 0xF3 && party->rec != 0x159))
        return;
    wide = party->rec == 0x159;
    c = s16at(at(box, 0, 0));
    if (c < 0 || c > 5)
        return;
    p = at(party, c, 0);
    str = s16at(at(maxs, 0, 0));        /* strength: its percentile in the high byte (0: none) */
    p[0x0D] = p[0x0E] = (uint8_t)(str & 0xFF);
    p[0x0F] = p[0x10] = (uint8_t)((str >> 8) & 0xFF);
    for (i = 1; i < 6; i++)             /* intelligence, wisdom, dexterity, constitution, charisma: cur, max */
        p[0x0F + 2 * i] = p[0x10 + 2 * i] = (uint8_t)s16at(at(maxs, 0, (uint32_t)(2 * i)));
    cls = wide ? 0x22 : 0x20;
    lv = wide ? 0x26 : 0x24;
    hp = maxhp((char)p[cls], (char)p[0x17], (char)p[lv], (char)p[lv + 1], (char)p[lv + 2]);
    if (wide) {
        put16(p + 0x1B, hp);
        put16(p + 0x1D, hp);
        p[0x1F] = (uint8_t)(dexac((char)p[0x15]) + 10);
    } else {
        p[0x1B] = p[0x1C] = (uint8_t)hp;
        p[0x1D] = (uint8_t)(dexac((char)p[0x15]) + 10);
    }
    if (getenv("EOB_MAX_STATS"))
        fprintf(stderr, "max stats: box %d str %d/%d int %d wis %d dex %d con %d cha %d ac %d hp %d\n", c, p[0x0D],
                p[0x0F], p[0x11], p[0x13], p[0x15], p[0x17], p[0x19], (int8_t)p[wide ? 0x1F : 0x1D], hp);
}
