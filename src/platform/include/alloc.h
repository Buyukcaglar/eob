/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's alloc.h for the native build (bcrtl.h): the far heap is in the real-mode arena (docs/98 4.1). */
#ifndef BC_ALLOC_H
#define BC_ALLOC_H
#include <stdlib.h>
#define _HEAPCORRUPT (-1)
#define _HEAPEMPTY 1
#define _HEAPOK 2
#define _FREEENTRY 3
#define _USEDENTRY 4
#define _HEAPEND 5
#pragma pack(push, 1)
struct farheapinfo {
    void *ptr;
    unsigned long size;
    int in_use;
};
#pragma pack(pop)
unsigned long farcoreleft(void);
void farfree(void *block);
int farheapcheck(void);
int farheapwalk(struct farheapinfo *hi);
void *farmalloc(unsigned long nbytes);
void *farcalloc(unsigned long n, unsigned long size);
void *farrealloc(void *oldblock, unsigned long nbytes);
#endif
