/* SPDX-License-Identifier: GPL-3.0-or-later */
/* wwfile.c: the automap's reader of the game's own files (EOB1/EOB2, docs/20-eob1-eob2-westwood-engine.md section
   5): a file by name, loose in the game's directory or inside EOB1's EOBDATA1-6.PAK ([u32 offset][name\0]...
   index), and Westwood's CPS container (u16 size-2, u16 method: 0 raw, 4 LCW; u32 unpacked size; u16 palette
   size), unpacked with LCW (format80). Read-only; the files are the user's. */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "wwfile.h"

static uint8_t *read_all(const char *path, uint32_t *size)
{
    FILE *f = fopen(path, "rb");
    long n;
    uint8_t *b;
    if (!f)
        return NULL;
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    b = (uint8_t *)malloc(n > 0 ? (size_t)n : 1);
    if (b && fread(b, 1, (size_t)n, f) != (size_t)n) {
        free(b);
        b = NULL;
    }
    fclose(f);
    if (b)
        *size = (uint32_t)n;
    return b;
}

/* path/name, trying the name as given, then upper and lower case */
static uint8_t *read_cased(const char *dir, const char *name, uint32_t *size)
{
    char path[1100], v[64];
    size_t i, n = strlen(name);
    uint8_t *b;
    int k;
    if (n >= sizeof v)
        return NULL;
    for (k = 0; k < 3; k++) {
        for (i = 0; i <= n; i++)
            v[i] = k == 1 ? (char)toupper((unsigned char)name[i]) : k == 2 ? (char)tolower((unsigned char)name[i])
                                                                           : name[i];
        snprintf(path, sizeof path, "%s/%s", dir, v);
        if ((b = read_all(path, size)) != NULL)
            return b;
    }
    return NULL;
}

static uint32_t rd32(const uint8_t *p) { return p[0] | p[1] << 8 | (uint32_t)p[2] << 16 | (uint32_t)p[3] << 24; }
static uint16_t rd16(const uint8_t *p) { return (uint16_t)(p[0] | p[1] << 8); }

/* The bounded material path leaves the general-purpose analysis reader below unchanged. */
static FILE *open_cased(const char *dir, const char *name)
{
    char path[1100], v[64];
    size_t i, n = strlen(name);
    int k;
    if (n >= sizeof v || strlen(dir) + n + 2 > sizeof path)
        return NULL;
    for (k = 0; k < 3; k++) {
        FILE *f;
        for (i = 0; i <= n; i++)
            v[i] = k == 1 ? (char)toupper((unsigned char)name[i]) :
                   k == 2 ? (char)tolower((unsigned char)name[i]) : name[i];
        snprintf(path, sizeof path, "%s/%s", dir, v);
        if ((f = fopen(path, "rb")) != NULL)
            return f;
    }
    return NULL;
}

static uint8_t *read_member(FILE *f, uint32_t offset, uint32_t len, uint32_t *size, uint32_t limit)
{
    uint8_t *b;
    if (len > limit || offset > 0x7FFFFFFFu || fseek(f, (long)offset, SEEK_SET))
        return NULL;
    b = (uint8_t *)malloc(len ? len : 1);
    if (b && fread(b, 1, len, f) != len) {
        free(b);
        b = NULL;
    }
    if (b)
        *size = len;
    return b;
}

uint8_t *ww_read_limit(const char *dir, const char *name, uint32_t *size, uint32_t limit)
{
    FILE *f;
    uint8_t *b;
    int k;
    if (!dir || !name || !size)
        return NULL;
    *size = 0;
    if ((f = open_cased(dir, name)) != NULL) {
        long len;
        b = NULL;
        if (!fseek(f, 0, SEEK_END) && (len = ftell(f)) >= 0 && (uint64_t)len <= limit)
            b = read_member(f, 0, (uint32_t)len, size, limit);
        fclose(f);
        return b;
    }
    for (k = 1; k <= 6; k++) {
        char pak[16];
        long length;
        uint32_t total, first = 0, entries;
        snprintf(pak, sizeof pak, "EOBDATA%d.PAK", k);
        if (!(f = open_cased(dir, pak)))
            continue;
        if (fseek(f, 0, SEEK_END) || (length = ftell(f)) < 4 || (uint64_t)length > 0x7FFFFFFFu ||
            fseek(f, 0, SEEK_SET)) {
            fclose(f);
            continue;
        }
        total = (uint32_t)length;
        for (entries = 0; entries < 4096; entries++) {
            uint8_t word[4];
            uint32_t off, next;
            char member[64];
            size_t len = 0;
            int c = 0, match;
            long pos;
            if (fread(word, 1, 4, f) != 4)
                break;
            off = rd32(word);
            if (!first)
                first = off;
            pos = ftell(f);
            if (!off || off >= total || first > total || off < first || pos < 0 || (uint32_t)pos >= first)
                break;
            while (len + 1 < sizeof member && (uint32_t)pos < first) {
                c = fgetc(f);
                pos++;
                if (c <= 0)
                    break;
                member[len++] = (char)c;
            }
            if (c != 0 || !len || (uint32_t)pos > first || first - (uint32_t)pos < 4)
                break;
            member[len] = 0;
#ifdef _WIN32
            match = !_stricmp(member, name);
#else
            match = !strcasecmp(member, name);
#endif
            if (!match)
                continue;                           /* next record begins with its offset */
            if (fread(word, 1, 4, f) != 4)
                break;
            next = rd32(word);
            if (!next)
                next = total;
            if (next < off || next > total)
                break;
            b = read_member(f, off, next - off, size, limit);
            fclose(f);
            return b;
        }
        fclose(f);
    }
    return NULL;
}

