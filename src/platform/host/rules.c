/* SPDX-License-Identifier: GPL-3.0-or-later */
/* rules.c: EOB1's game rules from the Unofficial Patch 1.9.2 (docs/9c-phase8.md section 4.2, rules.h). Nothing of
   the patch is in this file: the player's copy is read when the game starts, checked by its files' hashes (the
   launcher's detection), and only what differs between it and the player's game is taken. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "rules.h"
#include "../pc/pc.h"
#include "../../frontend/frontend.h"

enum { R_LEVELS = 1, R_ITEMS = 2, R_NPCS = 4, R_SPELLS = 8 };
static int on;                          /* R_ bits */
static char game_dir[1024], patch_dir[1024];
static int n_changed;

static int has(const char *list, const char *name)
{
    size_t n = strlen(name);
    const char *s = list;
    while (s && *s) {
        while (*s == ',' || *s == ' ')
            s++;
        if (!strncmp(s, name, n) && (!s[n] || s[n] == ',' || s[n] == ' '))
            return 1;
        while (*s && *s != ',')
            s++;
    }
    return 0;
}

/* a file of a folder, its name in any case (the patch's files are upper case, a copy may not be) */
static uint8_t *load(const char *dir, const char *name, uint32_t *size)
{
    char path[1200], low[64];
    FILE *f;
    long n;
    uint8_t *b;
    size_t i;
    snprintf(path, sizeof path, "%s/%s", dir, name);
    if ((f = fopen(path, "rb")) == NULL) {
        for (i = 0; name[i] && i + 1 < sizeof low; i++)
            low[i] = (char)(name[i] >= 'A' && name[i] <= 'Z' ? name[i] + 32 : name[i]);
        low[i] = 0;
        snprintf(path, sizeof path, "%s/%s", dir, low);
        if ((f = fopen(path, "rb")) == NULL)
            return NULL;
    }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    b = (uint8_t *)malloc((size_t)n + 1);
    if (b && fread(b, 1, (size_t)n, f) != (size_t)n) {
        free(b);
        b = NULL;
    }
    fclose(f);
    *size = (uint32_t)n;
    return b;
}

int rules_init(const char *rules, const char *gamedir, const char *patchdir, char *msg, size_t cap)
{
    DetResult r;
    on = (has(rules, "levels") ? R_LEVELS : 0) | (has(rules, "items") ? R_ITEMS : 0) |
         (has(rules, "npcs") ? R_NPCS : 0) | (has(rules, "spellnames") ? R_SPELLS : 0);
    msg[0] = 0;
    if (!on)
        return 0;
    if (!patchdir || !patchdir[0]) {
        snprintf(msg, cap, "the game rules need the Unofficial Patch 1.9.2's folder (patch= in eob.ini): the "
                           "original is played");
        on = 0;
        return -1;
    }
    if (!detect_dir(patchdir, &r) || strcmp(r.game, "eob1") || !strstr(r.label, "Unofficial Patch") ||
        r.matched != r.total) {
        snprintf(msg, cap, "%s is not the Unofficial Patch 1.9.2 (its files' hashes differ): the original is played",
                 patchdir);
        on = 0;
        return -1;
    }
    snprintf(game_dir, sizeof game_dir, "%s", gamedir);
    snprintf(patch_dir, sizeof patch_dir, "%s", patchdir);
    snprintf(msg, cap, "game rules from the Unofficial Patch 1.9.2:%s%s%s%s", on & R_LEVELS ? " levels" : "",
             on & R_ITEMS ? " items" : "", on & R_NPCS ? " npcs" : "", on & R_SPELLS ? " spellnames" : "");
    return 0;
}

int rules_active(void)
{
    return on != 0;
}

/* ---- the PAKs: [u32 offset][name 0]... then the members; the index ends with the archive's size or 0 ---------- */
typedef struct { char name[16]; uint32_t off, size; } Member;

static int pak_index(const uint8_t *b, uint32_t n, Member *m, int max, int *end_is_size)
{
    uint32_t pos = 0, first = 0;
    int k = 0, i;
    for (;;) {
        uint32_t off;
        size_t len;
        if (pos + 4 > n)
            return -1;
        off = (uint32_t)b[pos] | (uint32_t)b[pos + 1] << 8 | (uint32_t)b[pos + 2] << 16 | (uint32_t)b[pos + 3] << 24;
        pos += 4;
        if (!first)
            first = off;
        if (off == 0 || off >= n || pos >= first) {
            *end_is_size = off == n;
            break;
        }
        len = strnlen((const char *)b + pos, n - pos);
        if (!len || len >= sizeof m[0].name || k == max)
            return -1;
        memcpy(m[k].name, b + pos, len + 1);
        m[k].off = off;
        k++;
        pos += (uint32_t)len + 1;
    }
    for (i = 0; i < k; i++)
        m[i].size = (i + 1 < k ? m[i + 1].off : n) - m[i].off;
    return k;
}

static int wanted(const char *member)
{
    if ((on & R_ITEMS) && !strcmp(member, "ITEM.DAT"))
        return 1;
    if ((on & R_LEVELS) && (!strcmp(member, "LEVEL1.MAZ") || !strcmp(member, "LEVEL2.MAZ") ||
                            !strcmp(member, "LEVEL3.MAZ") || !strcmp(member, "LEVEL4.MAZ") ||
                            !strcmp(member, "LEVEL9.MAZ")))
        return 1;
    return 0;
}

