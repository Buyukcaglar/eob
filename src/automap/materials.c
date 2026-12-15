/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Original first-person art sampled for upright map faces and a narrow near-ground material strip. These are
   adaptations, not recovered overhead textures. EOB1/2 use VCN/VMP/PAL; EOB3 uses the observed wall resource's
   VFX shapes and palettes. The plain map remains usable when a resource is absent or malformed. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include "materials.h"
#include "wwfile.h"

#define BG_W 176
#define BG_H 120
#define WALL_W 128
#define WALL_H 96
#define BG_WORDS 330
#define SET_WORDS 431
#define FRONT_OFF 0xEF
#define MAX_SETS 63
#define MAX_VCN (2u * 1024 * 1024)

struct AmMaterials {
    int keyed, ok, game, level, sub, wallset3, forest, nsets;
    char dir[600], wallset[16], palette[16];
    uint32_t pal[256], background[BG_W * BG_H], cap;
    uint32_t *pixels;
    AmTexture wall[MAX_SETS + 1], floor;
};
static AmMaterials cache;

static unsigned u16(const uint8_t *b) { return b[0] | (unsigned)b[1] << 8; }
static uint32_t u32(const uint8_t *b)
{
    return b[0] | (uint32_t)b[1] << 8 | (uint32_t)b[2] << 16 | (uint32_t)b[3] << 24;
}

void am_materials_reset(void)
{
    free(cache.pixels);
    memset(&cache, 0, sizeof cache);
}

/* The material loader requires a complete CPS stream; ww_cps also accepts truncated streams for old analysis
   tools. Keep the format80 operations bounded here and reject incomplete output rather than colouring with it. */
static uint8_t *unpack_vcn(const uint8_t *b, uint32_t size, uint32_t *out_size)
{
    uint32_t want, i, o = 0, pal;
    uint8_t *d;
    unsigned method;
    if (!b || size < 10)
        return NULL;
    method = u16(b + 2);
    want = u32(b + 4);
    pal = u16(b + 8);
    if (want < 34 || want > MAX_VCN || pal > size - 10 || (method != 0 && method != 4))
        return NULL;
    i = 10 + pal;
    d = (uint8_t *)malloc(want);
    if (!d)
        return NULL;
    if (!method) {
        if (want > size - i)
            goto bad;
        memcpy(d, b + i, want);
        o = want;
    }
    while (o < want && i < size) {
        unsigned c = b[i++];
        uint32_t n, p;
        if (c == 0x80)
            break;
        if (!(c & 0x80)) {
            if (i >= size)
                goto bad;
            n = (c >> 4) + 3;
            p = ((c & 15) << 8) | b[i++];
            if (!p || p > o)
                goto bad;
            p = o - p;
        } else if (!(c & 0x40)) {
            n = c & 63;
            if (n > size - i || n > want - o)
                goto bad;
            memcpy(d + o, b + i, n);
            i += n;
            o += n;
            continue;
        } else if (c == 0xFE) {
            if (size - i < 3)
                goto bad;
            n = u16(b + i);
            if (n > want - o)
                goto bad;
            memset(d + o, b[i + 2], n);
            i += 3;
            o += n;
            continue;
        } else if (c == 0xFF) {
            if (size - i < 4)
                goto bad;
            n = u16(b + i);
            p = u16(b + i + 2);
            i += 4;
        } else {
            if (size - i < 2)
                goto bad;
            n = (c & 63) + 3;
            p = u16(b + i);
            i += 2;
        }
        if (p >= o || n > want - o)
            goto bad;
        while (n--)
            d[o++] = d[p++];
    }
    if (o != want)
        goto bad;
    *out_size = want;
    return d;
bad:
    free(d);
    return NULL;
}

static uint32_t colour(const uint8_t *b)
{
    return 0xFF000000u | (uint32_t)((b[0] & 63) * 255 / 63) << 16 |
           (uint32_t)((b[1] & 63) * 255 / 63) << 8 | (uint32_t)((b[2] & 63) * 255 / 63);
}

