/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The AESOP VM's address space, resource file, dictionaries, thunks and objects (docs/99-phase5.md §4.3). */
#include "aesop.h"
#include "res16.h"

#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>

uint8_t *aesop_mem;
static uint32_t arena_top;                    /* bump pointer (offset) */

void (*aesop_fatal_hook)(const char *msg);

void aesop_fatal(const char *fmt, ...)
{
    char msg[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(msg, sizeof msg, fmt, ap);
    va_end(ap);
    fprintf(stderr, "aesop: %s\n", msg);
    fflush(stdout);
    if (aesop_fatal_hook)
        aesop_fatal_hook(msg);
    exit(3);
}

void *vm_ptr(VA va, uint32_t len)
{
    uint32_t off = va - AESOP_BASE;
    if (va < AESOP_BASE || off > AESOP_ARENA || len > AESOP_ARENA - off)
        aesop_fatal("access outside the arena: %08x (+%u)", va, len);
    return aesop_mem + off;
}

char *vm_str(VA va)
{
    char *s = (char *)vm_ptr(va, 1);
    uint32_t off = va - AESOP_BASE;
    if (!memchr(s, 0, AESOP_ARENA - off))
        aesop_fatal("unterminated string at %08x", va);
    return s;
}

/* ---- the allocator: blocks with an 8-byte header {u32 size, u32 used}; first fit over a free list kept in
   address order (host side), coalescing on free. ---------------------------------------------------------- */
typedef struct { uint32_t off, size; } Range;
static Range *freel;
static uint32_t nfree, capfree;
static uint32_t free_bytes;

static void free_insert(uint32_t off, uint32_t size)
{
    uint32_t i = 0;
    while (i < nfree && freel[i].off < off)
        i++;
    if (i > 0 && freel[i - 1].off + freel[i - 1].size == off) {
        freel[i - 1].size += size;
        if (i < nfree && freel[i - 1].off + freel[i - 1].size == freel[i].off) {
            freel[i - 1].size += freel[i].size;
            memmove(&freel[i], &freel[i + 1], (nfree - i - 1) * sizeof(Range));
            nfree--;
        }
        return;
    }
    if (i < nfree && off + size == freel[i].off) {
        freel[i].off = off;
        freel[i].size += size;
        return;
    }
    if (nfree == capfree) {
        capfree = capfree ? capfree * 2 : 256;
        freel = (Range *)realloc(freel, capfree * sizeof(Range));
    }
    memmove(&freel[i + 1], &freel[i], (nfree - i) * sizeof(Range));
    freel[i].off = off;
    freel[i].size = size;
    nfree++;
}

VA vm_alloc(uint32_t bytes)
{
    uint32_t need = ((bytes + 7) & ~7u) + 8, off = 0, i;
    if (!aesop_mem) {
        aesop_mem = (uint8_t *)calloc(1, AESOP_ARENA);
        if (!aesop_mem)
            aesop_fatal("out of host memory");
        arena_top = 16;                        /* AESOP_BASE itself is never a block */
    }
    for (i = 0; i < nfree; i++)
        if (freel[i].size >= need) {
            off = freel[i].off;
            if (freel[i].size - need >= 16) {
                freel[i].off += need;
                freel[i].size -= need;
            } else {
                need = freel[i].size;
                memmove(&freel[i], &freel[i + 1], (nfree - i - 1) * sizeof(Range));
                nfree--;
            }
            free_bytes -= need;
            break;
        }
    if (i == nfree) {
        if (AESOP_ARENA - arena_top < need)
            aesop_fatal("VM arena full (%u bytes requested)", bytes);
        off = arena_top;
        arena_top += need;
    }
    memset(aesop_mem + off, 0, need);
    *(uint32_t *)(aesop_mem + off) = need;
    *(uint32_t *)(aesop_mem + off + 4) = 1;
    return AESOP_BASE + off + 8;
}

void vm_free(VA va)
{
    uint32_t off = va - AESOP_BASE - 8, size;
    if (va < AESOP_BASE + 8 || off >= arena_top || *(uint32_t *)(aesop_mem + off + 4) != 1)
        aesop_fatal("bad free %08x", va);
    size = *(uint32_t *)(aesop_mem + off);
    *(uint32_t *)(aesop_mem + off + 4) = 0;
    free_bytes += size;
    free_insert(off, size);
}

typedef struct { HRES handle, thunk; } NameEntry;
static NameEntry *names;                       /* per ordinal: loaded handle (0 = not loaded), class thunk */
static uint32_t nres;

jmp_buf *aesop_exit_jmp;
int aesop_exit_code;
static void (*resets[32])(void);
static int nresets;

void aesop_exit(int code)
{
    aesop_exit_code = code;
    if (!aesop_exit_jmp)
        aesop_fatal("exit %d with no host to return to", code);
    longjmp(*aesop_exit_jmp, 1);
}

void aesop_on_reset(void (*fn)(void))
{
    int i;
    for (i = 0; i < nresets; i++)
        if (resets[i] == fn)
            return;
    if (nresets == 32)
        aesop_fatal("too many reset hooks");
    resets[nresets++] = fn;
}

void aesop_reset(void)
{
    uint32_t i;
    if (aesop_mem)
        memset(aesop_mem, 0, arena_top);
    arena_top = 16;
    nfree = 0;
    free_bytes = 0;
    for (i = 0; i < nres; i++) {
        names[i].handle = 0;
        names[i].thunk = HNONE;
    }
    for (i = 0; i < (uint32_t)nresets; i++)
        resets[i]();
}

uint32_t vm_free_bytes(void) { return AESOP_ARENA - arena_top + free_bytes; }

HRES h_alloc(uint32_t bytes)
{
    HRES h = vm_alloc(8);
    wr32(h, vm_alloc(bytes ? bytes : 1));
    wr32(h + 4, bytes);
    return h;
}

void h_free(HRES h)
{
    if (h == 0 || h == HNONE)
        return;
    vm_free(rd32(h));
    vm_free(h);
}

/* ---- the resource file ------------------------------------------------------------------------------------ */
static uint8_t *res;
static uint32_t res_len;
static uint32_t *res_index;                   /* entry header offset per ordinal, 0 if unused */

static uint32_t le32(const uint8_t *p) { return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }

/* ---- a retail AESOP/16 file (res16.c): converted copies that res_data serves in place of the file's bytes ---- */
static uint8_t **ov_data;                     /* per ordinal: the converted copy, or NULL */
static uint32_t *ov_size;
int res_retail16;                             /* the file was the retail AESOP/16 one (1 after res_open) */

static const uint8_t *file_data(uint32_t num, uint32_t *size);

static void override(uint32_t num, uint8_t *data, uint32_t size)
{
    if (num >= nres || !ov_data) {
        free(data);
        return;
    }
    free(ov_data[num]);
    ov_data[num] = data;
    ov_size[num] = size;
}

typedef struct { const char *name; int32_t num; } Find;

static int find_name(const char *tag, const char *def, void *ctx)
{
    Find *f = (Find *)ctx;
    if (strcmp(tag, f->name))
        return 0;
    f->num = ascnum(def);
    return 1;
}

static int32_t ordinal_of(const char *name)
{
    uint32_t size;
    const uint8_t *roed = file_data(0, &size);  /* ROED: name -> ordinal */
    Find f;
    f.name = name;
    f.num = -1;
    if (roed)
        res16_dict_each(roed, size, find_name, &f);
    return f.num;
}

static int ends_with(const char *s, const char *tail)
{
    size_t n = strlen(s), k = strlen(tail), i;
    if (n < k)
        return 0;
    for (i = 0; i < k; i++)
        if (toupper((unsigned char)s[n - k + i]) != tail[i])
            return 0;
    return 1;
}

/* RDEP's entries (name -> the source file): the .BMP/.SHP and .FNT ones in GIL's forms become VFX's */
static int convert_one(const char *tag, const char *def, void *ctx)
{
    int32_t num;
    uint32_t size, n;
    const uint8_t *d;
    uint8_t *out = NULL;
    int bitmap = ends_with(def, ".BMP") || ends_with(def, ".SHP"), font = ends_with(def, ".FNT");
    (void)ctx;
    if ((!bitmap && !font) || (num = ordinal_of(tag)) < 0 || !(d = file_data((uint32_t)num, &size)))
        return 0;
    if (bitmap && res16_is_gil_bitmap(d, size))
        out = res16_bitmap(d, size, &n);
    else if (font && res16_is_gil_font(d, size))
        out = res16_font(d, size, &n);
    if (out) {
        override((uint32_t)num, out, n);
        res_retail16 = 1;
    }
    return 0;
}

/* a class's code with single bytes changed (at[i]: old[i] -> now[i]), when every old byte is there */
static void patch_class(const char *name, const uint32_t *at, const uint8_t *old, const uint8_t *now, int k)
{
    int32_t num = ordinal_of(name);
    uint32_t size;
    const uint8_t *d;
    uint8_t *copy;
    int i;
    if (num < 0 || !(d = res_data((uint32_t)num, &size)))
        return;
    for (i = 0; i < k; i++)
        if (at[i] >= size || d[at[i]] != old[i])
            return;
    if (!(copy = (uint8_t *)malloc(size)))
        return;
    memcpy(copy, d, size);
    for (i = 0; i < k; i++)
        copy[at[i]] = now[i];
    override((uint32_t)num, copy, size);
}

static void retail16(void)
{
    /* DAESOP's change to "menu" (its 16-bit pointer test, LNGC 0xFF000000; BAND, made one AESOP/32 passes) */
    static const uint32_t menu_at[4] = {0x345, 0x346, 0x348, 0x349};
    static const uint8_t menu_old[4] = {0x00, 0x00, 0xFF, 0x0F}, menu_new[4] = {0xFF, 0xFF, 0x00, 0x1A};
    /* GOG's crack in "camp": NOT -> SETB after the manual word's string_compare (CALL 2; NOT; BRF 0x3D2A) */
    static const uint32_t camp_at[4] = {0x3D21, 0x3D22, 0x3D23, 0x3D24};
    static const uint8_t camp_old[4] = {0x21, 0x02, 0x06, 0x01}, camp_new[4] = {0x21, 0x02, 0x07, 0x01};
    uint32_t size;
    const uint8_t *rdep = file_data(2, &size);   /* RDEP: name -> the source file */
    if (!rdep || !(ov_data = (uint8_t **)calloc(nres, sizeof *ov_data)) ||
        !(ov_size = (uint32_t *)calloc(nres, sizeof *ov_size)))
        return;
    res16_dict_each(rdep, size, convert_one, NULL);
    if (!res_retail16)
        return;
    patch_class("menu", menu_at, menu_old, menu_new, 4);
    patch_class("camp", camp_at, camp_old, camp_new, 4);
}

/* The manual's word is not asked for (eob.ini disable_copy_protection): "camp"'s handler of message 313 (copy
   protection dialog, docs/10-aesop.md section 4.3) begins LSB 0; BRT; LSB 5; SETB; BRF 0x3C3C; END, and the dialog
   starts at 0x3C3C. The BRF becomes BRA 0x3C3B: always the handler's own early END. 1 when done. */
int res_no_copy_protection(void)
{
    static const uint32_t at[5] = {0x3C37, 0x3C38, 0x3C39, 0x3C3A, 0x3C3B};
    static const uint8_t old[5] = {0x07, 0x01, 0x3C, 0x3C, 0x56}, now[5] = {0x07, 0x02, 0x3B, 0x3C, 0x56};
    int32_t num = ordinal_of("camp");
    uint32_t size;
    const uint8_t *d;
    if (num < 0 || !ov_data || !ov_size)
        return 0;
    patch_class("camp", at, old, now, 5);
    d = res_data((uint32_t)num, &size);
    return d && size > at[4] && d[at[1]] == now[1] && d[at[2]] == now[2];
}

int res_open(const char *path)
{
    FILE *f = fopen(path, "rb");
    uint32_t next, cap = 0;
    if (!f)
        return -1;
    fseek(f, 0, SEEK_END);
    res_len = (uint32_t)ftell(f);
    fseek(f, 0, SEEK_SET);
    res = (uint8_t *)malloc(res_len);
    if (fread(res, 1, res_len, f) != res_len) {
        fclose(f);
        return -1;
    }
    fclose(f);
    if (res_len < 36)
        return -1;
    next = le32(res + 24);                    /* RF_file_hdr.FOB */
    while (next) {
        uint32_t i;
        if (next + 644 > res_len)
            return -1;
        if (nres + 128 > cap) {
            cap = cap ? cap * 2 : 1024;
            res_index = (uint32_t *)realloc(res_index, cap * sizeof(uint32_t));
        }
        for (i = 0; i < 128; i++)
            res_index[nres + i] = (res[next + 4 + i] & 1) ? 0 : le32(res + next + 132 + 4 * i);
        nres += 128;
        next = le32(res + next);
    }
    names = (NameEntry *)calloc(nres, sizeof(NameEntry));
    for (next = 0; next < nres; next++)
        names[next].thunk = HNONE;
    retail16();
    return 0;
}

uint32_t res_count(void) { return nres; }

const uint8_t *res_data(uint32_t num, uint32_t *size)
{
    if (ov_data && num < nres && ov_data[num]) {
        *size = ov_size[num];
        return ov_data[num];
    }
    return file_data(num, size);
}

static const uint8_t *file_data(uint32_t num, uint32_t *size)
{
    uint32_t off;
    if (num >= nres || !(off = res_index[num]) || off + 12 > res_len)
        return NULL;
    if (le32(res + off + 4) & 0x10000000u)    /* DA_PLACEHOLDER */
        return NULL;
    *size = le32(res + off + 8);
    if (off + 12 + *size > res_len)
        return NULL;
    return res + off + 12;
}

HRES res_handle(uint32_t num)
{
    const uint8_t *p;
    uint32_t size;
    if (num >= nres)
        return 0;
    if (names[num].handle)
        return names[num].handle;
    if (!(p = res_data(num, &size)))
        return 0;
    names[num].handle = h_alloc(size);
    memcpy(vm_ptr(h_addr(names[num].handle), size ? size : 1), p, size);
    return names[num].handle;
}

/* ---- dictionaries ----------------------------------------------------------------------------------------- */
const char *dict_lookup(VA dict, const char *key)
{
    uint32_t hsize = rd16(dict), sum = 0, len = 1, chain;
    const unsigned char *k = (const unsigned char *)key;
    VA p;
    if (!hsize)
        return NULL;
    for (; *k; k++, len++)
        sum += *k;
    chain = rd32(dict + 2 + 4 * (sum % hsize));
    if (!chain)
        return NULL;
    p = dict + chain;
    for (;;) {
        uint32_t tl = rd16(p);
        p += 2;
        if (!tl)
            return NULL;
        if (tl == len && !memcmp(vm_ptr(p, tl), key, tl))
            return (const char *)vm_ptr(p + tl + 2, 1);
        p += tl;
        p += 2 + rd16(p);
    }
}

void dict_first(DictIter *it, VA dict)
{
    uint32_t off = 2 + 4 * (uint32_t)rd16(dict);
    it->dict = dict;
    it->cur = rd16(dict + off) ? off : 0;
}

int dict_next(DictIter *it, const char **tag, const char **def)
{
    VA p;
    uint32_t len;
    if (!it->cur)
        return 0;
    p = it->dict + it->cur;
    len = rd16(p);
    p += 2;
    if (!len) {                                /* end of a chain: the next chain follows */
        len = rd16(p);
        p += 2;
        if (!len) {
            it->cur = 0;
            return 0;
        }
    }
    *tag = (const char *)vm_ptr(p, len);
    p += len;
    len = rd16(p);
    p += 2;
    *def = (const char *)vm_ptr(p, len ? len : 1);
    p += len;
    it->cur = p - it->dict;
    return 1;
}

int32_t ascnum(const char *s)
{
    int neg = 0, base = 10;
    int32_t total = 0;
    if (!s)
        return -1;
    while (isspace((unsigned char)*s))
        s++;
    if (*s == '-') {
        neg = 1;
        s++;
    } else if (*s == '+')
        s++;
    if (*s == '\'')
        return (int32_t)(signed char)s[1];
    if (s[0] == '0' && s[1] == 'x') {
        base = 16;
        s += 2;
    } else if (s[0] == '0' && s[1] == 'b') {
        base = 2;
        s += 2;
    }
    if (base == 10) {
        if (!isdigit((unsigned char)*s))
            return -1;
        total = (int32_t)strtol(s, NULL, 10);  /* atol: digits up to the first non-digit */
        return neg ? -total : total;
    }
    for (; *s; s++) {                          /* the runtime ignores the sign of hex and binary numbers */
        int c = toupper((unsigned char)*s), j;
        for (j = 0; j < base; j++)
            if (c == "0123456789ABCDEF"[j])
                break;
        if (j == base)
            return -1;
        total = total * base + j;
    }
    return total;
}

/* ---- thunks (the per-class link of a program and its ancestors) --------------------------------------------
   THDR {u16 MV_list, max_msg, SD_list, nprgs, isize, use_cnt}; MV {u16 msg, u32 handler, u16 SD_offset};
   SD {u32 SOP handle, u32 exports, u16 static_base, u16 extern_base}; then each class's extern list (code: u32,
   data: u16 instance offset), base class first. PRG_HDR {u16 static_size, u32 imports, u32 exports, u32 parent}. */
#define MAX_G 16

static HRES need_res(uint32_t num, const char *what)
{
    HRES h = res_handle(num);
    if (!h)
        aesop_fatal("%s %u not found", what, num);
    return h;
}

typedef struct { uint16_t msg; uint32_t handler; uint16_t sd; } MV;

static int mv_cmp(const void *a, const void *b)
{
    const MV *x = (const MV *)a, *y = (const MV *)b;
    if (x->msg != y->msg)
        return x->msg < y->msg ? -1 : 1;
    return x->sd > y->sd ? -1 : x->sd < y->sd;   /* derived class (higher SD offset) first */
}

/* a native's vector offset: 4 * its index in native_names, as GOG's CRFD (AESOP/32) gives them; the retail
   AESOP/16 CRFD lacks aprint and so numbers the later ones 4 lower. Names the table lacks: the CRFD's value. */
static int32_t native_vector(HRES crfd, const char *name)
{
    int i;
    for (i = 0; i < NUM_NATIVES; i++)
        if (!strcmp(native_names[i], name))
            return 4 * i;
    return ascnum(dict_lookup(h_addr(crfd), name));
}

static HRES construct_thunk(uint32_t object)
{
    HRES code[MAX_G], impt[MAX_G], expt[MAX_G];
    uint32_t exports[MAX_G];
    uint16_t s_S[MAX_G] = {0}, x_S[MAX_G] = {0}, sd_off[MAX_G];
    uint32_t depth = 0, cls = object, tsize = 12, xr_list = 12, i, nmv = 0;
    uint16_t mv_list = 12, sd_list = 12, max_msg = 0xFFFF, isize = 4;
    HRES crfd = need_res(RES_CRFD, "CRFD"), thunk;
    VA t;
    MV *mv;
    DictIter it;
    const char *tag, *def;

    while (cls != 0xFFFFFFFFu) {
        VA prg;
        if (depth == MAX_G)
            aesop_fatal("inheritance limit exceeded (class %u)", object);
        code[depth] = need_res(cls, "program");
        prg = h_addr(code[depth]);
        tsize += 12;
        xr_list += 12;
        exports[depth] = rd32(prg + 6);
        impt[depth] = need_res(rd32(prg + 2), "import dictionary");
        expt[depth] = need_res(exports[depth], "export dictionary");
        dict_first(&it, h_addr(expt[depth]));
        while (dict_next(&it, &tag, &def))
            if (tag[0] == 'M') {
                max_msg++;
                sd_list += 8;
                xr_list += 8;
                tsize += 8;
            }
        dict_first(&it, h_addr(impt[depth]));
        while (dict_next(&it, &tag, &def))
            switch (tag[0]) {
            case 'C': tsize += 4; x_S[depth] += 4; break;
            case 'B': case 'W': case 'L': tsize += 2; x_S[depth] += 2; break;
            }
        s_S[depth] += rd16(prg);
        isize += rd16(prg);
        cls = rd32(prg + 10);
        depth++;
        if (tsize > 65535)
            aesop_fatal("thunk too large (class %u)", object);
    }
    (void)mv_list;
    thunk = h_alloc(tsize);
    t = h_addr(thunk);
    wr16(t, 12);
    wr16(t + 2, max_msg);
    wr16(t + 4, sd_list);
    wr16(t + 6, depth);
    wr16(t + 8, isize);
    wr16(t + 10, 0);
    {
        int32_t d;
        uint32_t j = 0, k = 4, m = xr_list, n = sd_list;
        for (d = (int32_t)depth - 1; d >= 0; d--, j++) {
            VA sd = t + sd_list + 12 * j;
            wr32(sd, code[d]);
            wr32(sd + 4, exports[d]);
            wr16(sd + 8, k);
            wr16(sd + 10, m);
            sd_off[d] = (uint16_t)n;
            dict_first(&it, h_addr(impt[d]));
            while (dict_next(&it, &tag, &def)) {
                if (tag[0] == 'C') {
                    int32_t off = native_vector(crfd, tag + 2);
                    if (off < 0)
                        aesop_fatal("missing code resource '%s'", tag + 2);
                    wr32(t + m + (uint32_t)ascnum(def), AESOP_NATIVE_TAG | (uint32_t)(off & 0xFFFF));
                } else if (tag[0] == 'B' || tag[0] == 'W' || tag[0] == 'L') {
                    uint16_t target = (uint16_t)ascnum(def);
                    const char *comma = strchr(def, ',');
                    uint32_t xcls = (uint32_t)ascnum(comma ? comma + 1 : NULL);
                    uint32_t index = 4;
                    int found = 0;
                    while (xcls != 0xFFFFFFFFu) {
                        VA xprg = h_addr(need_res(xcls, "friend program"));
                        if (!found) {
                            int32_t o = ascnum(dict_lookup(h_addr(need_res(rd32(xprg + 6), "export dictionary")),
                                                           tag));
                            if ((uint16_t)o != 0xFFFF) {
                                if (xcls != (uint32_t)ascnum(comma + 1))   /* the runtime would not find it */
                                    fprintf(stderr, "aesop: '%s' resolved in an ancestor of its class\n", tag);
                                found = 1;
                                index += (uint16_t)o;
                            }
                        } else
                            index += rd16(xprg);
                        xcls = rd32(xprg + 10);
                    }
                    if (!found)
                        aesop_fatal("unresolved external reference '%s'", tag);
                    wr16(t + m + target, index);
                }
            }
            n += 12;
            m += x_S[d];
            k += s_S[d];
        }
    }
    for (i = 0; i < depth; i++) {
        dict_first(&it, h_addr(expt[i]));
        while (dict_next(&it, &tag, &def))
            if (tag[0] == 'M')
                nmv++;
    }
    mv = (MV *)malloc((nmv ? nmv : 1) * sizeof(MV));
    nmv = 0;
    for (i = 0; i < depth; i++) {
        dict_first(&it, h_addr(expt[i]));
        while (dict_next(&it, &tag, &def))
            if (tag[0] == 'M') {
                mv[nmv].msg = (uint16_t)ascnum(tag + 2);
                mv[nmv].handler = (uint32_t)ascnum(def);
                mv[nmv].sd = sd_off[i];
                nmv++;
            }
    }
    qsort(mv, nmv, sizeof(MV), mv_cmp);
    for (i = 0; i < nmv; i++) {
        wr16(t + 12 + 8 * i, mv[i].msg);
        wr32(t + 12 + 8 * i + 2, mv[i].handler);
        wr16(t + 12 + 8 * i + 6, mv[i].sd);
    }
    free(mv);
    return thunk;
}

HRES create_instance(uint32_t cls)
{
    HRES thunk, inst;
    VA t;
    if (cls >= nres)
        aesop_fatal("program object %u not found", cls);
    if (names[cls].thunk == HNONE)
        names[cls].thunk = construct_thunk(cls);
    thunk = names[cls].thunk;
    t = h_addr(thunk);
    wr16(t + 10, rd16(t + 10) + 1);
    inst = vm_alloc(12);                       /* {data VA, size, class}: the HD entry's `user` is the class */
    wr32(inst + 8, cls);
    {
        uint32_t isize = rd16(t + 8);
        VA d = vm_alloc(isize);
        wr32(inst, d);
        wr32(inst + 4, isize);
        wr32(d, thunk);
    }
    return inst;
}

static int hold;
static VA *held;
static int nheld, capheld;

static void free_later(VA a, int handle)
{
    if (!hold) {
        if (handle)
            h_free(a);
        else
            vm_free(a);
        return;
    }
    if (nheld + 1 > capheld) {
        capheld = capheld ? capheld * 2 : 64;
        held = (VA *)realloc(held, capheld * sizeof(VA));
    }
    held[nheld++] = handle ? a | 0x80000000u : a;
}

void vm_hold_frees(int on)
{
    int i;
    hold = on;
    if (on)
        return;
    for (i = 0; i < nheld; i++)
        if (held[i] & 0x80000000u)
            h_free(held[i] & 0x7FFFFFFFu);
        else
            vm_free(held[i]);
    nheld = 0;
}

void destroy_instance(HRES inst)
{
    HRES thunk = rd32(h_addr(inst));
    VA t = h_addr(thunk);
    uint32_t cls = rd32(inst + 8);
    wr16(t + 10, rd16(t + 10) - 1);
    if (!rd16(t + 10)) {
        uint32_t i;
        for (i = 0; i < nres; i++)
            if (names[i].thunk == thunk)
                names[i].thunk = HNONE;
        free_later(thunk, 1);
    }
    (void)cls;
    free_later(rd32(inst), 0);
    free_later(inst, 0);
}

/* ---- the object list -------------------------------------------------------------------------------------- */
HRES objlist[NUM_OBJECTS];

uint32_t obj_class(int32_t index)
{
    if (index < 0 || index >= NUM_OBJECTS || objlist[index] == HNONE)
        return 0xFFFFFFFFu;
    return rd32(objlist[index] + 8);
}

int32_t obj_create(uint32_t cls, int32_t index, int program)
{
    if (!program || index == -1) {
        int32_t lo = program ? NUM_ENTITIES : 0, hi = program ? NUM_OBJECTS : NUM_ENTITIES, i;
        for (i = lo; i < hi; i++)
            if (objlist[i] == HNONE)
                break;
        index = i == hi ? -1 : i;
    }
    if (index != -1) {
        objlist[index] = create_instance(cls);
        rt_execute((uint32_t)index, MSG_CREATE, 0xFFFFFFFFu);
    }
    return index;
}

extern void (*release_owned_windows)(int32_t index);

uint32_t obj_destroy(int32_t index)
{
    uint32_t rtn = rt_execute((uint32_t)index, MSG_DESTROY, 0xFFFFFFFFu);
    ev_cancel_entity(index);
    if (release_owned_windows)
        release_owned_windows(index);
    destroy_instance(objlist[index]);
    objlist[index] = HNONE;
    return rtn;
}
