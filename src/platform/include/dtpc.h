/* SPDX-License-Identifier: GPL-3.0-or-later */
/* dtpc.h: the platform's services for derived/port/ that the PC offers through instructions the C cannot write
   (docs/98-phase4.md section 4.4, derived/port/README.md). Borland's types, like the rest of this directory. */
#ifndef DTPC_H
#define DTPC_H
#include "bcrtl.h"

/* INT 33h function 0Ch: the mouse driver calls fn with the registers it loads (AX the event mask, BX the buttons,
   CX/DX the position, SI/DI the motion) for the events of mask; fn 0 removes it. */
typedef void (*DtMouseHandler)(int ax, int bx, int cx, int dx, int si, int di);
void dt_mouse_handler(int mask, DtMouseHandler fn);

/* The program loads the driver overlay file path (DOS 4B03h): the platform checks that the file exists and is the
   original's (its size in bytes, or -1 when it cannot be read). */
long dt_overlay_size(char *path);

/* The EGA's planes (docs/9c-phase8.md section 4.3). An EGA driver's C stores and loads the bytes of video memory
   (segments A000h-AFFFh) as the CPU did, on the plain memory the oracle has there (its EGA modes keep RAM: the
   game's state and the oracle's frame hashes see those bytes); besides, it tells the platform of each access, so
   the PC keeps the four planes the card would (the map mask, the latches, the write modes, the bit mask: what the
   window shows). dt_vmem_load: a load (it loads the latches), given the plain byte; it returns the value the
   program reads: the plain byte where the oracle's runs are compared (the checks, the replays), the card's (the
   read map's plane, or the colour compare) when played, where a driver reading the screen back (getPixel) needs the
   picture the card holds. dt_vmem_store: after the byte is stored. */
/* The far heap's top (the end of the program's memory, A000h at the start): it moves to seg when no block is above
   it; 1 when moved (EOB1's Tandy pages: derived/port/eob1/intro/seg05.c). */
int dt_mem_top(unsigned seg);

unsigned char dt_vmem_load(unsigned seg, unsigned off, unsigned char plain);
void dt_vmem_store(unsigned seg, unsigned off, unsigned char value);
#define DT_VGET(seg, off) dt_vmem_load((seg), (off), ((unsigned char FAR *)MK_FP((seg), 0))[(unsigned)(off)])
#define DT_VPUT(seg, off, v) do { unsigned char dt_v_ = (unsigned char)(v); \
        ((unsigned char FAR *)MK_FP((seg), 0))[(unsigned)(off)] = dt_v_; dt_vmem_store((seg), (off), dt_v_); } while (0)

#endif
