/* SPDX-License-Identifier: GPL-3.0-or-later */
/* pcapi.h: the interface between the host executable, which holds the PC (src/platform/pc/), and a program library
   (one DOS program: the game's C, derived/port/, and the run-time library src/platform/rtl/), docs/98-phase4.md
   sections 4.3 and 4.5. The host passes a PcApi to the program's entry; the program calls the PC only through it.
   Host C (stdint types), not lowered. */
#ifndef PCAPI_H
#define PCAPI_H

#include <stdint.h>
#include <stddef.h>

#define PC_MEM_SIZE 0x110000u           /* the real-mode arena: 1 MB and the 64 KB above it */
#define PC_API_VERSION 6

typedef struct PcRegs {
    uint16_t ax, bx, cx, dx, si, di, cflag, flags;
    uint16_t es, ds, bp;
    void *ptr;                          /* DS:DX or ES:DX as a host pointer, for services that take a buffer */
} PcRegs;

/* a variable of the inspector's state bytes (set_inspect), in their order; size in the original's layout */
typedef struct PcStateVar {
    const char *name;
    uint32_t size;
} PcStateVar;

/* a variable the game rules may change (docs/9c-phase8.md section 4.2): a program library exports the table
   dt_rules (PC_RULES), rows of derived/port/<game>/sched.tsv kind rule, ended by a null name. The host changes them
   after loading the library and before its entry runs. p: the variable in the host's layout; size: its bytes in the
   original's; rec, nptr, ptr: its records' size and pointers' offsets (as the state digest's); strings: the
   variable is a table of size / 4 far string pointers (host char *); dgroup_para, dgroup_off: where its bytes are in
   the original program's image (paragraphs of DGROUP from the load segment, offset in DGROUP). */
typedef struct PcRule {
    const char *name;
    void *p;
    uint32_t size;
    uint16_t rec, nptr;
    const uint16_t *ptr;
    uint8_t strings;
    uint16_t dgroup_para, dgroup_off;
} PcRule;
#define PC_RULES "dt_rules"

/* a function of the game the host may call at a safe point (PcApi.hook): a program library exports the table
   dt_calls (PC_CALLS), rows of sched.tsv kind call, ended by a null name; fn is the lowered C function (int is
   16 bits: int16_t) */
typedef struct PcCall {
    const char *name;
    void *fn;
} PcCall;
#define PC_CALLS "dt_calls"

typedef void (*PcHandler)(void);
typedef void (*PcMouseFn)(int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di);

typedef struct PcApi {
    int version;
    uint8_t *mem;                       /* the arena, PC_MEM_SIZE bytes */

    /* the main program's sync events (section 4.6); in_isr() is non-zero while a handler runs */
    void (*sync)(void);
    int (*in_isr)(void);

    /* instructions */
    uint8_t (*inb)(uint16_t port);
    void (*outb)(uint16_t port, uint8_t value);
    uint16_t (*inw)(uint16_t port);
    void (*outw)(uint16_t port, uint16_t value);
    void (*cli)(void);
    void (*sti)(void);
    PcHandler (*getvect)(int n);
    void (*setvect)(int n, PcHandler h);
    void (*intr)(int n, PcRegs *r);     /* a software interrupt: the game's handler or the HLE BIOS/DOS */
    void (*mouse_handler)(int mask, PcMouseFn fn);

    /* DOS files (handles as DOS gives them; results < 0 are -DOS error codes) */
    int (*open)(const char *name, int mode);            /* mode: 0 read, 1 write, 2 read/write */
    int (*create)(const char *name);
    int32_t (*read)(int h, void *buf, uint32_t n);
    int32_t (*write)(int h, const void *buf, uint32_t n);
    int32_t (*seek)(int h, int32_t off, int whence);
    int (*close)(int h);
    int (*unlink)(const char *name);
    int (*truncate)(int h);                             /* at the current position (DOS write of 0 bytes) */
    long (*file_size)(const char *name);                /* -1 when missing */

    /* the process */
    void (*exec)(const char *path, const char *tail);    /* the next program (DOS 4B00h/4B03h over itself) */
    void (*console)(const char *s, size_t n);            /* DOS standard output */
    void (*fatal)(const char *msg);
    void (*log)(const char *msg);
    uint32_t (*dos_time)(int which);    /* 0: date (year<<16|month<<8|day), 1: time (h<<24|m<<16|s<<8|hs) */
    int (*vector_is_default)(int n);    /* the vector is the BIOS's or DOS's (no program has set it) */
    /* the program's game-state bytes for the check's digest (section 4.6): fn fills buf, returns the length */
    void (*set_state)(size_t (*fn)(uint8_t *buf, size_t cap));
    void (*dos_call)(void);             /* an INT 21h of the original's library: time passes, no counted event */
    /* an access of the main program to a variable of S: p, size bytes of var; kind 1 read, 2 write, 3 both, 0 other */
    void (*sync_at)(const void *var, const void *p, size_t size, int kind);
    /* the inspector's view of the game (src/inspect/, docs/9a-phase6.md section 4.1; version 2): fn fills buf with
       the variables of vars (ended by a null name) in that order, in the original's layout */
    void (*set_inspect)(const PcStateVar *vars, size_t (*fn)(uint8_t *buf, size_t cap));
    /* the automap's debug tools (docs/9a-phase6.md A7; version 3): fn writes n bytes at off of the variable name, in
       the original's layout (never over a record's pointers); 0 on success */
    void (*set_inspect_write)(int (*fn)(const char *name, uint32_t off, const uint8_t *src, uint32_t n));
    /* a safe point of the game's code, where the host may call the game's own functions (docs/9c-phase8.md section
       4.6; version 4): derived/port/<game>/hooks.tsv puts rtl_hook(id) at a function's start; 1: the dungeon's
       input, once a turn of the main loop (processInput). Version 6: the value returned, not 0, leaves the function
       out where the row says `skip` (rtl_skip) */
    int (*hook)(int id);
    /* the EGA's planes (docs/9c-phase8.md section 4.3; version 5): an EGA driver's load of a byte of video memory
       (the latches; it returns the value read: the plain byte, or the card's when played) and its store (after the
       plain byte is written) */
    uint8_t (*vmem_load)(uint16_t seg, uint16_t off, uint8_t plain);
    void (*vmem_store)(uint16_t seg, uint16_t off, uint8_t value);
} PcApi;

/* a program library's entry: runs the DOS program's main; returns its exit status. */
typedef int (*PcProgramEntry)(const PcApi *api, int argc, char **argv);
#define PC_PROGRAM_ENTRY "dt_program_run"

#endif
