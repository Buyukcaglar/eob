/* SPDX-License-Identifier: GPL-3.0-or-later */
/* dos.c: the PC's DOS as the oracle's (tools/oracle/dos.py, docs/93-hle.md section 5): files on the read-only game
   directory under a writable overlay (saves and temporary files go to the overlay, deleted names hide the game's),
   case-insensitive names, a file's bytes held in memory while it is open and written back when it is closed; the
   INT 21h functions the programs call; the DOS clock from the power-on time and the virtual time. */
#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#ifdef _WIN32
#include <direct.h>
#include <io.h>
#define mkdir_one(p) _mkdir(p)
#else
#include <dirent.h>
#include <unistd.h>
#define mkdir_one(p) mkdir((p), 0777)
#endif
#include "pc.h"

#define MAX_HANDLES 64
#define MAX_DELETED 64
#define E_FUNC 1
#define E_NOFILE 2
#define E_HANDLES 4
#define E_ACCESS 5
#define E_HANDLE 6
#define E_NOMORE 0x12

typedef struct {
    char name[96];              /* the normalised DOS name: upper case, backslashes, no drive */
    uint8_t *data;
    uint32_t size, cap, pos;
    int writable, dirty, refs;
    int written;                /* written to the host since it was opened (pc_on_file at its close) */
} VFile;

void (*pc_on_file)(const char *name, int wrote);
void (*pc_on_open)(const char *name, uint8_t **data, uint32_t *size);

static PcConfig cfg;
static VFile *handles[MAX_HANDLES];
static char deleted[MAX_DELETED][96];
static int ndeleted;
static uint16_t last_error;

/* ---- names ---------------------------------------------------------------------------------------------- */
static void norm(const char *path, char *out, size_t cap)
{
    size_t n = 0;
    const char *p = path;
    if (p[0] && p[1] == ':')
        p += 2;
    while (*p == '\\' || *p == '/')
        p++;
    for (; *p && n + 1 < cap; p++) {
        char c = *p == '/' ? '\\' : *p;
        if (c == '.' && (p[1] == '\\' || p[1] == '/' || !p[1]) && (n == 0 || out[n - 1] == '\\')) {
            if (p[1])
                p++;
            continue;
        }
        out[n++] = (char)toupper((unsigned char)c);
    }
    out[n] = 0;
}

static int is_deleted(const char *name)
{
    int i;
    for (i = 0; i < ndeleted; i++)
        if (!strcmp(deleted[i], name))
            return 1;
    return 0;
}

static void dos_undelete(const char *name)
{
    int i;
    for (i = 0; i < ndeleted; i++)
        if (!strcmp(deleted[i], name)) {
            memmove(deleted[i], deleted[ndeleted - 1], sizeof deleted[0]);
            ndeleted--;
            return;
        }
}

/* the host path of the DOS name below base, matched without case; 0 when it is not there */
static int real_path(const char *base, const char *name, char *out, size_t cap)
{
#ifdef _WIN32
    struct _stat st;
    snprintf(out, cap, "%s\\%s", base, name);
    return _stat(out, &st) == 0;
#else
    char cur[1024], part[96];
    const char *p = name;
    snprintf(cur, sizeof cur, "%s", base);
    while (*p) {
        size_t k = 0;
        DIR *d;
        struct dirent *e;
        int found = 0;
        while (*p && *p != '\\' && k + 1 < sizeof part)
            part[k++] = *p++;
        part[k] = 0;
        if (*p == '\\')
            p++;
        d = opendir(cur);
        if (!d)
            return 0;
        while ((e = readdir(d)) != NULL) {
            const char *a = e->d_name, *b = part;
            while (*a && *b && toupper((unsigned char)*a) == *b) {
                a++;
                b++;
            }
            if (!*a && !*b) {
                size_t l = strlen(cur);
                snprintf(cur + l, sizeof cur - l, "/%s", e->d_name);
                found = 1;
                break;
            }
        }
        closedir(d);
        if (!found)
            return 0;
    }
    snprintf(out, cap, "%s", cur);
    return 1;
#endif
}

