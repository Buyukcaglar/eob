/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's low-level file functions (io.h), declared for host mode: see README.md. */
#ifndef DT_HOST_IO_H
#define DT_HOST_IO_H

#define SEEK_CUR 1                      /* lseek's fromwhere, as Borland's io.h defines them */
#define SEEK_END 2
#define SEEK_SET 0

int chsize(int handle, long size);
int close(int handle);
int creat(const char *path, int amode);
int eof(int handle);
long filelength(int handle);
long lseek(int handle, long offset, int fromwhere);
int open(const char *path, int access, ...);
int read(int handle, void *buf, unsigned len);
int setmode(int handle, int amode);
long tell(int handle);
int unlink(const char *path);
int write(int handle, void *buf, unsigned len);

#endif
