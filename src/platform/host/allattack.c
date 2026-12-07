/* SPDX-License-Identifier: GPL-3.0-or-later */
/* allattack.c: EOB1's and EOB2's ALL ATTACK button, as EOB3 has one (owner's requests, 2026-12-01 for EOB2,
   2026-12-02 for EOB1). A button in the style of
   the play screen's own (the arrows' bevel, CAMP's gold letters) in the empty stone under the arrows; a click on it,
   or Space where the game has no use for Space (the spell book's list takes it), makes every party member attack
   with the weapons in their hands, as a right click on each hand would: at the dungeon's input (hooks.tsv id 1, a
   safe point) the host calls the game's own gui_processWeaponSlotClickRight for each hand that holds a weapon
   (sched.tsv kind call), which keeps all of the game's rules (who can act, the hand's turn, the weapon's use). The
   back rows' close weapons are left out (the game would only say they cannot reach); an empty hand fights with
   the fist. As EOB3's (EYE.RES, PC message 163 "use/attack request" with the auto-attack's flags): hand 1 then
   hand 2 of party members 1-6, items that are no weapon (shields, books, symbols) skipped, back rows' close
   weapons silent; EOB3's per-character switch (a left click on the name) is not taken over, as EOB2's name
   already has its own click: every member attacks.

   The button is drawn into the picture the window shows, never into the game's memory: the game's state, its
   saves and every replay are the same with it or without it. It is shown while the game is at its dungeon input
   (the last turn less than a second ago) and the arrows are on the screen.

   EOB1 and EOB2 differ only in the party's record (EOB1 0F3h bytes, the hands at 77h; EOB2 159h, at 0DDh) and the
   play screen's colours (EOB1's buttons bluer, CAMP's shadow left of its letters); the game is told apart by the
   party record's size (sched.tsv), so a replay's check needs no game name. */
#include <stdlib.h>
#include <string.h>
#include <SDL3/SDL.h>
#include "allattack.h"

#define BX0 4                           /* the button: as wide as the arrows' block above it */
#define BY0 164
#define BX1 64
#define BY1 175

/* a game's party record and play screen: the record's size, the hands' offset, the buttons' face, light, dark and
   corner colours, CAMP's three golds and its letters' shadow, and the shadow's side */
typedef struct Look {
    uint32_t rec, hands;
    uint8_t face[3], light[3], dark[3], corner[3], gold[3][3], edge[3];
    int edge_dx;
} Look;
static const Look looks[2] = {
    {0xF3, 0x77, {0x65, 0x69, 0xB6}, {0x8A, 0x92, 0xCF}, {0x2C, 0x30, 0x8A}, {0x51, 0x55, 0xA6},
     {{0xF7, 0xCF, 0x79}, {0xE7, 0xBE, 0x69}, {0xC3, 0x96, 0x49}}, {0x18, 0x18, 0x2C}, -1},     /* EOB1 */
    {0x159, 0xDD, {0x6D, 0x6D, 0x8A}, {0x96, 0x96, 0xAE}, {0x34, 0x34, 0x51}, {0x59, 0x59, 0x75},
     {{0xF7, 0xCF, 0x79}, {0xE7, 0xBE, 0x69}, {0xC3, 0x96, 0x49}}, {0x41, 0x18, 0x1C}, 1},      /* EOB2 */
};
static const Look *look;                /* from the party record at the first turn */

static int on, pending, pressed_held, shown;
static int mouse_x = -100, mouse_y = -100;     /* the pointer, in the game's pixels (aa_mouse) */
/* the stone under the button while the pointer is away: where the picture differs from it with the pointer near,
   the pixel is the pointer's (or a carried item's), drawn by the game into the picture, and stays above the button */
static uint8_t stone[(BY1 - BY0 + 1) * (BX1 - BX0 + 1)];
static int have_stone;
static int test_turn;                   /* EOB_ALL_ATTACK_TURN=N: the button pressed at the N-th turn (checks) */
static uint64_t last_turn, pressed_until;
static int spellbook;                   /* the game's updateFlags at the last turn: a spell book open */

