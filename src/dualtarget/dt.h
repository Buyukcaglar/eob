/* SPDX-License-Identifier: GPL-3.0-or-later */
/* dt.h: the dual-target layer of the game's C (docs/97-phase3.md section 4 and WP15).

   Under Borland's compilers (__TURBOC__: Turbo C++ 1.00, Borland C++ 2.0 and 3.1) the C in derived/dec/ is the
   matching source of the original programs. There this header defines types and macros only and changes no byte
   of the objects; the hash gate (tools/build/build.py --dec) proves it for every program.

   Elsewhere (host mode, DT_HOST: clang, gcc, MSVC) the same names become portable C, and the declarations of
   Borland's run-time library come from src/dualtarget/host/. Phase 4 builds host mode against the platform layer
   (src/platform/). tools/dec/lint.py --host checks that every C file compiles in host mode (Z5).

   Rules for the C (lint.py checks them):
   * no Borland keyword outside this header: far, near, huge, asm, __emit__, interrupt, pseudo-registers (_AX ...),
     _seg, _cs/_ds/_es/_ss, pascal, cdecl; write FAR, NEAR, HUGE and the DT_ macros below instead;
   * a function that uses the PC directly (interrupts, ports, BIOS calls, memory at fixed addresses, far pointers
     built from numbers) is marked DT_PLATFORM: those functions are Phase 4's list of what to replace;
   * a construct that is there only to match the original's bytes carries a comment starting "match:", so that a
     reader does not "fix" it. */
#ifndef DT_H
#define DT_H

#ifdef __TURBOC__
#define DT_BORLAND 1
#else
#define DT_HOST 1
#endif

/* The native build (docs/98-phase4.md) defines DT_PORT: host mode, compiled through tools/port/lower16.py, which
   rewrites this header's and the game's int and long to types of Borland's widths and gives every expression
   Borland's 16-bit result. The Borland run-time library's names become the platform's bc_ functions (bcrtl.h), and
   records are byte-packed as under Borland (-a-). */
#ifdef DT_PORT
#include "bcrtl.h"
#pragma pack(1)
void dt_sync(void);             /* a sync event (docs/98 section 4.6) */
/* an access to a variable of S (lower16 --sync): the variable, the bytes accessed, 1 read 2 write 3 both 0 other */
void dt_sync_at(const void *var, const void *p, __SIZE_TYPE__ size, signed char kind);
#endif

/* Fixed-width integers. Under Borland int is 16 bits and long 32, so s16 is int and the code is the same. In the
   native build the same typedefs are rewritten to short and int (lower16). */
#if defined(DT_BORLAND) || defined(DT_PORT)
typedef signed char s8;
typedef unsigned char u8;
typedef int s16;
typedef unsigned int u16;
typedef long s32;
typedef unsigned long u32;
#else
#include <stdint.h>
typedef int8_t s8;
typedef uint8_t u8;
typedef int16_t s16;
typedef uint16_t u16;
typedef int32_t s32;
typedef uint32_t u32;
#endif

/* Pointer sizes: Borland's keywords, nothing in host mode (one flat address space). */
#ifdef DT_BORLAND
#define FAR far
#define NEAR near
#define HUGE huge
#else
#define FAR
#define NEAR
#define HUGE
#endif

/* DT_PTRVAL: an integer that holds a far pointer, stepped as a number (the original adds to its offset): unsigned
   long under Borland, an integer of the host's pointer width in host mode. */
#ifdef DT_BORLAND
#define DT_PTRVAL unsigned long
#else
#define DT_PTRVAL __UINTPTR_TYPE__
#endif

/* DT_FP(type, seg, off): a pointer to a type at the real-mode address seg:off (the BIOS data area, the ROM,
   video memory). Host mode asks the platform layer for the memory it emulates there (dt_fp, Phase 4). */
#ifdef DT_BORLAND
#define DT_FP(type, seg, off) ((type far *)(((unsigned long)(seg) << 16) | (unsigned)(off)))
#else
void *dt_fp(unsigned seg, unsigned off);
#define DT_FP(type, seg, off) ((type *)dt_fp((seg), (off)))
#endif

/* DT_SIZE(type, n): fails to compile unless sizeof(type) is n, the size of the original's record (the record types
   of derived/dec/<game>/include/types.h, WP9). A typedef: no code, no data. Under Borland only, where structs are
   byte-packed (-a-) and pointers are the 16-bit machine's; in host mode alignment and pointers are the host's, and
   Phase 4 converts the records that files hold. The failing length is 0: Turbo C++ 1.00 rejects an array of no
   elements but takes one of -1 without a word. */
