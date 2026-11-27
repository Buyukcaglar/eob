/* SPDX-License-Identifier: GPL-3.0-or-later */
/* file.c: Borland's io.h over the platform's DOS files (docs/98-phase4.md section 4.3). The game opens every file
   O_BINARY; text mode (Borland's _fmode default) translates CR LF on read and write as Borland's _read and _write. Each
   DOS call the original's library makes is one sync event (rtl_dos_sync, through the PcApi file calls). */
#include <string.h>
#include "rtl.h"

#define O_RDONLY 1
#define O_WRONLY 2
#define O_RDWR 4
#define O_CREAT 0x0100
#define O_TRUNC 0x0200
#define O_EXCL 0x0400
#define O_APPEND 0x0800
#define O_TEXT 0x4000
#define O_BINARY 0x8000

#define MAX_FD 64
static uint16_t fd_flags[MAX_FD];       /* Borland's _openfd: the open flags, 0 when closed */
static uint8_t fd_eof[MAX_FD];

void rtl_files_init(void)
{
    memset(fd_flags, 0, sizeof fd_flags);
    memset(fd_eof, 0, sizeof fd_eof);
    fd_flags[0] = O_RDONLY | O_TEXT;
    fd_flags[1] = fd_flags[2] = O_WRONLY | O_TEXT;
    fd_flags[3] = fd_flags[4] = O_RDWR | O_BINARY;
}

void rtl_files_close_all(void)
{
    int h;
    for (h = 5; h < MAX_FD; h++)
        if (fd_flags[h]) {
            rtl_pc->close(h);
            fd_flags[h] = 0;
        }
}

static int valid(int h) { return h >= 0 && h < MAX_FD && fd_flags[h]; }

B16 bc_open(char *path, B16 access, ...)
{
    int h, mode;
    uint16_t a = (uint16_t)access;
    if (!(a & (O_TEXT | O_BINARY)))
        a |= O_TEXT;                    /* _fmode */
    mode = (a & O_RDWR) ? 2 : (a & O_WRONLY) ? 1 : 0;
    if (a & O_CREAT) {
        long size = rtl_pc->file_size(path);       /* _chmod(path, 0): DOS 4300h */
        rtl_dos_sync();
        if (size >= 0 && (a & O_EXCL))
            return -1;
        if (size < 0) {
            h = rtl_pc->create(path);
            if (h < 0)
                return -1;
            if (h >= MAX_FD) {
                rtl_pc->close(h);
                return -1;
            }
            fd_flags[h] = a;
            fd_eof[h] = 0;
            return (B16)h;
        }
    }
    h = rtl_pc->open(path, mode);
    if (h < 0)
        return -1;
    if (h >= MAX_FD) {
        rtl_pc->close(h);
        return -1;
    }
    if (a & O_TRUNC)
        rtl_pc->truncate(h);
    fd_flags[h] = a;
    fd_eof[h] = 0;
    return (B16)h;
}

B16 bc_creat(char *path, B16 amode)
{
    int h;
    (void)amode;
    h = rtl_pc->create(path);
    if (h < 0 || h >= MAX_FD)
        return -1;
    fd_flags[h] = O_RDWR | O_TEXT;
    fd_eof[h] = 0;
    return (B16)h;
}

B16 bc_close(B16 h)
{
    if (!valid(h))
        return -1;
    fd_flags[h] = 0;
    return rtl_pc->close(h) < 0 ? -1 : 0;
}

B16 bc_read(B16 h, void *buf, BU16 len)
{
    int32_t n;
    uint8_t *b = (uint8_t *)buf;
    if (!valid(h))
        return -1;
    if (len == 0 || len == 0xFFFF)
        return 0;
    n = rtl_pc->read(h, buf, len);
    if (n < 0)
        return -1;
    if ((fd_flags[h] & O_TEXT) && n > 0) {
        /* Borland's _read: CR dropped, ^Z ends the file (the position is left after the ^Z) */
        int32_t i, o = 0;
        for (i = 0; i < n; i++) {
            if (b[i] == 0x1A) {
                rtl_pc->seek(h, i - n, 1);
                fd_eof[h] = 1;
                break;
            }
            if (b[i] != '\r')
                b[o++] = b[i];
        }
        n = o;
    }
    return (B16)n;
}

B16 bc_write(B16 h, void *buf, BU16 len)
{
    int32_t n;
    if (!valid(h))
        return -1;
    if (fd_flags[h] & O_APPEND)
        rtl_pc->seek(h, 0, 2);
    if ((fd_flags[h] & O_TEXT) && len) {
        uint8_t tmp[512];
        const uint8_t *s = (const uint8_t *)buf;
        uint32_t i, k = 0, done = 0;
        for (i = 0; i < len; i++) {
            if (s[i] == '\n')
                tmp[k++] = '\r';
            tmp[k++] = s[i];
            if (k >= sizeof tmp - 2 || i == (uint32_t)len - 1) {
                n = rtl_pc->write(h, tmp, k);
                if (n < 0)
                    return -1;
                done += k;
                k = 0;
            }
        }
        return (B16)len;
    }
    n = rtl_pc->write(h, buf, len);
    return n < 0 ? -1 : (B16)n;
}

B32 bc_lseek(B16 h, B32 off, B16 whence)
{
    if (!valid(h))
        return -1;
    fd_eof[h] = 0;
    return rtl_pc->seek(h, off, whence);
}

B32 bc_tell(B16 h) { return bc_lseek(h, 0, 1); }

B32 bc_filelength(B16 h)
{
    int32_t cur, end;
    if (!valid(h))
        return -1;
    cur = rtl_pc->seek(h, 0, 1);
    end = rtl_pc->seek(h, 0, 2);
    rtl_pc->seek(h, cur, 0);
    return end;
}

B16 bc_eof(B16 h)
{
    int32_t cur, end;
    if (!valid(h))
        return -1;
    if (fd_eof[h])
        return 1;
    cur = rtl_pc->seek(h, 0, 1);
    end = rtl_pc->seek(h, 0, 2);
    rtl_pc->seek(h, cur, 0);
    return cur >= end;
}

B16 bc_chsize(B16 h, B32 size)
{
    int32_t cur, end;
    static const uint8_t zero[512];
    if (!valid(h))
        return -1;
    cur = rtl_pc->seek(h, 0, 1);
    end = rtl_pc->seek(h, 0, 2);
    if (size > end) {
        int32_t left = size - end;
        while (left > 0) {
            int32_t k = left > 512 ? 512 : left;
            rtl_pc->write(h, zero, (uint32_t)k);
            left -= k;
        }
    } else {
        rtl_pc->seek(h, size, 0);
        rtl_pc->truncate(h);
    }
    rtl_pc->seek(h, cur, 0);
    return 0;
}

B16 bc_setmode(B16 h, B16 mode)
{
    uint16_t old;
    if (!valid(h))
        return -1;
    old = fd_flags[h] & (O_TEXT | O_BINARY);
    fd_flags[h] = (uint16_t)((fd_flags[h] & ~(O_TEXT | O_BINARY)) | (mode & (O_TEXT | O_BINARY)));
    return (B16)old;
}

B16 bc_unlink(char *path) { return rtl_pc->unlink(path) < 0 ? -1 : 0; }
B16 bc_remove(char *path) { return bc_unlink(path); }