static void test_init(void)
{
    static int done;
    const char *t = getenv("EOB_ALL_ATTACK_TURN");
    if (done)
        return;
    done = 1;
    if (t && atoi(t) > 0) {
        on = 1;
        test_turn = atoi(t);
    }
}

void aa_init(const char *game, int enable)
{
    on = enable && (!strcmp(game, "eob1") || !strcmp(game, "eob2"));
    test_init();
}

static const PcRule *rule(const PcRule *r, const char *name)
{
    for (; r && r->name; r++)
        if (!strcmp(r->name, name))
            return r;
    return NULL;
}

/* a byte of record i at the original's offset o, in the host's layout (pointers wider, as rules.c put_byte) */
static const uint8_t *at(const PcRule *v, int i, uint32_t o)
{
    uint32_t hsize = v->rec, h = 0, k;
    if (!v->rec)
        return (const uint8_t *)v->p + o;
    for (k = 0; k < v->nptr; k++)
        hsize += (uint32_t)(sizeof(void *) - 4);
    for (k = 0; k < v->nptr; k++)
        if (o >= v->ptr[k] + 4u)
            h += (uint32_t)(sizeof(void *) - 4);
    return (const uint8_t *)v->p + (size_t)i * hsize + o + h;
}

static int s16at(const uint8_t *p)
{
    return (int16_t)(p[0] | p[1] << 8);
}

/* the kind of what a hand holds (items[i].type's itemTypes[].extraProperties & 7Fh): 1 close, 2 thrown, 3 shot */
static int hand_kind(const PcRule *party, const PcRule *items, const PcRule *types, int c, int slot, int *item)
{
    int it = s16at(at(party, c, look->hands + 2 * slot)), tp;
    *item = it;
    if (it < 0 || (uint32_t)it * 14 >= items->size)
        return 0;
    tp = (int8_t)*at(items, 0, (uint32_t)it * 14 + 4);     /* an empty hand: item 0's type, the fist, as the game */
    if (tp < 0 || (uint32_t)tp * 16 >= types->size)
        return 0;
    return s16at(at(types, 0, (uint32_t)tp * 16 + 0xE)) & 0x7F;
}

void aa_turn(void *(*call)(const char *), const PcRule *rules)
{
    const PcRule *uf, *party, *items, *types;
    void (*right)(int16_t, int16_t);
    void (*hide)(void), (*show)(void);
    int c;
    test_init();
    if (!on)
        return;
    if (!look) {
        const PcRule *p = rule(rules, "party");
        for (c = 0; c < 2 && p; c++)
            if (looks[c].rec == p->rec)
                look = &looks[c];
        if (!look) {
            on = 0;                     /* not EOB1 or EOB2: no button */
            return;
        }
    }
    last_turn = SDL_GetTicks();
    if ((uf = rule(rules, "updateFlags")) != NULL)
        spellbook = *(const uint8_t *)uf->p != 0;
    if (test_turn > 0 && --test_turn == 0) {
        pending = 1;
        SDL_Log("all attack: pressed (EOB_ALL_ATTACK_TURN)");
    }
    if (!pending)
        return;
    pending = 0;
    right = (void (*)(int16_t, int16_t))call("gui_processWeaponSlotClickRight");
    hide = (void (*)(void))call("hideMouse");
    show = (void (*)(void))call("showMouse");
    party = rule(rules, "party");
    items = rule(rules, "items");
    types = rule(rules, "itemTypes");
    if (!right || !hide || !show || !party || !items || !types)
        return;
    hide();
    for (c = 0; c < 6; c++) {
        int item0, item1, k0 = hand_kind(party, items, types, c, 0, &item0),
            k1 = hand_kind(party, items, types, c, 1, &item1);
        int use0 = k0 >= 1 && k0 <= 3, use1 = k1 >= 1 && k1 <= 3;
        if (c > 1) {                    /* the back rows: no close weapon reaches */
            use0 = use0 && k0 != 1;
            use1 = use1 && k1 != 1;
        }
        if (use0)
            right((int16_t)c, 0);
        if (use1)
            right((int16_t)c, 1);
        if (getenv("EOB_ALL_ATTACK_TURN"))
            SDL_Log("all attack: %d hands %d/%d items %d/%d -> %d%d", c, k0, k1, item0, item1, use0, use1);
    }
    show();
}