#ifdef DT_BORLAND
#define DT_SIZE(type, n) typedef char dt_size_##type[sizeof(type) == (n) ? 1 : 0]
#else
#define DT_SIZE(type, n) typedef char dt_size_##type[1]
#endif

/* DT_RECORDS_OUT(type, p, n), DT_RECORDS_IN(type, src, n), DT_RECORDS_SIZE(type, n, size): n records of a type with
   pointer fields (EoBCharacter) as a save file holds them (docs/98-phase4.md section 4.7). Under Borland the
   records in memory are the file's: p, src and size themselves. In the native build the pointers are the host's,
   so DT_RECORDS_OUT gives a copy in the original's layout (each pointer as its real-mode seg:off), DT_RECORDS_IN a
   copy of the file's records in the host's layout, and DT_RECORDS_SIZE the host's size of the n records. */
#ifdef DT_PORT
void *dt_records(const char *type, void *p, int n, int out);
#define DT_RECORDS_OUT(type, p, n) dt_records(#type, (p), (n), 1)
#define DT_RECORDS_IN(type, src, n) dt_records(#type, (src), (n), 0)
#define DT_RECORDS_SIZE(type, n, size) ((unsigned)(sizeof(type) * (n)))
#else
#define DT_RECORDS_OUT(type, p, n) (p)
#define DT_RECORDS_IN(type, src, n) (src)
#define DT_RECORDS_SIZE(type, n, size) (size)
#endif

/* DT_RUN_ON(a, n, b, i): a[i] where the original's index runs past a's n elements into the array b that follows it
   in DGROUP (freeChargen frees 67 entries of faceShapes[50], the rest being magicShapes). Under Borland it is a[i]
   itself; in host mode the variables have no such order, so an index past a's end reads b. */
#ifdef DT_BORLAND
#define DT_RUN_ON(a, n, b, i) ((a)[i])
#else
#define DT_RUN_ON(a, n, b, i) ((i) < (n) ? (a)[i] : (b)[(i) - (n)])
#endif

/* DT_POOL(s, next): the string literal s where the original reads past its end into the literals that follow it in
   the module's pool (CHGEN's saveParty writes 20 bytes from "CHARGEN": "CHARGEN\0..\0aesop.exe"). Under Borland
   it is s itself; in host mode the literals have no such order, so s is given with them, next being the pool's
   bytes after s's NUL. */
#ifdef DT_BORLAND
#define DT_POOL(s, next) s
#else
#define DT_POOL(s, next) s "\0" next
#endif

/* DT_TOUCH(p): *p = *p, a byte read and written back, which the original keeps (loadVcnData, EOB2 ovl07). Under
   Borland it is that statement. The C compiler of the native build drops it, but with p null the original writes
   the interrupt vector table at 0:0, which is a sync event (docs/98-phase4.md section 4.6), so in host mode a null p
   is that event and any other p nothing. */
#ifdef DT_BORLAND
#define DT_TOUCH(p) (*(p) = *(p))
#else
void dt_touch(const void *p);
#define DT_TOUCH(p) dt_touch((const void *)(p))
#endif

/* DT_FARPAIR(a, b): a far pointer the original passes on as two ints (EOB1's copyPage: the CGA driver's colour
   map, which callers give as one u8 FAR *). Under Borland the two int parameters a and b, the same code; in host mode
   one pointer a, as wide as the host's (the two ints would cut it). DT_FARPAIR_PASS(a, b) passes it on. */
#ifdef DT_BORLAND
#define DT_FARPAIR(a, b) int a, int b
#define DT_FARPAIR_PASS(a, b) a, b
#else
#define DT_FARPAIR(a, b) void *a
#define DT_FARPAIR_PASS(a, b) a
#endif

/* DT_READ0(p): *p, where the original reads through p even when it is null and does not use the value then
   (modifyStat, EOB1 ovl01, EOB2 ovl02 and EOB3 CHGEN ovl01: the percent of strength, null for the other stats).
   Under Borland it is that read, of the interrupt vector table at 0:0 when p is null (a read, no sync event); in
   host mode a null p reads 0 instead of faulting. */
#ifdef DT_BORLAND
#define DT_READ0(p) (*(p))
#else
#define DT_READ0(p) ((p) ? *(p) : 0)
#endif

/* DT_SWITCH_CWD(e) { case ...: }: switch (e), e an int, with a cwd (99h) once e's value is in AX: the high word of a
   long that nothing uses, which the original's compiler left before a switch on a char (decodeImage) and Turbo
   C++ 1.00 drops for any form of the C tried (residue, docs/97-phase3.md WP10, mechanism (b):
   docs/data/phase3_residue.tsv). The macro is a statement and the head of the switch, so it stands only where a
   statement may. Under Borland the module includes <dos.h>; host mode is the plain switch. A use carries a 'match:'
   comment. */
