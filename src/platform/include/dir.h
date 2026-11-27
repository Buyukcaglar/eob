/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's dir.h for the native build (bcrtl.h). */
#ifndef BC_DIR_H
#define BC_DIR_H
#include "bcrtl.h"
int getdisk(void);
int setdisk(int drive);
char *getcwd(char *buf, int buflen);
int chdir(char *path);
#endif