void rules_open(const char *name, uint8_t **data, uint32_t *size)
{
    Member a[64], b[64];
    int na, nb, ea, eb, i, j, any = 0;
    uint8_t *pb, *out;
    uint32_t sb, hdr, total, pos;
    if (!(on & (R_LEVELS | R_ITEMS)) || strncmp(name, "EOBDATA", 7) || !strstr(name, ".PAK"))
        return;
    na = pak_index(*data, *size, a, 64, &ea);
    for (i = 0; i < na; i++)
        any |= wanted(a[i].name);
    if (na <= 0 || !any || (pb = load(patch_dir, name, &sb)) == NULL)
        return;
    nb = pak_index(pb, sb, b, 64, &eb);
    /* the new index: the same members in the same order, the wanted ones the patch's */
    hdr = 4;
    for (i = 0; i < na; i++)
        hdr += 4 + (uint32_t)strlen(a[i].name) + 1;
    total = hdr;
    for (i = 0; i < na; i++) {
        const Member *src = &a[i];
        if (wanted(a[i].name))
            for (j = 0; j < nb; j++)
                if (!strcmp(b[j].name, a[i].name))
                    src = &b[j];
        total += src->size;
    }
    out = (uint8_t *)malloc(total + 1);
    if (!out) {
        free(pb);
        return;
    }
    pos = hdr;
    {
        uint32_t ipos = 0;
        for (i = 0; i < na; i++) {
            const Member *src = &a[i];
            const uint8_t *from = *data;
            size_t len = strlen(a[i].name) + 1;
            if (wanted(a[i].name))
                for (j = 0; j < nb; j++)
                    if (!strcmp(b[j].name, a[i].name)) {
                        src = &b[j];
                        from = pb;
                        n_changed++;
                        pc_log("rules: %s %s, the patch's", name, a[i].name);
                    }
            out[ipos] = (uint8_t)pos;
            out[ipos + 1] = (uint8_t)(pos >> 8);
            out[ipos + 2] = (uint8_t)(pos >> 16);
            out[ipos + 3] = (uint8_t)(pos >> 24);
            memcpy(out + ipos + 4, a[i].name, len);
            ipos += 4 + (uint32_t)len;
            memcpy(out + pos, from + src->off, src->size);
            pos += src->size;
        }
        memset(out + ipos, 0, 4);
        if (ea) {
            out[ipos] = (uint8_t)total;
            out[ipos + 1] = (uint8_t)(total >> 8);
            out[ipos + 2] = (uint8_t)(total >> 16);
            out[ipos + 3] = (uint8_t)(total >> 24);
        }
    }
    free(pb);
    free(*data);
    *data = out;
    *size = total;
    pc_log("rules: %s with the patch's members", name);
}

/* ---- the program's variables -------------------------------------------------------------------------------- */
/* byte k of a variable in the original's layout, written to the host's (a record's pointers are skipped) */
static void put_byte(const PcRule *v, uint32_t k, uint8_t x)
{
    uint32_t r, ro, h = 0;
    size_t hsize;
    int i;
    if (!v->rec) {
        ((uint8_t *)v->p)[k] = x;
        return;
    }
    r = k / v->rec;
    ro = k % v->rec;
    hsize = v->rec + v->nptr * (sizeof(void *) - 4);
    for (i = 0; i < v->nptr; i++) {
        if (ro >= v->ptr[i] && ro < v->ptr[i] + 4u)
            return;
        if (ro >= v->ptr[i] + 4u)
            h += (uint32_t)(sizeof(void *) - 4);
    }
    ((uint8_t *)v->p)[r * hsize + ro + h] = x;
}

void rules_program(const char *dos_path, const PcRule *table)
{
    uint8_t *ga, *pa;
    uint32_t na, np;
    const PcRule *v;
    const char *base = strrchr(dos_path, '\\');
    base = base ? base + 1 : dos_path;
    if (!(on & (R_NPCS | R_SPELLS)) || !table || strcmp(base, "EOB.EXE"))
        return;
    if ((ga = load(game_dir, "EOB.EXE", &na)) == NULL || (pa = load(patch_dir, "EOB.EXE", &np)) == NULL || na != np) {
        free(ga);
        pc_log("rules: EOB.EXE not read");
        return;
    }
    for (v = table; v->name; v++) {
        uint32_t img = (uint32_t)(ga[8] | ga[9] << 8) * 16 + (uint32_t)v->dgroup_para * 16;
        uint32_t at = img + v->dgroup_off, k;
        int n = 0;
        if (at + v->size > na)
            continue;
        if (v->strings && (on & R_SPELLS)) {
            /* the table's far pointers: their offsets name the strings in DGROUP */
            for (k = 0; k < v->size / 4; k++) {
                uint32_t s = img + (uint32_t)(ga[at + k * 4] | ga[at + k * 4 + 1] << 8);
                if (s < na && strncmp((const char *)ga + s, (const char *)pa + s, 64)) {
                    size_t len = strnlen((const char *)pa + s, 64);
                    char *c = (char *)malloc(len + 1);
                    memcpy(c, pa + s, len);
                    c[len] = 0;
                    ((char **)v->p)[k] = c;
                    n++;
                }
            }
        } else if (!v->strings && !strcmp(v->name, "npcPresets") && (on & R_NPCS)) {
            for (k = 0; k < v->size; k++)
                if (ga[at + k] != pa[at + k]) {
                    put_byte(v, k, pa[at + k]);
                    n++;
                }
        }
        if (n)
            pc_log("rules: %s, %d changed", v->name, n);
        n_changed += n;
    }
    free(ga);
    free(pa);
}

int rules_changed(void)
{
    return n_changed;
}
