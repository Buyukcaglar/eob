/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The runtime's files (RTSYSTEM) and object persistence (RTOBJECT's save_range / restore_range,
   docs/10-aesop.md §11), re-implemented from the runtime's observed behaviour (docs/10-aesop.md §1.1).

   Binary range files: byte 0x1A, then per object index of the range a packed CDESC {u16 index; u32 class (ROED
   ordinal, 0xFFFFFFFF: empty); u16 size} and `size` bytes of the instance's statics. Restoring makes each index
   hold an instance of the recorded class (created and sent `create` if needed), copies the statics and sends
   `restore`. The text form (written only in the runtime's diagnostic mode) is not supported. */
#include "aesop.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

char aesop_file_root[260] = ".";
void (*aesop_on_file)(const char *name, int wrote);

/* A DOS name relative to the game's directory, as a host path. */
static void host_path(const char *name, char *out, size_t n)
{
    size_t i, k;
    if (name[0] && name[1] == ':')
        name += 2;
    k = (size_t)snprintf(out, n, "%s/", aesop_file_root);
    for (i = 0; name[i] && k + 1 < n; i++, k++)
        out[k] = name[i] == '\\' ? '/' : name[i];
    out[k] = 0;
}

FILE *aesop_fopen(const char *name, const char *mode)
{
    char p[600];
    host_path(name, p, sizeof p);
    return fopen(p, mode);
}

int aesop_delete_file(const char *name)
{
    char p[600];
    host_path(name, p, sizeof p);
    return remove(p) == 0 ? 1 : 0;
}

/* 1: copied; 0: no source; -1: the copy failed */
int aesop_copy_file(const char *src, const char *dst)
{
    FILE *a = aesop_fopen(src, "rb"), *b;
    char buf[4096];
    size_t n;
    int ok = 1;
    if (!a)
        return 0;
    b = aesop_fopen(dst, "wb");
    if (!b) {
        fclose(a);
        return -1;
    }
    while ((n = fread(buf, 1, sizeof buf, a)) > 0)
        if (fwrite(buf, 1, n, b) != n) {
            ok = -1;
            break;
        }
    fclose(a);
    if (fclose(b))
        ok = -1;
    return ok;
}

/* the file's DOS date and time (date << 16 | time), 0 if absent */
uint32_t aesop_file_time(const char *name)
{
    char p[600];
    struct stat st;
    struct tm *t;
    time_t m;
    host_path(name, p, sizeof p);
    if (stat(p, &st))
        return 0;
    m = st.st_mtime;
    t = localtime(&m);
    if (!t)
        return 1;
    return (uint32_t)((t->tm_year - 80) << 9 | (t->tm_mon + 1) << 5 | t->tm_mday) << 16 |
           (uint32_t)(t->tm_hour << 11 | t->tm_min << 5 | t->tm_sec / 2);
}

/* TF_readln: a line without its CR/LF, at most max-1 characters (the rest skipped); empty lines are skipped.
   0 at the end of the file. */
int aesop_readln(FILE *f, char *buf, int max)
{
    for (;;) {
        int n = 0, c;
        for (;;) {
            if (n == max - 1) {
                do
                    c = fgetc(f);
                while (c != '\n' && c != EOF);
                break;
            }
            c = fgetc(f);
            if (c == EOF) {
                buf[n] = 0;
                return 0;
            }
            if (c == '\n')
                break;
            if (c == '\r')
                continue;
            buf[n++] = (char)c;
        }
        buf[n] = 0;
        if (n)
            return 1;
    }
}

int aesop_save_range(const char *name, int text, int32_t first, int32_t last)
{
    FILE *f;
    int32_t i;
    int ok = 1;
    if (text)
        aesop_fatal("save_range: text save files are not supported (%s)", name);
    f = aesop_fopen(name, "wb");
    if (!f)
        return 0;
    fputc(0x1A, f);
    for (i = first; i <= last; i++) {
        uint8_t cd[8];
        HRES h = objlist[i];
        uint32_t cls = 0xFFFFFFFFu, size = 0;
        if (h != HNONE) {
            cls = rd32(h + 8);
            size = (rd32(h + 4) - 4) & 0xFFFF;
        }
        cd[0] = (uint8_t)i; cd[1] = (uint8_t)(i >> 8);
        cd[2] = (uint8_t)cls; cd[3] = (uint8_t)(cls >> 8); cd[4] = (uint8_t)(cls >> 16); cd[5] = (uint8_t)(cls >> 24);
        cd[6] = (uint8_t)size; cd[7] = (uint8_t)(size >> 8);
        if (fwrite(cd, 1, 8, f) != 8) {
            ok = 0;
            break;
        }
        if (size && fwrite(vm_ptr(h_addr(h) + 4, size), 1, size, f) != size) {
            ok = 0;
            break;
        }
    }
    if (fclose(f))
        ok = 0;
    if (ok && aesop_on_file)
        aesop_on_file(name, 1);
    return ok;
}

void aesop_restore_range(const char *name, int32_t first, int32_t last, int restore)
{
    FILE *f = aesop_fopen(name, "rb");
    int32_t i;
    if (!f)
        aesop_fatal("Couldn't restore %s", name);
    if (aesop_on_file)
        aesop_on_file(name, 0);
    if (fgetc(f) != 0x1A)
        aesop_fatal("restore_range: text save files are not supported (%s)", name);
    for (i = first; (uint32_t)i <= (uint32_t)last; i++) {
        uint8_t cd[8];
        uint32_t cls, size;
        HRES cur = objlist[i];
        if (fread(cd, 1, 8, f) != 8 || (int32_t)(cd[0] | cd[1] << 8) != i)
            aesop_fatal("Bad object index %d in %s", i, name);
        cls = cd[2] | cd[3] << 8 | cd[4] << 16 | (uint32_t)cd[5] << 24;
        size = cd[6] | cd[7] << 8;
        if (cls == 0xFFFFFFFFu) {
            if (cur != HNONE)
                obj_destroy(i);
            continue;
        }
        if (cur != HNONE) {
            if (rd32(cur + 8) != cls)
                obj_destroy(i);
            else {
                ev_cancel_entity(i);
                if (release_owned_windows)
                    release_owned_windows(i);
            }
        }
        if (objlist[i] == HNONE) {
            objlist[i] = create_instance(cls);
            rt_execute((uint32_t)i, MSG_CREATE, 0xFFFFFFFFu);
        }
        if (size) {
            HRES h = objlist[i];
            if (size + 4 > rd32(h + 4))
                aesop_fatal("restore_range: object %d's statics (%u bytes) overflow its instance", i, size);
            if (fread(vm_ptr(h_addr(h) + 4, size), 1, size, f) != size)
                aesop_fatal("restore_range: %s is truncated", name);
        }
        if (restore)
            rt_execute((uint32_t)i, MSG_RESTORE, 0xFFFFFFFFu);
    }
    fclose(f);
}