uint8_t *ww_read(const char *dir, const char *name, uint32_t *size)
{
    uint8_t *b = read_cased(dir, name, size);
    int k;
    if (b)
        return b;
    for (k = 1; k <= 6; k++) {          /* EOB1's archives */
        char pak[16];
        uint32_t psize, pos = 0, first = 0;
        uint8_t *p;
        snprintf(pak, sizeof pak, "EOBDATA%d.PAK", k);
        if (!(p = read_cased(dir, pak, &psize)))
            continue;
        while (pos + 4 <= psize) {
            uint32_t off = rd32(p + pos), next;
            const char *nm;
            size_t len;
            pos += 4;
            if (!first)
                first = off;
            if (!off || off >= psize || pos >= first)
                break;
            nm = (const char *)p + pos;
            len = strnlen(nm, psize - pos);
            pos += (uint32_t)len + 1;
            if (!len)
                break;
            next = pos + 4 <= first && rd32(p + pos) && rd32(p + pos) <= psize ? rd32(p + pos) : psize;
#ifdef _WIN32
            if (!_stricmp(nm, name)) {
#else
            if (!strcasecmp(nm, name)) {
#endif
                b = (uint8_t *)malloc(next > off ? next - off : 1);
                if (b) {
                    memcpy(b, p + off, next - off);
                    *size = next - off;
                }
                free(p);
                return b;
            }
        }
        free(p);
    }
    return NULL;
}

/* LCW (Westwood's format80): absolute copies from the output, relative copies, literals, fills */
static uint32_t lcw(const uint8_t *s, uint32_t slen, uint8_t *d, uint32_t dlen)
{
    uint32_t i = 0, o = 0;
    while (o < dlen && i < slen) {
        uint8_t c = s[i++];
        uint32_t n, p;
        if (c == 0x80)
            break;
        if (!(c & 0x80)) {                  /* 0cccpppp p: copy c+3 from o - p */
            if (i >= slen)
                break;
            n = (c >> 4) + 3u;
            p = ((c & 0x0Fu) << 8) | s[i++];
            if (p > o)
                break;
            p = o - p;
        } else if (!(c & 0x40)) {           /* 10cccccc: c literal bytes */
            n = c & 0x3Fu;
            if (n > slen - i)
                n = slen - i;
            if (n > dlen - o)
                n = dlen - o;
            memcpy(d + o, s + i, n);
            i += n;
            o += n;
            continue;
        } else if (c == 0xFE) {             /* fill */
            if (i + 3 > slen)
                break;
            n = rd16(s + i);
            if (n > dlen - o)
                n = dlen - o;
            memset(d + o, s[i + 2], n);
            i += 3;
            o += n;
            continue;
        } else if (c == 0xFF) {             /* long absolute copy */
            if (i + 4 > slen)
                break;
            n = rd16(s + i);
            p = rd16(s + i + 2);
            i += 4;
        } else {                            /* 11cccccc pppp: copy c+3 from p */
            if (i + 2 > slen)
                break;
            n = (c & 0x3Fu) + 3u;
            p = rd16(s + i);
            i += 2;
        }
        while (n-- && o < dlen) {
            if (p >= o)
                return o;
            d[o++] = d[p++];
        }
    }
    return o;
}

uint8_t *ww_cps(const uint8_t *b, uint32_t size, uint32_t *out_size)
{
    uint32_t usize, pal;
    uint16_t method;
    uint8_t *d;
    if (size < 10)
        return NULL;
    method = rd16(b + 2);
    usize = rd32(b + 4);
    pal = rd16(b + 8);
    if (usize > (16u << 20) || 10 + pal > size || !(d = (uint8_t *)calloc(usize ? usize : 1, 1)))
        return NULL;
    if (method == 4)
        lcw(b + 10 + pal, size - 10 - pal, d, usize);
    else
        memcpy(d, b + 10 + pal, usize < size - 10 - pal ? usize : size - 10 - pal);
    *out_size = usize;
    return d;
}
