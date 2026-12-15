/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The AESOP/32 virtual machine (docs/99-phase5.md §4.3): resource file, address space, objects and thunks, the
   bytecode interpreter, events and the natives' table. Written from the AESOP/32 Language Reference
   (docs/data/aesop_doc_AESOP.txt) and the opcode table (docs/data/eob3_aesop_opcodes.tsv); the 1993 runtime was a
   reference for behaviour only (docs/10-aesop.md §1.1). */
#ifndef AESOP_H
#define AESOP_H

#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef uint32_t VA;                 /* a 32-bit address in the VM's address space */

/* ---- the address space ------------------------------------------------------------------------------------ */
/* One arena; SOP-visible addresses are BASE + offset. BASE is above 0xFFFF and has a nonzero top byte, so both
   pointer tests of the `menu` handler see pointers (docs/10-aesop.md §16.2), and below 0x80000000, so signed
   comparisons of pointers keep their order. */
#define AESOP_BASE       0x40000000u
#define AESOP_ARENA      (64u << 20)
#define AESOP_NATIVE_TAG 0x7E000000u  /* RCRS values: TAG | CRFD vector offset (4 * native index) */

extern uint8_t *aesop_mem;           /* the arena; VA v is aesop_mem[v - AESOP_BASE] */

void   *vm_ptr(VA va, uint32_t len);  /* host pointer for [va, va+len); fatal outside the arena */
char   *vm_str(VA va);                /* NUL-terminated string at va */
static inline uint8_t  rd8 (VA a) { return *(uint8_t  *)vm_ptr(a, 1); }
static inline uint16_t rd16(VA a) { uint8_t *p = (uint8_t *)vm_ptr(a, 2); return (uint16_t)(p[0] | p[1] << 8); }
static inline uint32_t rd32(VA a) { uint8_t *p = (uint8_t *)vm_ptr(a, 4);
                                     return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24; }
static inline void wr8 (VA a, uint32_t v) { *(uint8_t *)vm_ptr(a, 1) = (uint8_t)v; }
static inline void wr16(VA a, uint32_t v) { uint8_t *p = (uint8_t *)vm_ptr(a, 2); p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static inline void wr32(VA a, uint32_t v) { uint8_t *p = (uint8_t *)vm_ptr(a, 4);
                                             p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8);
                                             p[2] = (uint8_t)(v >> 16); p[3] = (uint8_t)(v >> 24); }

VA       vm_alloc(uint32_t bytes);   /* zero-filled block */
void     vm_free(VA va);
uint32_t vm_free_bytes(void);

/* Handles: a handle is the VA of a two-dword entry {data VA, size} (the first dword is what the runtime's HRES
   dereferences to). 0 and 0xFFFFFFFF are "none". */
typedef uint32_t HRES;
#define HNONE 0xFFFFFFFFu
HRES     h_alloc(uint32_t bytes);
void     h_free(HRES h);
static inline VA       h_addr(HRES h) { return rd32(h); }
static inline uint32_t h_size(HRES h) { return rd32(h + 4); }

/* ---- the resource file ------------------------------------------------------------------------------------ */
#define RES_ROED 0
#define RES_CRFD 3
#define RES_MSGD 4
int      res_open(const char *path);           /* 0 on success */
int      res_no_copy_protection(void);         /* after res_open: the manual's word is not asked for; 1 when done */
uint32_t res_count(void);                      /* number of ordinals */
const uint8_t *res_data(uint32_t num, uint32_t *size);  /* the entry's bytes in the file, NULL if absent */
HRES     res_handle(uint32_t num);             /* loaded into the arena on first use; 0 if absent */

/* Dictionaries (by the RES layout: u16 modulus, u32 chains[], chains of {u16 len, tag, u16 len, def}). */
const char *dict_lookup(VA dict, const char *key);   /* host pointer to the definition, NULL if absent */
typedef struct { VA dict; uint32_t cur; } DictIter;
void     dict_first(DictIter *it, VA dict);
int      dict_next(DictIter *it, const char **tag, const char **def);
int32_t  ascnum(const char *s);

/* ---- objects ---------------------------------------------------------------------------------------------- */
#define NUM_OBJECTS  2048
#define NUM_ENTITIES 2000
#define BOOTSTRAP    2000
#define MSG_CREATE   0
#define MSG_DESTROY  1
#define MSG_RESTORE  2
extern HRES objlist[NUM_OBJECTS];
extern uint32_t current_this;        /* THIS of the handler that called the running native */
HRES     create_instance(uint32_t cls);
void     destroy_instance(HRES inst);
void     vm_hold_frees(int on);         /* on: destroy_instance's frees wait until it is turned off */
int32_t  obj_create(uint32_t cls, int32_t index_or_minus1, int program);
uint32_t obj_destroy(int32_t index);
uint32_t obj_class(int32_t index);   /* the instance's class (HD user), 0xFFFFFFFF if empty */

/* ---- the interpreter -------------------------------------------------------------------------------------- */
void     rt_init(uint32_t stack_bytes);
uint32_t rt_execute(uint32_t index, uint32_t msg, uint32_t vector);   /* vector 0xFFFFFFFF: look up */
void     rt_arguments(const void *src, uint32_t bytes);
extern VA stk_off;

