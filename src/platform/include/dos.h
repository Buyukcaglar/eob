/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's dos.h for the native build (bcrtl.h): interrupts, ports and real-mode addresses go to the platform's
   PC (src/platform/pc/, docs/98-phase4.md section 4.3). */
#ifndef BC_DOS_H
#define BC_DOS_H
#include "bcrtl.h"

struct WORDREGS { unsigned int ax, bx, cx, dx, si, di, cflag, flags; };
struct BYTEREGS { unsigned char al, ah, bl, bh, cl, ch, dl, dh; };
union REGS { struct WORDREGS x; struct BYTEREGS h; };
struct SREGS { unsigned int es, cs, ss, ds; };

int int86(int intno, union REGS *in, union REGS *out);
int int86x(int intno, union REGS *in, union REGS *out, struct SREGS *seg);
int intdos(union REGS *in, union REGS *out);
int intdosx(union REGS *in, union REGS *out, struct SREGS *seg);
void geninterrupt(int intno);
void segread(struct SREGS *seg);
void disable(void);
void enable(void);
void (*getvect(int intno))();
void setvect(int intno, void (*handler)());
void harderr(int (*handler)(int errval, int ax, int bp, int si));
extern int _argc;
extern char **_argv;
extern unsigned _psp;
void hardresume(int axret);
void hardretn(int retn);
int inport(int port);
unsigned char inportb(int port);
void outport(int port, int value);
void outportb(int port, unsigned char value);
void delay(unsigned milliseconds);
void sound(unsigned frequency);
void nosound(void);

/* real-mode addresses: the arena (docs/98 section 4.1) */
void *dt_mk_fp(unsigned seg, unsigned off);
unsigned dt_fp_seg(void *p);
unsigned dt_fp_off(void *p);
#define MK_FP(seg, ofs) dt_mk_fp((seg), (ofs))
#define FP_SEG(fp) dt_fp_seg((void *)(fp))
#define FP_OFF(fp) dt_fp_off((void *)(fp))
#endif
