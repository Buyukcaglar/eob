/* SPDX-License-Identifier: GPL-3.0-or-later */
/* pc.h: the platform's PC, inside the host executable (docs/98-phase4.md sections 4.3 and 4.6). A model of the
   oracle's HLE machine (tools/oracle/hw.py, bios.py, dos.py; docs/93-hle.md) in C: the ports, the interrupt vectors
   and the scheduler, the BIOS and DOS services, the DOS files. Time is virtual, in counts of the PIT's 1193182 Hz
   clock; the scheduler delivers interrupts only at the main program's sync events. */
#ifndef PC_H
#define PC_H

#include <stdint.h>
#include "pcapi.h"

#define PIT_HZ 1193182u
#define FRAME_HZ 70u

enum { PC_FREE = 0, PC_INTERACTIVE = 1, PC_REPLAY = 2 };

typedef struct PcConfig {
    const char *gamedir;        /* the original installation: read-only */
    const char *savedir;        /* the writable overlay (saves, LEVELS.TMP ...) */
    int mode;                   /* PC_FREE, PC_INTERACTIVE, PC_REPLAY */
    int mouse;                  /* a mouse driver is present */
    int year, month, day, hour, minute, second;     /* the DOS clock at power-on */
    uint32_t sync_cost;         /* PC_FREE/PC_REPLAY: PIT counts each sync event advances time */
    int log_level;
} PcConfig;

/* the machine (machine.c) */
void pc_init(const PcConfig *cfg);
const PcApi *pc_api(void);
uint64_t pc_now(void);                  /* virtual time in PIT counts */
uint32_t pc_tick(void);                 /* PIT channel-0 periods since power-on */
uint32_t pc_frame(void);                /* vertical retraces since power-on */
uint64_t pc_sync_count(void);           /* the main program's sync events so far */
void pc_fatal(const char *fmt, ...);
void pc_log(const char *fmt, ...);
extern int pc_log_level;

/* the program the PC runs next (EXEC), set by api->exec; "" when none */
extern char pc_next_program[128];
extern char pc_next_tail[128];
void pc_shutdown(void);               /* the PC gone (its arena freed): pc_init may start another */
void pc_program_ended(void);            /* the host unloaded a program: its vectors and handlers are dropped */

/* the hardware the BIOS and DOS see (machine.c) */
void pc_wait_event(void);               /* a blocking BIOS or DOS call: time to the next event */
void pc_queue_callback(PcMouseFn fn, int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di);
uint8_t *pc_mem(void);
uint8_t pc_kbd_read_data(void);         /* port 60h as the BIOS's INT 9 reads it */
void pc_pic_eoi(void);
void pc_raise_irq(int n);
void pc_call_vector(int n);             /* call vector n's handler as an interrupt (FLAGS saved, IF cleared) */
int pc_vector_is_default(int n);

/* input from the front end or the replay (machine.c) */
void pc_key(uint8_t scancode);          /* one byte of a set-1 scan code into the keyboard controller's queue */
void pc_mouse(int x, int y, int buttons);   /* the mouse in mode-13h pixels (0-319, 0-199) */

/* the front end's hooks */
extern void (*pc_on_vsync)(void);       /* at each vertical retrace's start */
extern void (*pc_on_tick)(uint32_t tick);   /* at each PIT period's start, before IRQ0 */
extern int (*pc_wall_wait)(uint64_t until);    /* interactive: sleep until virtual time `until`; 0 = none */

/* VGA and OPL state for the front end */
typedef struct PcVga {
    uint8_t dac[768];           /* 6-bit values */
    int dac_dirty;
    uint8_t mode;               /* the BIOS's video mode */
    uint8_t seq[8], gc[16], crtc[32], attr[32], misc;
} PcVga;
extern PcVga pc_vga;

/* video.c: the display of the other graphics modes (docs/9c-phase8.md section 4.3): the EGA's planes and palette,
   the CGA's colour select, the Tandy's palette; registers the oracle does not keep (no state, no hash) */
typedef struct PcVideo {
    uint8_t planes[4][0x10000], latch[4];
    uint8_t attr[16];                   /* the EGA's palette registers */
    uint8_t cga_mode, cga_select;       /* 3D8h, 3D9h */
    uint8_t tandy_idx, tandy_pal[16], tandy_page;   /* 3DAh's index, the palette registers, 3DFh */
    int card_reads;                     /* EGA loads return the card's value, not the plain byte (when played) */
} PcVideo;
extern PcVideo pc_video;
void video_mode_set(uint8_t mode, int clear);
uint8_t video_vmem_load(uint16_t seg, uint16_t off, uint8_t plain);
void video_vmem_store(uint16_t seg, uint16_t off, uint8_t v);
int video_out(uint16_t port, uint8_t v);
void video_int10(uint8_t ah, uint8_t al, uint16_t bx, const uint8_t *table);
int video_picture(uint8_t *idx, uint8_t pal[256][3]);   /* 320x200 indices and colours; 0: a text mode */

