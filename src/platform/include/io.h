/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's io.h for the native build (bcrtl.h): files through the platform's DOS. */
#ifndef BC_IO_H
#define BC_IO_H
#include "bcrtl.h"
#define SEEK_CUR 1
#define SEEK_END 2
#define SEEK_SET 0
int chsize(int handle, long size);
int close(int handle);
int creat(char *path, int amode);
int eof(int handle);
long filelength(int handle);
long lseek(int handle, long offset, int fromwhere);
int open(char *path, int access, ...);
int read(int handle, void *buf, unsigned len);
int setmode(int handle, int amode);
long tell(int handle);
int unlink(char *path);
int write(int handle, void *buf, unsigned len);
#endif
