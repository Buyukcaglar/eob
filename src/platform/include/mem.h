/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's mem.h for the native build (bcrtl.h). */
#ifndef BC_MEM_H
#define BC_MEM_H
#include <string.h>
void movmem(void *src, void *dest, unsigned length);
void setmem(void *dest, unsigned length, char value);
#endif