/* ---- natives ---------------------------------------------------------------------------------------------- */
typedef uint32_t (*NativeFn)(int32_t argc, const uint32_t *args);
#define NUM_NATIVES 133
extern const char *const native_names[NUM_NATIVES];
void     native_register(const char *name, NativeFn fn);
NativeFn native_find(const char *name);     /* the registered function, NULL if none */
void     natives_generic_register(void);     /* RTCODE, EVENT, RTOBJECT */
int      aesop_rand(void);                   /* the C library's rand() (Watcom's LCG), shared with rnd */
uint32_t aesop_rnd(uint32_t low, uint32_t high);   /* the native rnd */
extern int native_stub;                      /* nonzero: an unregistered native returns 0 (logged) */

extern void (*release_owned_windows)(int32_t index);   /* graphics: the windows an object owns (-1: all entities') */

/* ---- files and object persistence (persist.c) ------------------------------------------------------------- */
/* The game's files are DOS names relative to its directory (SAVEGAME\ITEMS_00.BIN), resolved under
   aesop_file_root. */
#include <stdio.h>
extern char aesop_file_root[260];
/* a range file read (wrote 0) or written (1), by its DOS name: the automap knows the saves (src/automap/) */
extern void (*aesop_on_file)(const char *name, int wrote);
FILE    *aesop_fopen(const char *name, const char *mode);
int      aesop_delete_file(const char *name);
int      aesop_copy_file(const char *src, const char *dst);    /* 1 copied, 0 no source, -1 failed */
uint32_t aesop_file_time(const char *name);                     /* DOS date << 16 | time, 0 if absent */
int      aesop_readln(FILE *f, char *buf, int max);
int      aesop_save_range(const char *name, int text, int32_t first, int32_t last);   /* 1 on success */
void     aesop_restore_range(const char *name, int32_t first, int32_t last, int restore);

/* ---- events ----------------------------------------------------------------------------------------------- */
#define SYS_FREE 0
#define SYS_TIMER 1
#define SYS_MOUSEMOVE 2
#define SYS_ENTER_REGION 3
#define SYS_LEAVE_REGION 4
#define SYS_LEFT_CLICK 5
#define SYS_LEFT_RELEASE 6
#define SYS_RIGHT_CLICK 7
#define SYS_RIGHT_RELEASE 8
#define SYS_CLICK 9
#define SYS_RELEASE 10
#define SYS_LEFT_CLICK_REGION 11
#define SYS_LEFT_RELEASE_REGION 12
#define SYS_RIGHT_CLICK_REGION 13
#define SYS_RIGHT_RELEASE_REGION 14
#define SYS_CLICK_REGION 15
#define SYS_RELEASE_REGION 16
#define SYS_KEYDOWN 17
#define NUM_EVTYPES 256
void     events_init(void);
void     ev_add(int32_t type, int32_t parameter, int32_t owner);
int      ev_find(int32_t type, int32_t parameter);     /* queue slot or -1 */
void     ev_set_parameter(int slot, int32_t parameter);
void     ev_cancel_entity(int32_t client);
int      ev_requests(int32_t type, int32_t *out, int max);    /* the requests' parameters (-1 any); count */
/* The interrupt-time sources of INTRFACE (timer at 60 Hz, mouse, keyboard): the host calls these at sync
   points (aesop_sync). */
void     input_timer(void);
void     input_key(uint32_t bios_key);
void     input_mouse_move(int32_t x, int32_t y);
void     input_mouse_buttons(int left, int right);
extern int32_t point_x, point_y;
extern uint32_t heartbeat;
/* Window rectangle for region events (graphics); returns 0 if the window is unknown. */
extern int (*window_rect)(uint32_t wnd, int32_t *x1, int32_t *y1, int32_t *x2, int32_t *y2);
int      mouse_in_window(uint32_t wnd);

/* ---- the host's hooks ------------------------------------------------------------------------------------- */
/* Called before every native call and at the polls of busy-waiting natives: the point where the original's
   interrupt-time callbacks are delivered in the check (docs/99-phase5.md §4.2). */
extern void (*aesop_sync)(void);
extern uint32_t aesop_poll;                   /* 0 at a native call, 1, 2, ... at the polls inside it */
/* Trace: every dispatch and every native call (aesop_trace.py's format). */
extern void (*trace_dispatch)(uint32_t index, uint32_t msg, uint32_t vector);
extern void (*trace_native)(int idx, int32_t argc, const uint32_t *args, uint32_t result);
extern uint64_t native_calls;

void     aesop_fatal(const char *fmt, ...);
extern void (*aesop_fatal_hook)(const char *msg);   /* the host shows the message before the exit */

/* Process life: the original INTERP exits (launch: code 127) and the launcher starts it again. aesop_exit leaves
   the running VM through the host's jump buffer; aesop_reset returns every module to the state of a fresh
   process (modules add their own reset with aesop_on_reset). */
#include <setjmp.h>
extern jmp_buf *aesop_exit_jmp;
void     aesop_exit(int code);
extern int aesop_exit_code;
void     aesop_reset(void);
void     aesop_on_reset(void (*fn)(void));

#ifdef __cplusplus
}
#endif
#endif
