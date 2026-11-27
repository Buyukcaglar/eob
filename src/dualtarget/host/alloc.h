/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's heap functions (alloc.h), declared for host mode: see README.md. The far heap is the one heap of the
   large model; malloc, free and realloc are the ISO ones (stdlib.h). */
#ifndef DT_HOST_ALLOC_H
#define DT_HOST_ALLOC_H
#include <stdlib.h>

#define _HEAPCORRUPT (-1)               /* heapcheck's and heapwalk's results, as Borland's alloc.h has them */
#define _HEAPEMPTY 1
#define _HEAPOK 2
#define _FREEENTRY 3
#define _USEDENTRY 4
#define _HEAPEND 5

struct farheapinfo {
    void *ptr;
    unsigned long size;
    int in_use;
};

unsigned long farcoreleft(void);
void farfree(void *block);
int farheapcheck(void);
int farheapwalk(struct farheapinfo *hi);
void *farmalloc(unsigned long nbytes);
void *farrealloc(void *oldblock, unsigned long nbytes);

#endif
