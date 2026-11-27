/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's bios.h for the native build (bcrtl.h): the platform's BIOS. */
#ifndef BC_BIOS_H
#define BC_BIOS_H
#include "bcrtl.h"
int biosequip(void);
int bioskey(int cmd);
int biosmemory(void);
long biostime(int cmd, long newtime);
#endif