/* the host file of a DOS name: the overlay's, else the game's; 0 when missing or deleted */
static int find_file(const char *name, char *out, size_t cap)
{
    struct stat st;
    if (is_deleted(name))
        return 0;
    if (cfg.savedir && real_path(cfg.savedir, name, out, cap) && stat(out, &st) == 0 && !(st.st_mode & S_IFDIR))
        return 1;
    if (real_path(cfg.gamedir, name, out, cap) && stat(out, &st) == 0 && !(st.st_mode & S_IFDIR))
        return 1;
    return 0;
}

static uint8_t *read_host(const char *path, uint32_t *size)
{
    FILE *f = fopen(path, "rb");
    long n;
    uint8_t *b;
    if (!f)
        return NULL;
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

static void flush(VFile *v)
{
    char path[1024];
    FILE *f;
    char *p;
    if (!v->dirty || !cfg.savedir)
        return;
    snprintf(path, sizeof path, "%s/%s", cfg.savedir, v->name);
    for (p = path + strlen(cfg.savedir) + 1; *p; p++)
        if (*p == '\\') {
            *p = 0;
            mkdir_one(path);
            *p = '/';
        }
    f = fopen(path, "wb");
    if (!f)
        pc_fatal("cannot write %s", path);
    fwrite(v->data, 1, v->size, f);
    fclose(f);
    v->dirty = 0;
    v->written = 1;
    dos_undelete(v->name);
}

static int new_handle(VFile *v)
{
    int h;
    for (h = 5; h < MAX_HANDLES; h++)
        if (!handles[h]) {
            handles[h] = v;
            return h;
        }
    return -E_HANDLES;
}

static VFile *vfile(const char *name, uint8_t *data, uint32_t size, int writable)
{
    VFile *v = (VFile *)calloc(1, sizeof *v);
    snprintf(v->name, sizeof v->name, "%s", name);
    v->data = data;
    v->size = v->cap = size;
    v->writable = writable;
    v->refs = 1;
    return v;
}

/* ---- the PcApi's file calls ------------------------------------------------------------------------------- */
int dos_open(const char *path, int mode)
{
    char name[96], host[1024];
    uint8_t *data;
    uint32_t size;
    int h;
    norm(path, name, sizeof name);
    if (!find_file(name, host, sizeof host) || (data = read_host(host, &size)) == NULL) {
        pc_log("open %s: not found", name);
        last_error = E_NOFILE;
        return -E_NOFILE;
    }
    if (pc_on_open)
        pc_on_open(name, &data, &size);
    h = new_handle(vfile(name, data, size, mode != 0));
    pc_log("open %s mode %d -> %d (%u bytes)", name, mode, h, size);
    if (h >= 0 && pc_on_file)
        pc_on_file(name, 0);
    return h;
}

int dos_create(const char *path)
{
    char name[96];
    VFile *v;
    int h;
    norm(path, name, sizeof name);
    v = vfile(name, (uint8_t *)malloc(1), 0, 1);
    v->dirty = 1;
    h = new_handle(v);
    if (h < 0)
        return h;
    flush(v);
    pc_log("create %s -> %d", name, h);
    return h;
}

static VFile *get(int h)
{
    if (h < 0 || h >= MAX_HANDLES || !handles[h]) {
        last_error = E_HANDLE;
        return NULL;
    }
    return handles[h];
}

int32_t dos_read(int h, void *buf, uint32_t n)
{
    VFile *v;
    uint32_t k;
    if (h >= 0 && h <= 4)
        return 0;
    if ((v = get(h)) == NULL)
        return -E_HANDLE;
    k = v->pos < v->size ? v->size - v->pos : 0;
    if (k > n)
        k = n;
    memcpy(buf, v->data + v->pos, k);
    v->pos += k;
    return (int32_t)k;
}

int32_t dos_write(int h, const void *buf, uint32_t n)
{
    VFile *v;
    if (h == 1 || h == 2) {
        bios_write_text((const char *)buf, n);
        return (int32_t)n;
    }
    if (h >= 0 && h <= 4)
        return (int32_t)n;
    if ((v = get(h)) == NULL)
        return -E_HANDLE;
    if (!v->writable) {
        last_error = E_ACCESS;
        return -E_ACCESS;
    }
    if (n == 0) {
        v->size = v->pos;               /* a write of nothing ends the file here */
        v->dirty = 1;
        return 0;
    }
    if (v->pos + n > v->cap) {
        uint32_t cap = (v->pos + n) * 2;
        v->data = (uint8_t *)realloc(v->data, cap);
        v->cap = cap;
    }
    if (v->pos > v->size)
        memset(v->data + v->size, 0, v->pos - v->size);
    memcpy(v->data + v->pos, buf, n);
    v->pos += n;
    if (v->pos > v->size)
        v->size = v->pos;
    v->dirty = 1;
    return (int32_t)n;
}

int32_t dos_seek(int h, int32_t off, int whence)
{
    VFile *v;
    int64_t base, p;
    if (h >= 0 && h <= 4)
        return 0;
    if ((v = get(h)) == NULL)
        return -E_HANDLE;
    base = whence == 0 ? 0 : whence == 1 ? (int64_t)v->pos : whence == 2 ? (int64_t)v->size : -1;
    if (base < 0)
        return -E_FUNC;
    p = base + off;
    v->pos = p < 0 ? 0 : (uint32_t)p;
    return (int32_t)v->pos;
}

int dos_truncate(int h)
{
    return dos_write(h, "", 0) < 0 ? -1 : 0;
}

int dos_close(int h)
{
    VFile *v;
    if (h >= 0 && h <= 4)
        return 0;
    if ((v = get(h)) == NULL)
        return -E_HANDLE;
    handles[h] = NULL;
    if (--v->refs <= 0) {
        flush(v);
        if (v->written && pc_on_file)
            pc_on_file(v->name, 1);
        free(v->data);
        free(v);
    }
    return 0;
}

void dos_close_all(void)
{
    int h;
    for (h = 5; h < MAX_HANDLES; h++)
        if (handles[h])
            dos_close(h);
}

int dos_unlink(const char *path)
{
    char name[96], host[1024];
    norm(path, name, sizeof name);
    if (!find_file(name, host, sizeof host)) {
        last_error = E_NOFILE;
        return -E_NOFILE;
    }
    if (cfg.savedir && real_path(cfg.savedir, name, host, sizeof host))
        remove(host);
    if (real_path(cfg.gamedir, name, host, sizeof host) && ndeleted < MAX_DELETED)
        snprintf(deleted[ndeleted++], sizeof deleted[0], "%s", name);
    return 0;
}

long dos_file_size(const char *path)
{
    char name[96], host[1024];
    struct stat st;
    int h;
    norm(path, name, sizeof name);
    for (h = 5; h < MAX_HANDLES; h++)
        if (handles[h] && !strcmp(handles[h]->name, name))
            return (long)handles[h]->size;
    if (!find_file(name, host, sizeof host) || stat(host, &st) != 0)
        return -1;
    return (long)st.st_size;
}

/* ---- the clock ------------------------------------------------------------------------------------------- */
static int days_in_month(int y, int mo)
{
    static const int d[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    return d[mo - 1] + (mo == 2 && y % 4 == 0 && (y % 100 != 0 || y % 400 == 0));
}

uint32_t dos_time(int which)
{
    uint64_t cs = pc_now() * 100 / PIT_HZ;                  /* hundredths since power-on */
    uint64_t t = ((uint64_t)cfg.hour * 3600 + cfg.minute * 60 + cfg.second) * 100 + cs;
    int y = cfg.year, mo = cfg.month, d = cfg.day;
    uint64_t days = t / 8640000;
    t %= 8640000;
    while (days--) {
        if (++d > days_in_month(y, mo)) {
            d = 1;
            if (++mo > 12) {
                mo = 1;
                y++;
            }
        }
    }
    if (which == 0)
        return ((uint32_t)y << 16) | ((uint32_t)mo << 8) | (uint32_t)d;
    return ((uint32_t)(t / 360000) << 24) | ((uint32_t)(t / 6000 % 60) << 16) | ((uint32_t)(t / 100 % 60) << 8) |
           (uint32_t)(t % 100);
}

static int weekday(int y, int mo, int d)
{
    static const int t[12] = {0, 3, 2, 5, 0, 3, 5, 1, 4, 6, 2, 4};
    if (mo < 3)
        y--;
    return (y + y / 4 - y / 100 + y / 400 + t[mo - 1] + d) % 7;
}

/* ---- INT 21h -------------------------------------------------------------------------------------------- */
static uint8_t *mem_at(PcRegs *r, uint16_t seg, uint16_t off)
{
    if (r->ptr)
        return (uint8_t *)r->ptr;
    return pc_mem() + (((uint32_t)seg << 4) + off) % PC_MEM_SIZE;
}

static void ok(PcRegs *r) { r->cflag = 0; }

static void err(PcRegs *r, uint16_t code)
{
    last_error = code;
    r->ax = code;
    r->cflag = 1;
}

static uint8_t console_in(int wait)
{
    uint16_t k;
    while ((k = bios_get_key(1)) == 0) {
        if (!wait)
            return 0;
        pc_wait_event();
    }
    return (uint8_t)k;
}

static char dta_name[96];
static int find_index;
static uint16_t dta_seg = 0x0800, dta_off = 0x80;

int dos_int21(PcRegs *r)
{
    uint8_t ah = r->ax >> 8, al = (uint8_t)r->ax;
    switch (ah) {
    case 0x02: bios_tty((uint8_t)r->dx); return 1;
    case 0x06:
        if ((r->dx & 0xFF) != 0xFF)
            bios_tty((uint8_t)r->dx);
        else {
            uint16_t k = bios_get_key(1);
            if (k)
                r->flags &= (uint16_t)~0x40;
            else {
                r->flags |= 0x40;
                pc_wait_event();
            }
            r->ax = (uint16_t)((r->ax & 0xFF00) | (k & 0xFF));
        }
        return 1;
    case 0x07: case 0x08: case 0x01:
        r->ax = (uint16_t)((r->ax & 0xFF00) | console_in(1));
        if (ah == 1)
            bios_tty((uint8_t)r->ax);
        return 1;
    case 0x09: {
        const uint8_t *s = mem_at(r, r->ds, r->dx);
        size_t n = 0;
        while (n < 4096 && s[n] != '$')
            n++;
        bios_write_text((const char *)s, n);
        return 1;
    }
    case 0x0B:
        r->ax = (uint16_t)((r->ax & 0xFF00) | (bios_get_key(0) ? 0xFF : 0));
        if (!(r->ax & 0xFF))
            pc_wait_event();
        return 1;
    case 0x0C:
        while (bios_get_key(1))
            ;
        if (al == 1 || al == 6 || al == 7 || al == 8 || al == 0x0A) {
            r->ax = (uint16_t)(al << 8 | (r->ax & 0xFF));
            return dos_int21(r);
        }
        return 1;
    case 0x0E: r->ax = (uint16_t)((r->ax & 0xFF00) | 26); return 1;
    case 0x19: r->ax = (uint16_t)((r->ax & 0xFF00) | 2); return 1;
    case 0x1A: dta_seg = r->ds; dta_off = r->dx; return 1;
    case 0x2A: {
        uint32_t d = dos_time(0);
        int y = (int)(d >> 16), mo = (d >> 8) & 0xFF, dd = d & 0xFF;
        r->cx = (uint16_t)y;
        r->dx = (uint16_t)((mo << 8) | dd);
        r->ax = (uint16_t)((r->ax & 0xFF00) | weekday(y, mo, dd));
        return 1;
    }
    case 0x2B: case 0x2D: r->ax &= 0xFF00; return 1;
    case 0x2C: {
        uint32_t t = dos_time(1);
        r->cx = (uint16_t)(t >> 16);
        r->dx = (uint16_t)t;
        return 1;
    }
    case 0x2F: r->es = dta_seg; r->bx = dta_off; return 1;
    case 0x30: r->ax = 0x0005; r->bx = 0; r->cx = 0; return 1;
    case 0x33:
        if (al == 0)
            r->dx &= 0xFF00;
        else if (al == 5)
            r->dx = (uint16_t)((r->dx & 0xFF00) | 3);
        else if (al == 6) {
            r->bx = 0x0005;
            r->dx = 0;
        }
        return 1;
    case 0x36: r->ax = 64; r->bx = 0x7FFF; r->cx = 512; r->dx = 0xFFFF; return 1;
    case 0x3B: ok(r); return 1;
    case 0x3C: case 0x3D: {
        const char *name = (const char *)mem_at(r, r->ds, r->dx);
        int h = ah == 0x3C ? dos_create(name) : dos_open(name, al & 3);
        if (h < 0)
            err(r, (uint16_t)-h);
        else {
            r->ax = (uint16_t)h;
            ok(r);
        }
        return 1;
    }
    case 0x3E:
        if (dos_close(r->bx) < 0)
            err(r, E_HANDLE);
        else
            ok(r);
        return 1;
    case 0x3F: case 0x40: {
        uint8_t *b = mem_at(r, r->ds, r->dx);
        int32_t n = ah == 0x3F ? dos_read(r->bx, b, r->cx) : dos_write(r->bx, b, r->cx);
        if (n < 0)
            err(r, (uint16_t)-n);
        else {
            r->ax = (uint16_t)n;
            ok(r);
        }
        return 1;
    }
    case 0x41:
        if (dos_unlink((const char *)mem_at(r, r->ds, r->dx)) < 0)
            err(r, E_NOFILE);
        else
            ok(r);
        return 1;
    case 0x42: {
        int32_t p = dos_seek(r->bx, (int32_t)(((uint32_t)r->cx << 16) | r->dx), al);
        if (p < 0)
            err(r, (uint16_t)-p);
        else {
            r->ax = (uint16_t)p;
            r->dx = (uint16_t)((uint32_t)p >> 16);
            ok(r);
        }
        return 1;
    }
    case 0x43:
        if (dos_file_size((const char *)mem_at(r, r->ds, r->dx)) < 0)
            err(r, E_NOFILE);
        else {
            if (al == 0)
                r->cx = 0x20;
            ok(r);
        }
        return 1;
    case 0x44:
        if (al == 0) {
            if (r->bx <= 4)
                r->dx = r->bx == 3 ? 0x80C0 : r->bx == 4 ? 0xA0C0 : 0x80D3;
            else if (r->bx < MAX_HANDLES && handles[r->bx])
                r->dx = 0x0002;
            else {
                err(r, E_HANDLE);
                return 1;
            }
            r->ax = r->dx;
        } else if (al == 6 || al == 7)
            r->ax = (uint16_t)((r->ax & 0xFF00) | 0xFF);
        else if (al == 8)
            r->ax = 1;
        else if (al == 9)
            r->dx = 0;
        else if (al == 0x0E)
            r->ax &= 0xFF00;
        else if (al != 1) {
            err(r, E_FUNC);
            return 1;
        }
        ok(r);
        return 1;
    case 0x47:
        mem_at(r, r->ds, r->si)[0] = 0;
        r->ax = 0x0100;
        ok(r);
        return 1;
    case 0x4C: case 0x00:
        pc_fatal("the program ended through INT 21h function %02Xh", ah);
        return 1;
    case 0x4E: case 0x4F: {
        /* find first/next: a single name, no wildcards beyond an exact match of files (the games list saves) */
        uint8_t *dta = pc_mem() + ((uint32_t)dta_seg << 4) + dta_off;
        char host[1024];
        struct stat st;
        if (ah == 0x4E) {
            norm((const char *)mem_at(r, r->ds, r->dx), dta_name, sizeof dta_name);
            find_index = 0;
        } else
            find_index++;
        if (strchr(dta_name, '*') || strchr(dta_name, '?'))
            pc_fatal("find first with a wildcard (%s): not supported", dta_name);
        if (find_index > 0 || !find_file(dta_name, host, sizeof host) || stat(host, &st) != 0) {
            err(r, ah == 0x4E ? E_NOFILE : E_NOMORE);
            return 1;
        }
        memset(dta, 0, 43);
        dta[0x15] = 0x20;
        dta[0x16] = 0x00; dta[0x17] = 0x60; dta[0x18] = 0x21; dta[0x19] = 0x16;
        dta[0x1A] = (uint8_t)st.st_size; dta[0x1B] = (uint8_t)(st.st_size >> 8);
        dta[0x1C] = (uint8_t)(st.st_size >> 16); dta[0x1D] = (uint8_t)(st.st_size >> 24);
        {
            const char *base = strrchr(dta_name, '\\');
            snprintf((char *)dta + 0x1E, 13, "%s", base ? base + 1 : dta_name);
        }
        ok(r);
        return 1;
    }
    case 0x54: r->ax &= 0xFF00; return 1;
    case 0x57:
        if (al == 0) {
            r->cx = 0x6000;
            r->dx = 0x1621;
        }
        ok(r);
        return 1;
    case 0x59: r->ax = last_error; r->bx = 0x0101; r->cx = (uint16_t)((r->cx & 0xFF) | 0x100); return 1;
    default:
        err(r, E_FUNC);
        return 0;
    }
}

void dos_init(const PcConfig *c)
{
    cfg = *c;
    memset(handles, 0, sizeof handles);
    ndeleted = 0;
}