/* ---- the button --------------------------------------------------------------------------------------------- */
static int nearest(const uint8_t rgb[256][3], int r, int g, int b)
{
    int i, best = 0, bd = 1 << 30;
    for (i = 0; i < 256; i++) {
        int d = (rgb[i][0] - r) * (rgb[i][0] - r) + (rgb[i][1] - g) * (rgb[i][1] - g) +
                (rgb[i][2] - b) * (rgb[i][2] - b);
        if (d < bd) {
            bd = d;
            best = i;
        }
    }
    return best;
}

static int is_rgb(const uint8_t *idx, const uint8_t rgb[256][3], int x, int y, int r, int g, int b)
{
    const uint8_t *c = rgb[idx[y * 320 + x]];
    return abs(c[0] - r) < 12 && abs(c[1] - g) < 12 && abs(c[2] - b) < 12;
}

/* the play screen's arrows are there: their black frame and a button's light top edge and face */
static int arrows_shown(const uint8_t *idx, const uint8_t rgb[256][3])
{
    return is_rgb(idx, rgb, 4, 150, 0, 0, 0) && is_rgb(idx, rgb, 64, 150, 0, 0, 0) &&
           is_rgb(idx, rgb, 30, 162, 0, 0, 0) &&
           is_rgb(idx, rgb, 10, 145, look->light[0], look->light[1], look->light[2]) &&
           is_rgb(idx, rgb, 10, 147, look->face[0], look->face[1], look->face[2]);
}

static uint8_t pick(const uint8_t rgb[256][3], const uint8_t c[3])
{
    return (uint8_t)nearest(rgb, c[0], c[1], c[2]);
}

/* ALL ATTACK in the letters of the play screen's CAMP (gold, a dark edge below and to its side): 4 x 7, T 5 x 7 */
static const char *glyph(char ch, int *w)
{
    static const char A[] = ".##.#..##..######..##..##..#", L[] = "#...#...#...#...#...#...####",
                      C[] = ".####...#...#...#...#....###", K[] = "#..##..##.#.##..#.#.#..##..#",
                      T[] = "#####..#....#....#....#....#....#..";
    *w = 4;
    switch (ch) {
    case 'A': return A;
    case 'L': return L;
    case 'C': return C;
    case 'K': return K;
    case 'T': *w = 5; return T;
    }
    return NULL;
}