/* Names are DOS material names, never paths. Ignore extension, trailing spaces and stale bytes after NUL. */
static int basename16(char *out, const char *in)
{
    int i;
    for (i = 0; i < 15 && in[i] && in[i] != '.' && in[i] != ' '; i++) {
        unsigned char c = (unsigned char)in[i];
        if (!isalnum(c) && c != '_' && c != '-')
            return 0;
        out[i] = (char)toupper(c);
    }
    out[i] = 0;
    return i != 0;
}

static uint8_t *read_named(const char *dir, const char *set, const char *ext, uint32_t *n)
{
    char name[24];
    snprintf(name, sizeof name, "%s.%s", set, ext);
    return ww_read_limit(dir, name, n, !strcmp(ext, "PAL") ? 768u :
                         !strcmp(ext, "VMP") ? 2u + 2u * (BG_WORDS + MAX_SETS * SET_WORDS) : MAX_VCN);
}

static int put_tile(uint32_t *out, int pitch, unsigned word, const uint8_t *tiles, uint32_t ntiles,
                    const uint8_t *map, int clear)
{
    unsigned t = word & 0x3FFF;
    int x, y;
    const uint8_t *b;
    if (t >= ntiles)
        return 0;
    b = tiles + t * 32;
    for (y = 0; y < 8; y++)
        for (x = 0; x < 8; x++) {
            int sx = word & 0x4000 ? 7 - x : x;
            int c = sx & 1 ? b[y * 4 + sx / 2] & 15 : b[y * 4 + sx / 2] >> 4;
            if (!clear || c)
                out[y * pitch + x] = cache.pal[map[c]];
        }
    return 1;
}

static int prepare12(const char *dir, const AmLevel *lv)
{
    char set[16], palname[16];
    uint8_t *b = NULL, *vcn = NULL, *vmp = NULL;
    uint32_t n = 0, vn, ntiles, nwords, k, i;
    int ok = 0;
    if (!basename16(set, lv->wallset) || !basename16(palname, lv->palette[0] ? lv->palette : lv->wallset))
        return 0;
    cache.forest = !strcmp(set, "FOREST");
    b = read_named(dir, palname, "PAL", &n);
    if (!b || n != 768)
        goto done;
    for (i = 0; i < 256; i++)
        cache.pal[i] = colour(b + 3 * i);
    free(b);
    b = read_named(dir, set, "VCN", &n);
    if (!b || n > MAX_VCN || !(vcn = unpack_vcn(b, n, &vn)) || (vn - 34) % 32)
        goto done;
    ntiles = (vn - 34) / 32;
    vmp = read_named(dir, set, "VMP", &n);
    if (!vmp || n < 2 + 2 * (BG_WORDS + SET_WORDS) || (n - 2) % 2)
        goto done;
    nwords = (n - 2) / 2;
    if (nwords != u16(vmp) || nwords > BG_WORDS + MAX_SETS * SET_WORDS || (nwords - BG_WORDS) % SET_WORDS)
        goto done;
    cache.nsets = (int)((nwords - BG_WORDS) / SET_WORDS);
    cache.pixels = (uint32_t *)calloc((size_t)cache.nsets * WALL_W * WALL_H, sizeof *cache.pixels);
    if (!cache.pixels)
        goto done;
    for (i = 0; i < BG_WORDS; i++)
        if (!put_tile(cache.background + i / 22 * 8 * BG_W + i % 22 * 8, BG_W,
                      u16(vmp + 2 + 2 * i), vcn + 34, ntiles, vcn + 2, 0))
            goto done;
    for (k = 1; k <= (uint32_t)cache.nsets; k++) {
        uint32_t *px = cache.pixels + (k - 1) * WALL_W * WALL_H;
        cache.wall[k].px = px;
        cache.wall[k].w = cache.wall[k].pitch = WALL_W;
        cache.wall[k].h = WALL_H;
        for (i = 0; i < 192; i++) {
            unsigned word = u16(vmp + 2 + 2 * (BG_WORDS + (k - 1) * SET_WORDS + FRONT_OFF + i));
            /* A missing tile and foreground index zero remain transparent, never filled with sky/floor. */
            if (word && !put_tile(px + i / 16 * 8 * WALL_W + i % 16 * 8, WALL_W, word,
                                  vcn + 34, ntiles, vcn + 18, (word & 0x8000) != 0))
                goto done;
        }
    }
    ok = 1;
done:
    free(b);
    free(vcn);
    free(vmp);
    return ok;
}