#ifdef DT_BORLAND
#define DT_SWITCH_CWD(e) _AX = (e); __emit__(0x99); switch (_AX)
#else
#define DT_SWITCH_CWD(e) switch (e)
#endif

/* DT_SET_VIA_AX(lv, e): the statement lv = e, written through _AX. The code is the same (mov ax, e; mov lv, ax),
   but Turbo C++ 1.00's tail merging does not take it for a copy of a plain lv = e before a jump to the same label,
   which the original kept twice (processButtonList, EOB.EXE seg18: residue, mechanism (b),
   docs/data/phase3_residue.tsv). Host mode is the plain assignment. A use carries a 'match:' comment. */
#ifdef DT_BORLAND
#define DT_SET_VIA_AX(lv, e) _AX = (e); (lv) = _AX
#else
#define DT_SET_VIA_AX(lv, e) (lv) = (e)
#endif

/* DT_WRAP64K(p, base): after a step of the far pointer p, its offset from base (the start of p's segment) kept to 16
   bits, as the original's far pointers wrap within their segment where the host's pointers go on (EOB2's
   generateVcnMask reads 17318h bytes from page3Buf + 22h: after FFDEh of them its source is page 3's start again).
   Borland: nothing, the code is the original's. */
#ifdef DT_BORLAND
#define DT_WRAP64K(p, base)
#else
#define DT_WRAP64K(p, base) ((p) = (base) + (unsigned short)((p) - (base)))
#endif

/* DT_RETURN_LEFT(e): the end of a function that the original leaves without a return, whose caller still uses AX,
   which holds e there (specialWallAction: the wall handler's result, which the button loop of processButtonList
   takes for "stop"). The original's C has no return, so Borland's code is none; the host returns e. */
#ifdef DT_BORLAND
#define DT_RETURN_LEFT(e)
#else
#define DT_RETURN_LEFT(e) return (e)
#endif

/* DT_JMP_SHORT(d): a short jump (EBh d) the original's compiler left where Turbo C++ 1.00 threads it away: a jump
   to the code d bytes past it, in front of the compiler's own jump there, which stays unreachable in both
   (processButtonList, as above). Under Borland the module includes <dos.h>; in host mode it is nothing, and control
   reaches the same place by the compiler's jump. A use carries a 'match:' comment. */
#ifdef DT_BORLAND
#define DT_JMP_SHORT(d) __emit__(0xEB, (d))
#else
#define DT_JMP_SHORT(d)
#endif

/* DT_BREAK_SHORT(d): a case's break written as the short jump (EBh d) to the end of the switch, d bytes on, where
   the original kept the case's last instruction (a call's pop cx) before its own jump and Turbo C++ 1.00's tail
   merging takes it for a copy of the next case's last one and jumps there instead (keyMoveHighlight, EOB.EXE
   seg07: residue, mechanism (b), docs/data/phase3_residue.tsv). The compiler sees the case fall through into the
   next, whose code is the d bytes; it stands only before the last case. Host mode is the plain break. A use carries
   a 'match:' comment. */
#ifdef DT_BORLAND
#define DT_BREAK_SHORT(d) __emit__(0xEB, (d))
#else
#define DT_BREAK_SHORT(d) break
#endif

/* DT_INTERRUPT: Borland's interrupt keyword, in the type of an interrupt vector (getvect, setvect) and of a handler:
   void DT_INTERRUPT (FAR *old)(). Host mode's dos.h has plain function pointers there. */
#ifdef DT_BORLAND
#define DT_INTERRUPT interrupt
#else
#define DT_INTERRUPT
#endif

/* DT_BIOS_SET_CURSOR(col, row): the text cursor to (col, row) of page 0 through the BIOS (int 10h, function 2), as
   CHGEN's setCursorPos does it in line (the registers set one by one, BH first). Under Borland the module includes
   <dos.h>; host mode has no BIOS screen and it is nothing. */
#ifdef DT_BORLAND
#define DT_BIOS_SET_CURSOR(col, row) _BH = 0; _AH = 2; _DH = (row); _DL = (col); geninterrupt(0x10)
#else
#define DT_BIOS_SET_CURSOR(col, row) ((void)(col), (void)(row))
#endif

/* Marks a function that uses the PC directly; it expands to nothing. */
#define DT_PLATFORM

/* The program's entry. The originals declare main as they like (void main(void) in both setup programs). In host
   mode the platform layer owns the process's main() and calls the game's as dt_main(). */
#ifdef DT_HOST
#define main dt_main
#endif

#endif
