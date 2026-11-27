/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's process.h for the native build (bcrtl.h): exec returns to the host (docs/98 section 4.5). */
#ifndef BC_PROCESS_H
#define BC_PROCESS_H
#include "bcrtl.h"
#define P_WAIT 0
#define P_NOWAIT 1
#define P_OVERLAY 2
int execl(char *path, char *arg0, ...);
int spawnl(int mode, char *path, char *arg0, ...);
#endif