static int palette3(const char *dir, const char *name, int first)
{
    uint32_t size = 0, n, off, i;
    const uint8_t *b = am3_resource(dir, -1, name, &size, NULL);
    if (!b || size < 4)
        return 0;
    n = u16(b);
    off = u16(b + 2);
    if (off < 4 || off > size || !n || n > (uint32_t)(256 - first) || n > (size - off) / 3)
        return 0;
    for (i = 0; i < n; i++)
        cache.pal[first + i] = colour(b + off + 3 * i);
    return 1;
}

/* A bounded VFX 1.10 shape. Off-screen spans are parsed but not written; dimensions and run arithmetic cannot
   expand with corrupt input. Transparent runs remain zero in the destination. */
static int shape3(const uint8_t *b, uint32_t n, unsigned k, uint32_t *px, int w, int h)
{
    uint32_t count, p, end, j;
    int x0, y0, x1, y1, y;
    if (n < 8 || memcmp(b, "1.10", 4))
        return 0;
    count = u32(b + 4);
    if (count > (n - 8) / 8 || k >= count)
        return 0;
    p = u32(b + 8 + 8 * k);
    if (p < 8 + 8 * count || p > n || n - p < 24)
        return 0;
    end = n;
    for (j = 0; j < count; j++) {
        uint32_t next = u32(b + 8 + 8 * j);
        if (next > p && next < end)
            end = next;
    }
    if (end - p < 24)
        return 0;
    x0 = (int32_t)u32(b + p + 8);
    y0 = (int32_t)u32(b + p + 12);
    x1 = (int32_t)u32(b + p + 16);
    y1 = (int32_t)u32(b + p + 20);
    if (x0 < -1024 || y0 < -1024 || x1 > 1024 || y1 > 1024 || x1 < x0 || y1 < y0)
        return 0;
    p += 24;
    for (y = y0; y <= y1; y++) {
        int x = x0, ended = 0;
        while (p < end) {
            unsigned c = b[p++], run = c >> 1, i;
            if (!c) {
                ended = 1;
                break;
            }
            if (c == 1) {
                if (p >= end)
                    return 0;
                run = b[p++];
                if (run > (unsigned)(x1 + 1 - x))
                    return 0;
                x += (int)run;
                continue;
            }
            if (run > (unsigned)(x1 + 1 - x) || (c & 1 ? run : 1u) > end - p)
                return 0;
            for (i = 0; i < run; i++, x++) {
                unsigned value = b[p + (c & 1 ? i : 0)];
                if (x >= 0 && x < w && y >= 0 && y < h)
                    px[y * w + x] = cache.pal[value];
            }
            p += c & 1 ? run : 1;
        }
        if (!ended)
            return 0;
    }
    return 1;
}

