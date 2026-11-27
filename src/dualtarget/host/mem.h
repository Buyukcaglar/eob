/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's mem.h, declared for host mode: see README.md. Its memory functions (memcpy, memset, memcmp, memchr,
   memmove) are the ISO ones of string.h; of Borland's own, the far movmem and setmem. */
#ifndef DT_HOST_MEM_H
#define DT_HOST_MEM_H
#include <string.h>

void _fmovmem(const void *src, void *dest, unsigned length);
void setmem(void *dest, unsigned length, char value);

#endif