typedef struct PcOpl {
    uint8_t regs[256];
    uint64_t writes;
    void (*on_write)(uint8_t reg, uint8_t val, uint64_t now);  /* the audio output */
} PcOpl;
extern PcOpl pc_opl;

/* BIOS (bios.c) */
void bios_init(int mouse, uint32_t clock_ticks);
int bios_int(int n, PcRegs *r);         /* 1 when the BIOS has the service */
PcHandler bios_default_vector(int n);
void bios_mouse_event(int x, int y, int buttons);
void bios_mouse_set_handler(int mask, PcMouseFn fn);
uint16_t bios_get_key(int remove);      /* 0 when the buffer is empty */
void bios_tty(uint8_t ch);
void bios_write_text(const char *s, size_t n);

/* DOS (dos.c) */
void dos_init(const PcConfig *cfg);
int dos_int21(PcRegs *r);
int dos_open(const char *name, int mode);
int dos_create(const char *name);
int32_t dos_read(int h, void *buf, uint32_t n);
int32_t dos_write(int h, const void *buf, uint32_t n);
int32_t dos_seek(int h, int32_t off, int whence);
int dos_close(int h);
int dos_unlink(const char *name);
int dos_truncate(int h);
long dos_file_size(const char *name);
void dos_close_all(void);
uint32_t dos_time(int which);

/* PC_REPLAY: the oracle's schedule (replay.c) */
int replay_open(const char *sched, const char *digests, int stride);
void replay_set_state(size_t (*fn)(uint8_t *buf, size_t cap));
/* machine.c: the running program's state for the inspector (src/inspect/): its variables (null-name ended; NULL
   when no program runs) and their bytes in the original's layout */
const PcStateVar *pc_inspect_vars(void);
size_t pc_inspect_read(uint8_t *buf, size_t cap);
/* the debug tools' write (docs/9a-phase6.md A7): n bytes at off of the variable, original layout; 0 on success */
int pc_inspect_write(const char *name, uint32_t off, const uint8_t *src, uint32_t n);
/* replay.c: called at each mark of a replay with the mark's name (the inspector's output, --inspect-out) */
extern void (*pc_on_mark)(const char *name);
/* replay.c: after each timer interrupt of the schedule (the host's frame in this mode: no time passes otherwise) */
extern void (*pc_on_replay_irq0)(void);
/* dos.c: a file of the game opened (wrote 0) or closed after it was written (1), by its DOS name (the automap
   recognises the saves, src/automap/automap.h) */
extern void (*pc_on_file)(const char *name, int wrote);
/* dos.c: a file of the game opened, its bytes read: the host may put others in their place (the game rules' PAK,
   docs/9c-phase8.md section 4.2): *data (malloc'd) and *size replaced, the old freed */
extern void (*pc_on_open)(const char *name, uint8_t **data, uint32_t *size);
/* machine.c: a safe point of the game's code (PcApi.hook, docs/9c-phase8.md section 4.6) */
extern void (*pc_on_hook)(int id);
void replay_before_event(uint64_t count);
void replay_end(uint64_t count);
void replay_opl(uint16_t port, uint8_t v);
int replay_port(uint16_t port, uint32_t *v);
int replay_dos_time(int which, uint32_t *v);
unsigned long replay_obs_pos(void);
void pc_replay_tick(uint32_t t);        /* machine.c: what the schedule delivers */
void pc_replay_irq(int n, int data);
void pc_replay_callback(int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di);
PcMouseFn bios_mouse_handler(void);

/* SHA-1 (sha1.c) */
typedef struct { uint32_t h[5]; uint64_t len; uint8_t buf[64]; uint32_t n; } Sha1;
void sha1_init(Sha1 *s);
void sha1_update(Sha1 *s, const void *data, size_t n);
void sha1_final(Sha1 *s, uint8_t out[20]);
void video_hash(Sha1 *s);
void video_raw(Sha1 *s, const char *path);  /* debugging: video_hash, its bytes to path too */                  /* video.c: the screen as the oracle hashes it */
void sha1_hex(const uint8_t d[20], char out[41]);

#endif
