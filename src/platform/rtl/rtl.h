/* SPDX-License-Identifier: GPL-3.0-or-later */
/* rtl.h: the platform's Borland run-time library, internal header (docs/98-phase4.md sections 4.2 and 4.3).

   The library is host C. The game calls it through the declarations of src/platform/include/, which are written in
   Borland's types and rewritten by tools/port/lower16.py (int -> short, long -> int ...): so each bc_ function here
   takes and returns the rewritten types, B16 for Borland's int, BU16 for unsigned, B32 for long, BU32 for unsigned
   long. A program library links one copy; its globals are the program's. */
#ifndef RTL_H
#define RTL_H

#include <stdint.h>
#include <stddef.h>
#include <setjmp.h>
#include <stdarg.h>
#include "../pc/pcapi.h"

typedef int16_t B16;
typedef uint16_t BU16;
typedef int32_t B32;
typedef uint32_t BU32;

extern const PcApi *rtl_pc;

/* the arena */
#define RTL_MEM (rtl_pc->mem)
void *rtl_lin(uint32_t lin);                    /* host pointer of a linear arena address */
uint32_t rtl_linear(const void *p, const char *what);  /* arena address of a host pointer; fatal outside */
int rtl_in_arena(const void *p);

/* the heap (heap.c) */
void rtl_heap_init(uint16_t base_seg, uint16_t top_seg);
int rtl_heap_set_top(uint16_t top);

/* files (file.c) */
void rtl_files_init(void);
void rtl_writable_data(void *inside);       /* image.c: string literals writable, as Borland's */
void rtl_files_close_all(void);

/* the process (entry.c) */
void rtl_fatal(const char *fmt, ...);
void rtl_log(const char *fmt, ...);
void rtl_dos_sync(void);                        /* one INT 21h of the original's library: a sync event */
size_t rtl_state_bytes(uint8_t *buf, size_t cap);   /* state.c: the game-state digest's bytes */
size_t rtl_inspect_bytes(uint8_t *buf, size_t cap); /* state.c: the inspector's: the digest's and kind inspect */
const PcStateVar *rtl_inspect_vars(void);       /* state.c: their names and sizes */
int rtl_inspect_write(const char *name, uint32_t off, const uint8_t *src, uint32_t n);  /* state.c: A7's writes */
int rtl_vformat(char *out, size_t cap, const char *fmt, va_list ap);   /* printf.c: Borland's formatting */

#endif
