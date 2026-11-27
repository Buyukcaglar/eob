/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's DOS interface (dos.h), declared for host mode: see README.md. Every function here touches the PC
   (interrupts, ports, the speaker, the critical-error handler): the C that calls one is DT_PLATFORM. */
#ifndef DT_HOST_DOS_H
#define DT_HOST_DOS_H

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
void (*getvect(int intno))(void);
void setvect(int intno, void (*handler)(void));
void harderr(int (*handler)(int errval, int ax, int bp, int si));

/* The program's arguments, as main has them (Borland's start-up code keeps a copy here). */
extern int _argc;
extern char **_argv;
extern unsigned _psp;                              /* the program segment prefix's paragraph */
void hardresume(int axret);
void hardretn(int retn);
int inport(int port);
unsigned char inportb(int port);
void outport(int port, int value);
void outportb(int port, unsigned char value);
void delay(unsigned milliseconds);
void sound(unsigned frequency);
void nosound(void);

/* A far pointer's segment and offset, and a far pointer from them: real-mode addresses, which host mode has not.
   Borland's macros are _seg arithmetic; here they are the platform layer's functions (Phase 4), like dt.h's
   DT_FP. */
void *dt_mk_fp(unsigned seg, unsigned off);
unsigned dt_fp_seg(const void *p);
unsigned dt_fp_off(const void *p);
#define MK_FP(seg, ofs) dt_mk_fp((seg), (ofs))
#define FP_SEG(fp) dt_fp_seg(fp)
#define FP_OFF(fp) dt_fp_off(fp)

#endif