void aa_overlay(uint8_t *idx, const uint8_t rgb[256][3])
{
    static const char text[] = "ALL ATTACK";
    int x, y, i, tw = 0, pen, down;
    uint8_t black, face, light, dark, corner, gold[3], edge;
    static uint8_t keep[(BY1 - BY0 + 1) * (BX1 - BX0 + 1)];
    static uint8_t under[(BY1 - BY0 + 1) * (BX1 - BX0 + 1)];
    const int bw = BX1 - BX0 + 1;
    uint64_t now;
    shown = 0;
    memset(keep, 0, sizeof keep);
    if (!on || !look)
        return;
    now = SDL_GetTicks();
    if (!last_turn || now - last_turn > 1000 || !arrows_shown(idx, rgb))
        return;
    shown = 1;
    down = pressed_held || now < pressed_until;
    {   /* the pointer (an arrow, or a carried item centred on it) near the button: its pixels kept */
        int near = mouse_x >= BX0 - 32 && mouse_x <= BX1 + 16 && mouse_y >= BY0 - 32 && mouse_y <= BY1 + 16;
        for (y = BY0; y <= BY1; y++)
            for (x = BX0; x <= BX1; x++) {
                int k = (y - BY0) * bw + x - BX0;
                under[k] = idx[y * 320 + x];
                if (!near)
                    stone[k] = under[k];
                else if (have_stone && stone[k] != under[k])
                    keep[k] = 1;
            }
        if (!near)
            have_stone = 1;
    }
    black = (uint8_t)nearest(rgb, 0, 0, 0);
    face = pick(rgb, look->face);
    light = pick(rgb, look->light);
    dark = pick(rgb, look->dark);
    corner = pick(rgb, look->corner);
    for (i = 0; i < 3; i++)
        gold[i] = pick(rgb, look->gold[i]);
    edge = pick(rgb, look->edge);
    for (y = BY0; y <= BY1; y++)        /* the frame, the bevel (light top and right as the arrows'; a press turns
                                           it round) and the face */
        for (x = BX0; x <= BX1; x++) {
            uint8_t c = face;
            if (x == BX0 || x == BX1 || y == BY0 || y == BY1)
                c = black;
            else if (y == BY0 + 1 && x == BX0 + 1)
                c = corner;
            else if (y == BY0 + 1 || x == BX1 - 1)
                c = down ? dark : light;
            else if (y == BY1 - 1 || x == BX0 + 1)
                c = down ? light : dark;
            idx[y * 320 + x] = c;
        }
    for (i = 0; text[i]; i++) {
        int w;
        tw += text[i] == ' ' ? 3 : (glyph(text[i], &w), w + 1);
    }
    tw -= 1;
    pen = (BX0 + BX1 + 1 - tw) / 2 + down;
    for (i = 0; text[i]; i++) {
        int w, gx, gy;
        const char *g = glyph(text[i], &w);
        if (!g) {
            pen += 3;
            continue;
        }
        for (gy = 0; gy < 7; gy++)      /* the dark edge first, then the letter over it */
            for (gx = 0; gx < w; gx++)
                if (g[gy * w + gx] == '#')
                    idx[(BY0 + 3 + gy + down) * 320 + pen + gx + look->edge_dx] = edge;
        for (gy = 0; gy < 7; gy++)
            for (gx = 0; gx < w; gx++)
                if (g[gy * w + gx] == '#')
                    idx[(BY0 + 2 + gy + down) * 320 + pen + gx] = gold[gy < 2 ? 0 : gy < 5 ? 1 : 2];
        pen += w + 1;
    }
    for (y = BY0; y <= BY1; y++)        /* the pointer's pixels above the button */
        for (x = BX0; x <= BX1; x++)
            if (keep[(y - BY0) * bw + x - BX0])
                idx[y * 320 + x] = under[(y - BY0) * bw + x - BX0];
}

static int inside(int x, int y)
{
    return x >= BX0 && x <= BX1 && y >= BY0 && y <= BY1;
}

static void ask(void)
{
    if (SDL_GetTicks() - last_turn < 400) {     /* the game is at its input: the attack at its next turn */
        pending = 1;
        pressed_until = SDL_GetTicks() + 150;
    }
}

int aa_mouse(int x, int y, int buttons)
{
    static int was;
    int press = buttons & ~was;
    was = buttons;
    mouse_x = x;
    mouse_y = y;
    if (!on)
        return buttons;
    if (pressed_held) {                 /* a press that began on the button: the game sees no button until all go */
        if (!buttons)
            pressed_held = 0;
        return 0;
    }
    if (press && shown && inside(x, y)) {
        pressed_held = 1;
        ask();
        return 0;
    }
    return buttons;
}

int aa_space(int down, int repeat)
{
    static int taken;                   /* the press was the button's: so is its release */
    if (!down) {
        int t = taken;
        taken = 0;
        return t;
    }
    if (!on || spellbook || !last_turn || SDL_GetTicks() - last_turn > 400)
        return taken && repeat;         /* the spell book's list, or not at the dungeon: the game's Space */
    if (!repeat)
        ask();
    taken = 1;
    return 1;
}