static int prepare3(const char *dir, int wallset)
{
    uint32_t n = 0;
    const char *name = NULL;
    const uint8_t *b;
    char palette[80];
    const char *suffix;
    size_t stem;
    if (wallset <= 0 || !(b = am3_resource(dir, wallset, NULL, &n, &name)) || !name)
        return 0;
    suffix = strstr(name, " walls");
    if (!suffix || suffix[6] || (stem = (size_t)(suffix - name)) >= sizeof palette - 9)
        return 0;
    memcpy(palette, name, stem);
    memcpy(palette + stem, " palette", 9);
    cache.forest = stem == 6 && !strncmp(name, "Forest", 6);
    if (!palette3(dir, "Fixed palette", 0) || !palette3(dir, palette, 176))
        return 0;
    cache.pixels = (uint32_t *)calloc(WALL_W * WALL_H, sizeof *cache.pixels);
    if (!cache.pixels || !shape3(b, n, 8, cache.pixels, WALL_W, WALL_H) ||
        !shape3(b, n, 18, cache.background, BG_W, BG_H))
        return 0;
    cache.nsets = 1;
    cache.wall[1].px = cache.pixels;
    cache.wall[1].w = cache.wall[1].pitch = WALL_W;
    cache.wall[1].h = WALL_H;
    return 1;
}

static void finish_material(void)
{
    uint32_t i, count = 0;
    uint64_t r = 0, g = 0, b = 0;
    /* A narrow near-ground strip limits the baked perspective scale/brightness variation. Forest uses the
       approved source bounds (16,104)-(160,120); other sets use the same ground-only portion of their view. */
    cache.floor.px = cache.background + 104 * BG_W + 16;
    cache.floor.w = 144;
    cache.floor.h = 16;
    cache.floor.pitch = BG_W;
    for (i = 0; i < WALL_W * WALL_H; i++) {
        uint32_t c = cache.pixels[i];
        if (!(c >> 24))
            continue;
        r += c >> 16 & 255;
        g += c >> 8 & 255;
        b += c & 255;
        count++;
    }
    cache.cap = count ? 0xFF000000u | (uint32_t)(r / count) << 16 | (uint32_t)(g / count) << 8 |
                        (uint32_t)(b / count) : 0xFF343434u;
}

const AmMaterials *am_materials_get(const char *dir, const AmLevel *lv, int wallset3)
{
    if (!dir || !*dir || strlen(dir) >= sizeof cache.dir || !lv || lv->game < 1 || lv->game > 3)
        return NULL;
    if (cache.keyed && cache.game == lv->game && cache.level == lv->level && cache.sub == lv->sub &&
        cache.wallset3 == wallset3 && !strcmp(cache.dir, dir) &&
        !memcmp(cache.wallset, lv->wallset, sizeof cache.wallset) &&
        !memcmp(cache.palette, lv->palette, sizeof cache.palette))
        return cache.ok ? &cache : NULL;
    am_materials_reset();
    cache.keyed = 1;
    cache.game = lv->game;
    cache.level = lv->level;
    cache.sub = lv->sub;
    cache.wallset3 = wallset3;
    memcpy(cache.wallset, lv->wallset, sizeof cache.wallset);
    memcpy(cache.palette, lv->palette, sizeof cache.palette);
    snprintf(cache.dir, sizeof cache.dir, "%s", dir);
    cache.ok = lv->game == 3 ? prepare3(dir, wallset3) : prepare12(dir, lv);
    if (!cache.ok) {
        free(cache.pixels);
        cache.pixels = NULL;
        memset(cache.wall, 0, sizeof cache.wall);
        return NULL;
    }
    finish_material();
    return &cache;
}

const AmTexture *am_materials_wall(const AmMaterials *m, const AmLevel *lv, int raw_wall)
{
    int set;
    if (!m || !m->ok || !lv || raw_wall < 0 || raw_wall > 255 || lv->game != m->game)
        return NULL;
    set = lv->game == 3 ? 1 : lv->wvmp[raw_wall];
    return set > 0 && set <= m->nsets ? &m->wall[set] : NULL;
}

const AmTexture *am_materials_floor(const AmMaterials *m) { return m && m->ok ? &m->floor : NULL; }
int am_materials_forest(const AmMaterials *m) { return m && m->ok && m->forest; }
uint32_t am_materials_cap(const AmMaterials *m) { return m && m->ok ? m->cap : 0xFF343434u; }
