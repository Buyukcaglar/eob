/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's sys/stat.h for the native build: the mode bits. */
#ifndef BC_SYS_STAT_H
#define BC_SYS_STAT_H
#define S_IFMT 0xF000
#define S_IFDIR 0x4000
#define S_IFCHR 0x2000
#define S_IFREG 0x8000
#define S_IREAD 0x0100
#define S_IWRITE 0x0080
#define S_IEXEC 0x0040
#endif
