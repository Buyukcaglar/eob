/* SPDX-License-Identifier: GPL-3.0-or-later */
/* heap.c: Borland's far heap in the real-mode arena (docs/98-phase4.md section 4.1). Large model: malloc is
   farmalloc. A block is a whole number of paragraphs, its 4-byte header at seg:0000 and the caller's bytes at
   seg:0004, as Borland's; blocks are found first-fit from the bottom, freed blocks merge with free neighbours, and
   the heap grows at its top up to the end of conventional memory (A000h). The block list is kept by the host; the
   header bytes in the arena are Borland's for a block in use: its size in paragraphs, then the segment of the block
   below it (its own for the first). The games read past the ends of their blocks (EOB1's storeVcn copies 0FA00h
   bytes of page7Buf, a block of 0CB20h), and in EGA and CGA mode such bytes reach the screen as on the PC. */
#include <string.h>
#include "rtl.h"

typedef struct { uint16_t seg, paras, used; } Block;

#define MAX_BLOCKS 8192
static Block blocks[MAX_BLOCKS];
static int nblocks;
static uint16_t heap_base, heap_top, mem_top;

void rtl_heap_init(uint16_t base_seg, uint16_t top_seg)
{
    heap_base = heap_top = base_seg;
    mem_top = top_seg;
    nblocks = 0;
}

/* dt_mem_top: the heap ends at top (no block above it; at most A000h) */
int rtl_heap_set_top(uint16_t top)
{
    if (top < heap_top || top > 0xA000)
        return 0;
    mem_top = top;
    return 1;
}

static void mark(const Block *b)
{
    uint8_t *h = RTL_MEM + ((uint32_t)b->seg << 4);
    int i = (int)(b - blocks);
    uint16_t prev = i > 0 ? blocks[i - 1].seg : b->seg;
    h[0] = (uint8_t)b->paras;
    h[1] = (uint8_t)(b->paras >> 8);
    h[2] = (uint8_t)prev;
    h[3] = (uint8_t)(prev >> 8);
}

static void *data_of(const Block *b) { return RTL_MEM + ((uint32_t)b->seg << 4) + 4; }

static int find(void *p)
{
    uint32_t lin;
    int i;
    if (!rtl_in_arena(p))
        rtl_fatal("free of a pointer outside the far heap (%p)", p);
    lin = (uint32_t)((uint8_t *)p - RTL_MEM);
    /* Borland's farfree and farrealloc take the block from the pointer's segment and ignore its offset (EOB1's
       freeChargen frees memAlloc's pointers, one byte into their blocks): any address in the block's first
       paragraph is the block (the game's pointers are normalised) */
    for (i = 0; i < nblocks; i++)
        if ((uint32_t)blocks[i].seg == lin >> 4)
            return i;
    rtl_fatal("free of a pointer that is no heap block (%05x)", lin);
    return -1;
}

static void insert(int at, Block b)
{
    if (nblocks >= MAX_BLOCKS)
        rtl_fatal("far heap: too many blocks");
    memmove(blocks + at + 1, blocks + at, (size_t)(nblocks - at) * sizeof(Block));
    blocks[at] = b;
    nblocks++;
    if (at + 1 < nblocks)
        mark(&blocks[at + 1]);          /* its previous block changed */
}

static void erase(int at)
{
    memmove(blocks + at, blocks + at + 1, (size_t)(nblocks - at - 1) * sizeof(Block));
    nblocks--;
    if (at < nblocks)
        mark(&blocks[at]);
}

static uint32_t paras_for(uint32_t n)
{
    return (n + 4 + 15) >> 4;
}

static void *alloc_paras(uint32_t paras)
{
    int i;
    Block b;
    if (paras == 0 || paras > 0xFFFF)
        return NULL;
    for (i = 0; i < nblocks; i++) {
        if (blocks[i].used || blocks[i].paras < paras)
            continue;
        if (blocks[i].paras > paras) {
            b.seg = (uint16_t)(blocks[i].seg + paras);
            b.paras = (uint16_t)(blocks[i].paras - paras);
            b.used = 0;
            insert(i + 1, b);
            mark(&blocks[i + 1]);
            blocks[i].paras = (uint16_t)paras;
        }
        blocks[i].used = 1;
        mark(&blocks[i]);
        return data_of(&blocks[i]);
    }
    if ((uint32_t)heap_top + paras > mem_top)
        return NULL;
    b.seg = heap_top;
    b.paras = (uint16_t)paras;
    b.used = 1;
    insert(nblocks, b);
    heap_top = (uint16_t)(heap_top + paras);
    mark(&blocks[nblocks - 1]);
    return data_of(&blocks[nblocks - 1]);
}

