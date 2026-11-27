/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's process functions (process.h), declared for host mode: see README.md. */
#ifndef DT_HOST_PROCESS_H
#define DT_HOST_PROCESS_H

#define P_WAIT 0
#define P_NOWAIT 1
#define P_OVERLAY 2

int execl(char *path, char *arg0, ...);
int spawnl(int mode, char *path, char *arg0, ...);

#endif
