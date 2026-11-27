/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's directory and drive functions (dir.h), declared for host mode: see README.md. A drive is a number,
   0 for A:. */
#ifndef DT_HOST_DIR_H
#define DT_HOST_DIR_H

int getdisk(void);
int setdisk(int drive);
char *getcwd(char *buf, int buflen);            /* the current directory, with its drive */
int chdir(const char *path);

#endif