static void release(int i)
{
    blocks[i].used = 0;
    if (i + 1 < nblocks && !blocks[i + 1].used) {
        blocks[i].paras = (uint16_t)(blocks[i].paras + blocks[i + 1].paras);
        erase(i + 1);
    }
    if (i > 0 && !blocks[i - 1].used) {
        blocks[i - 1].paras = (uint16_t)(blocks[i - 1].paras + blocks[i].paras);
        erase(i);
        i--;
    }
    if (i == nblocks - 1) {                 /* the top block goes back to DOS */
        heap_top = blocks[i].seg;
        erase(i);
        return;
    }
    mark(&blocks[i]);
}

void *bc_farmalloc(BU32 n)
{
    if (n == 0)
        return NULL;
    return alloc_paras(paras_for(n));
}

void *bc_malloc(BU16 n) { return bc_farmalloc(n); }

void *bc_farcalloc(BU32 n, BU32 size)
{
    uint32_t total = n * size;
    void *p = bc_farmalloc(total);
    if (p)
        memset(p, 0, total);
    return p;
}

void bc_farfree(void *p)
{
    if (p)
        release(find(p));
}

void bc_free(void *p) { bc_farfree(p); }

void *bc_farrealloc(void *p, BU32 n)
{
    int i;
    uint32_t want, have;
    void *q;
    if (!p)
        return bc_farmalloc(n);
    if (n == 0) {
        bc_farfree(p);
        return NULL;
    }
    i = find(p);
    want = paras_for(n);
    have = blocks[i].paras;
    if (want > 0xFFFF)
        return NULL;
    if (want <= have) {
        if (want < have) {
            Block b;
            b.seg = (uint16_t)(blocks[i].seg + want);
            b.paras = (uint16_t)(have - want);
            b.used = 1;
            blocks[i].paras = (uint16_t)want;
            mark(&blocks[i]);
            insert(i + 1, b);
            release(i + 1);
        }
        return p;
    }
    if (i == nblocks - 1 && (uint32_t)blocks[i].seg + want <= mem_top) {    /* the top block grows */
        heap_top = (uint16_t)(blocks[i].seg + want);
        blocks[i].paras = (uint16_t)want;
        mark(&blocks[i]);
        return p;
    }
    if (i + 1 < nblocks && !blocks[i + 1].used && have + blocks[i + 1].paras >= want) {
        uint32_t rest = have + blocks[i + 1].paras - want;
        erase(i + 1);
        blocks[i].paras = (uint16_t)want;
        mark(&blocks[i]);
        if (rest) {
            Block b;
            b.seg = (uint16_t)(blocks[i].seg + want);
            b.paras = (uint16_t)rest;
            b.used = 0;
            insert(i + 1, b);
            mark(&blocks[i + 1]);
        }
        return p;
    }
    q = alloc_paras(want);
    if (!q)
        return NULL;
    memmove(q, p, have * 16 - 4);
    release(find(p));
    return q;
}

void *bc_realloc(void *p, BU16 n) { return bc_farrealloc(p, n); }

BU32 bc_farcoreleft(void)
{
    return (BU32)(mem_top - heap_top) << 4;
}

B16 bc_farheapcheck(void)
{
    int i;
    uint16_t seg = heap_base;
    if (nblocks == 0)
        return 1;                       /* _HEAPEMPTY */
    for (i = 0; i < nblocks; i++) {
        if (blocks[i].seg != seg)
            return -1;
        seg = (uint16_t)(seg + blocks[i].paras);
    }
    return seg == heap_top ? 2 : -1;    /* _HEAPOK, _HEAPCORRUPT */
}

#pragma pack(push, 1)
typedef struct { void *ptr; BU32 size; B16 in_use; } HeapInfo;
#pragma pack(pop)

B16 bc_farheapwalk(HeapInfo *hi)
{
    int i = 0;
    if (nblocks == 0)
        return 1;                       /* _HEAPEMPTY */
    if (hi->ptr) {
        i = find(hi->ptr) + 1;
        if (i >= nblocks)
            return 5;                   /* _HEAPEND */
    }
    hi->ptr = data_of(&blocks[i]);
    hi->size = (BU32)blocks[i].paras << 4;
    hi->in_use = (B16)blocks[i].used;
    return 2;                           /* _HEAPOK */
}
