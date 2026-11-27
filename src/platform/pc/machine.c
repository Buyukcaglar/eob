/* SPDX-License-Identifier: GPL-3.0-or-later */
/* machine.c: the PC's ports, vectors and scheduler (docs/98-phase4.md sections 4.3 and 4.6), modelled on the
   oracle's machine (tools/oracle/machine.py, hw.py: PIC, PIT, keyboard controller, VGA, OPL2).

   Time is virtual, in counts of the PIT's clock (1193182 Hz). The program runs natively and reaches the PC only
   through the PcApi; each main-program call that the original would make as an instruction the interrupts can
   observe (a port access, cli/sti, an INT, an access to a variable an interrupt handler shares) is a sync event.
   At each sync event time advances and the events that are due happen: PIT periods (IRQ0), vertical retraces,
   keyboard bytes (IRQ1), the mouse driver's user routine; an interrupt whose IRQ the PIC lets through and IF
   allows runs then, nested in the main program's call, as on the PC where it would run between two instructions.

   Modes: PC_FREE advances time by a fixed cost per sync event and jumps to the next event when the program polls
   (as the oracle skips idle polls), so a run is reproducible and fast; PC_INTERACTIVE follows the wall clock
   (pc_wall_wait sleeps while the program polls); PC_REPLAY (the check against the oracle's schedule) is replay.c's. */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#define _GNU_SOURCE
#include <dlfcn.h>
#endif
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pc.h"

PcVga pc_vga;
PcOpl pc_opl;
int pc_log_level;
char pc_next_program[128];
char pc_next_tail[128];
void (*pc_on_vsync)(void);
void (*pc_on_tick)(uint32_t tick);
int (*pc_wall_wait)(uint64_t until);

static PcConfig cfg;
static uint8_t *mem;
static uint64_t now;
static uint32_t tick, frame;
static uint64_t period_start, next_irq0, next_vsync, retrace_until;
static int iflag = 1, isr_depth;
static const void *group_var;          /* the variable of the open group of accesses (api_sync_at) */
static uint64_t sync_count;             /* the main program's sync events */
static PcHandler vectors[256];
static uint8_t vec_set[256];            /* set by the program (not the BIOS's) */

#define RETRACE_LEN 852u                /* the oracle's max(2048, ips / 1400) instructions at 4 MIPS */
#define POLL_SKIP 8
#define POLL_SLICE 611

/* ---- logging ------------------------------------------------------------------------------------------- */
void pc_fatal(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "eob: fatal: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, " (tick %u, sync %llu)\n", tick, (unsigned long long)sync_count);
    va_end(ap);
    fflush(stderr);
    exit(3);
}

void pc_log(const char *fmt, ...)
{
    va_list ap;
    if (pc_log_level <= 0)
        return;
    va_start(ap, fmt);
    fprintf(stderr, "[%u] ", tick);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
}

/* ---- PIC 8259A (master) --------------------------------------------------------------------------------- */
static struct {
    uint8_t irr, isr, imr, base, read_isr, slave_imr;
    int icw_left, icw_step;
    uint8_t icw4;
} pic;

static int pic_pending(void)
{
    uint8_t req = pic.irr & (uint8_t)~pic.imr;
    int n;
    for (n = 0; n < 8; n++) {
        if (pic.isr & (1 << n))
            return -1;
        if (req & (1 << n))
            return n;
    }
    return -1;
}

void pc_raise_irq(int n) { pic.irr |= (uint8_t)(1 << n); }

void pc_pic_eoi(void)
{
    int n;
    for (n = 0; n < 8; n++)
        if (pic.isr & (1 << n)) {
            pic.isr &= (uint8_t)~(1 << n);
            return;
        }
}

static void pic_out(uint16_t port, uint8_t v)
{
    if (port == 0x20) {
        if (v & 0x10) {                         /* ICW1 */
            pic.icw_step = 2;
            pic.icw_left = 1 + ((v & 2) ? 0 : 1) + ((v & 1) ? 1 : 0);
            pic.icw4 = v & 1;
            pic.imr = 0;
            pic.isr = pic.irr = 0;
        } else if (v == 0x20)
            pc_pic_eoi();
        else if ((v & 0xF8) == 0x60)
            pic.isr &= (uint8_t)~(1 << (v & 7));
        else if ((v & 0x18) == 0x08) {
            if (v & 2)
                pic.read_isr = v & 1;
        }
    } else if (port == 0x21) {
        if (pic.icw_left) {
            if (pic.icw_step == 2)
                pic.base = v & 0xF8;
            pic.icw_step++;
            pic.icw_left--;
        } else
            pic.imr = v;
    } else if (port == 0xA1)
        pic.slave_imr = v;
}

static uint8_t pic_in(uint16_t port)
{
    if (port == 0x20)
        return pic.read_isr ? pic.isr : pic.irr;
    if (port == 0x21)
        return pic.imr;
    if (port == 0xA1)
        return pic.slave_imr;
    return 0;
}

/* ---- PIT 8253 ------------------------------------------------------------------------------------------- */
typedef struct {
    uint32_t div;
    uint8_t mode, access, flip, lo, latched, latch_flip;
    uint16_t latch;
    uint64_t start;
} PitCh;
static PitCh pit[3];

static uint32_t pit_divisor(int n) { return pit[n].div ? pit[n].div : 65536u; }

static uint16_t pit_count(int n)
{
    uint32_t d = pit_divisor(n);
    uint32_t e = (uint32_t)((now - pit[n].start) % d);
    if (pit[n].mode == 3) {
        uint32_t h = d / 2 ? d / 2 : 1;
        return (uint16_t)(d - 2 * (e % h));
    }
    return (uint16_t)(d - e);
}

static void pit_out(uint16_t port, uint8_t v)
{
    if (port == 0x43) {
        int n = v >> 6, acc;
        if (n == 3)
            return;
        acc = (v >> 4) & 3;
        if (acc == 0) {
            pit[n].latch = pit_count(n);
            pit[n].latched = 1;
            pit[n].latch_flip = 0;
            return;
        }
        pit[n].access = (uint8_t)acc;
        pit[n].mode = (v >> 1) & 7;
        if (pit[n].mode > 5)
            pit[n].mode -= 4;
        pit[n].flip = 0;
        return;
    }
    {
        int n = port - 0x40;
        PitCh *c = &pit[n];
        if (c->access == 1)
            c->div = v;
        else if (c->access == 2)
            c->div = (uint32_t)v << 8;
        else {
            if (c->flip == 0) {
                c->lo = v;
                c->flip = 1;
                return;
            }
            c->div = c->lo | ((uint32_t)v << 8);
            c->flip = 0;
        }
        c->start = now;
        if (n == 0) {
            period_start = now;
            next_irq0 = now + pit_divisor(0);
        }
    }
}

static uint8_t pit_in(uint16_t port)
{
    int n = port - 0x40;
    PitCh *c = &pit[n];
    uint16_t v;
    if (c->latched) {
        v = c->latch;
        if (c->latch_flip == 0 && c->access == 3) {
            c->latch_flip = 1;
            return (uint8_t)v;
        }
        c->latched = 0;
        return c->access != 1 ? (uint8_t)(v >> 8) : (uint8_t)v;
    }
    v = pit_count(n);
    if (c->access == 1)
        return (uint8_t)v;
    if (c->access == 2)
        return (uint8_t)(v >> 8);
    c->flip ^= 1;
    return c->flip ? (uint8_t)v : (uint8_t)(v >> 8);
}

/* ---- keyboard controller 8042 --------------------------------------------------------------------------- */
#define KBD_Q 256
static struct {
    uint8_t q[KBD_Q];
    int head, tail;
    uint8_t data, full, read_since_load, port61, refresh;
} kbd = {{0}, 0, 0, 0, 0, 1, 0, 0};

void pc_key(uint8_t sc)
{
    int nt = (kbd.tail + 1) % KBD_Q;
    if (nt == kbd.head)
        return;
    kbd.q[kbd.tail] = sc;
    kbd.tail = nt;
}

static int kbd_feed(void)
{
    if (kbd.head != kbd.tail && kbd.read_since_load) {
        kbd.data = kbd.q[kbd.head];
        kbd.head = (kbd.head + 1) % KBD_Q;
        kbd.full = 1;
        kbd.read_since_load = 0;
        return 1;
    }
    return 0;
}

uint8_t pc_kbd_read_data(void)
{
    kbd.full = 0;
    kbd.read_since_load = 1;
    return kbd.data;
}

static uint8_t kbd_in(uint16_t port)
{
    if (port == 0x60)
        return pc_kbd_read_data();
    if (port == 0x64)
        return (uint8_t)(0x14 | (kbd.full ? 1 : 0));
    if (port == 0x61) {
        kbd.refresh ^= 0x10;
        return (uint8_t)((kbd.port61 & 0xEF) | kbd.refresh);
    }
    return 0xFF;
}

/* ---- VGA ------------------------------------------------------------------------------------------------ */
static struct {
    uint8_t dac_w, dac_r, dac_wsub, dac_rsub, pel_mask, seq_idx, gc_idx, crtc_idx, attr_flip, attr_idx, toggle;
} vga;

extern uint8_t pc_vga_default_dac_buf[768];

static void vga_out(uint16_t port, uint8_t v)
{
    switch (port) {
    case 0x3C8: vga.dac_w = v; vga.dac_wsub = 0; break;
    case 0x3C9:
        pc_vga.dac[vga.dac_w * 3 + vga.dac_wsub] = v & 0x3F;
        pc_vga.dac_dirty = 1;
        if (++vga.dac_wsub == 3) {
            vga.dac_wsub = 0;
            vga.dac_w++;
        }
        break;
    case 0x3C7: vga.dac_r = v; vga.dac_rsub = 0; break;
    case 0x3C6: vga.pel_mask = v; break;
    case 0x3C4: vga.seq_idx = v & 7; break;
    case 0x3C5: pc_vga.seq[vga.seq_idx] = v; break;
    case 0x3CE: vga.gc_idx = v & 15; break;
    case 0x3CF: pc_vga.gc[vga.gc_idx] = v; break;
    case 0x3D4: case 0x3B4: vga.crtc_idx = v & 31; break;
    case 0x3D5: case 0x3B5: pc_vga.crtc[vga.crtc_idx] = v; break;
    case 0x3C0:
        if (vga.attr_flip == 0)
            vga.attr_idx = v & 31;
        else {
            pc_vga.attr[vga.attr_idx & 31] = v;
            if ((vga.attr_idx & 31) < 16)  /* the picture's EGA palette (video.c), as INT 10h's */
                pc_video.attr[vga.attr_idx & 15] = v;
        }
        vga.attr_flip ^= 1;
        break;
    case 0x3C2: pc_vga.misc = v; break;
    default: break;
    }
}

static uint8_t vga_in(uint16_t port)
{
    uint8_t v;
    switch (port) {
    case 0x3C9:
        v = pc_vga.dac[vga.dac_r * 3 + vga.dac_rsub];
        if (++vga.dac_rsub == 3) {
            vga.dac_rsub = 0;
            vga.dac_r++;
        }
        return v;
    case 0x3C8: return vga.dac_w;
    case 0x3C7: return 0;
    case 0x3C6: return vga.pel_mask;
    case 0x3C5: return pc_vga.seq[vga.seq_idx];
    case 0x3C4: return vga.seq_idx;
    case 0x3CF: return pc_vga.gc[vga.gc_idx];
    case 0x3D5: case 0x3B5: return pc_vga.crtc[vga.crtc_idx];
    case 0x3CC: return pc_vga.misc;
    case 0x3DA: case 0x3BA:
        vga.attr_flip = 0;
        vga.toggle ^= 1;
        return now < retrace_until ? 0x09 : vga.toggle;
    default: return 0xFF;
    }
}

/* ---- OPL2 ----------------------------------------------------------------------------------------------- */
static uint8_t opl_idx, opl_status;

static void opl_out(uint16_t port, uint8_t v)
{
    if (port == 0x388) {
        opl_idx = v;
        return;
    }
    pc_opl.regs[opl_idx] = v;
    pc_opl.writes++;
    if (pc_opl.on_write)
        pc_opl.on_write(opl_idx, v, now);
    if (opl_idx == 4) {
        if (v & 0x80)
            opl_status = 0;
        else {
            uint8_t st = 0;
            if ((v & 1) && !(v & 0x40))
                st |= 0x40;
            if ((v & 2) && !(v & 0x20))
                st |= 0x20;
            if (st)
                st |= 0x80;
            opl_status |= st;
        }
    }
}

/* ---- the scheduler -------------------------------------------------------------------------------------- */
#define CB_Q 64
static struct { PcMouseFn fn; int16_t ax, bx, cx, dx, si, di; } cbq[CB_Q];
static int cb_head, cb_tail, in_callback;
static int poll_port = -1, poll_count;
static uint64_t syncs_since_event;

uint64_t pc_now(void) { return now; }
uint32_t pc_tick(void) { return tick; }
uint32_t pc_frame(void) { return frame; }
uint64_t pc_sync_count(void) { return sync_count; }
uint8_t *pc_mem(void) { return mem; }

static uint64_t next_event(void)
{
    uint64_t t = next_irq0 < next_vsync ? next_irq0 : next_vsync;
    if (now < retrace_until && retrace_until < t)
        t = retrace_until;
    return t;
}

static void call_handler(PcHandler h)
{
    int saved = iflag;
    iflag = 0;
    isr_depth++;
    h();
    isr_depth--;
    iflag = saved;
}

void pc_call_vector(int n)
{
    call_handler(vectors[n & 0xFF]);
}

static void events(void)
{
    int n;
    while (now >= next_irq0) {
        tick++;
        period_start += pit_divisor(0);
        next_irq0 = period_start + pit_divisor(0);
        if (pc_on_tick)
            pc_on_tick(tick);
        pc_raise_irq(0);
        syncs_since_event = 0;
    }
    if (now >= next_vsync) {
        frame++;
        retrace_until = next_vsync + RETRACE_LEN;
        next_vsync = (uint64_t)frame * PIT_HZ / FRAME_HZ;
        if (next_vsync <= now)
            next_vsync = now + 1;
        if (pc_on_vsync)
            pc_on_vsync();
    }
    if (kbd_feed())
        pc_raise_irq(1);
    while (iflag) {
        n = pic_pending();
        if (n >= 0) {
            pic.irr &= (uint8_t)~(1 << n);
            pic.isr |= (uint8_t)(1 << n);
            call_handler(vectors[(pic.base + n) & 0xFF]);
            continue;
        }
        if (cb_head != cb_tail && !in_callback) {
            int i = cb_head;
            cb_head = (cb_head + 1) % CB_Q;
            in_callback = 1;
            {
                int saved = iflag;
                iflag = 0;
                isr_depth++;
                cbq[i].fn(cbq[i].ax, cbq[i].bx, cbq[i].cx, cbq[i].dx, cbq[i].si, cbq[i].di);
                isr_depth--;
                iflag = saved;
            }
            in_callback = 0;
            continue;
        }
        break;
    }
}

/* time passes for one sync event; a poll (the same port read again and again, or many sync events without an
   event) lets time jump to the next event, or sleep in interactive mode */
static void advance(int polling)
{
    syncs_since_event++;
    if (polling || syncs_since_event > 20000) {
        /* as the oracle: the rest of its slice, at most 2048 instructions at 4 MHz (611 PIT counts) */
        uint64_t t = next_event();
        if (t > now + POLL_SLICE)
            t = now + POLL_SLICE;
        if (cfg.mode == PC_INTERACTIVE && pc_wall_wait)
            pc_wall_wait(t);
        if (t > now)
            now = t;
        syncs_since_event = 0;
        return;
    }
    now += cfg.sync_cost;
    if (cfg.mode == PC_INTERACTIVE && pc_wall_wait)
        pc_wall_wait(now);
}

static void sync_poll(int polling)
{
    if (cfg.mode == PC_REPLAY)          /* not an event the oracle counts: nothing happens */
        return;
    if (!isr_depth)
        sync_count++;
    advance(polling);
    events();
}

/* debugging: EOB_TRACE=lo:hi lists the replay's events lo..hi on stderr, as tools/oracle/schedule.py does */
static uint64_t trace_lo = 1, trace_hi;
static uint64_t opl_log_lo = 1, opl_log_hi;      /* EOB_OPL_LOG=lo:hi: the OPL data writes then */
static const char *trace_what;
static int trace_arg;

static void trace_event(const void *ra)
{
    char mod[260] = "?";
    uintptr_t base = 0;
    if (sync_count < trace_lo || sync_count > trace_hi)
        return;
#ifdef _WIN32
    {
        HMODULE h;
        if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                               (LPCSTR)ra, &h)) {
            char *s;
            GetModuleFileNameA(h, mod, sizeof mod);
            s = strrchr(mod, '\\');
            if (s)
                memmove(mod, s + 1, strlen(s));
            base = (uintptr_t)h;
        }
        if (getenv("EOB_TRACE_BT")) {   /* debugging: the callers' return addresses (offsets in their module) */
            void *fr[12];
            USHORT k, nf = RtlCaptureStackBackTrace(1, 12, fr, NULL);
            fprintf(stderr, "bt");
            for (k = 0; k < nf; k++) {
                HMODULE m;
                if (GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                                       GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT, (LPCSTR)fr[k], &m))
                    fprintf(stderr, " %p+%lx", (void *)m, (unsigned long)((uintptr_t)fr[k] - (uintptr_t)m));
            }
            fprintf(stderr, "\n");
        }
    }
#else
    {
        Dl_info di;
        if (dladdr(ra, &di) && di.dli_fname) {
            const char *s = strrchr(di.dli_fname, '/');
            snprintf(mod, sizeof mod, "%s", s ? s + 1 : di.dli_fname);
            base = (uintptr_t)di.dli_fbase;
        }
    }
#endif
    fprintf(stderr, "trace %llu %s %x %s+%lx obs %lu\n", (unsigned long long)sync_count, trace_what, trace_arg, mod,
            (unsigned long)((uintptr_t)ra - base), replay_obs_pos());
}

/* an event the oracle's schedule counts (tools/oracle/schedule.py): an access to S, IN, OUT, INT 16h/1Ah/33h */
static void sync_event_at(int polling, const char *what, int arg, const void *ra)
{
    if (cfg.mode != PC_REPLAY) {
        sync_poll(polling);
        return;
    }
    if (isr_depth)
        return;
    group_var = NULL;                   /* any other event ends a group of accesses */
    replay_before_event(sync_count);
    sync_count++;
    if (trace_hi) {
        trace_what = what;
        trace_arg = arg;
        trace_event(ra);
    }
}
#define sync_event(p) sync_event_at((p), __func__, 0, __builtin_return_address(0))
#define sync_event_port(p, port) sync_event_at((p), __func__, (port), __builtin_return_address(0))

void pc_replay_tick(uint32_t t) { tick = t; }

void pc_replay_irq(int n, int data)
{
    if (n == 1 && data >= 0 && data < 256) {
        kbd.data = (uint8_t)data;
        kbd.full = 1;
        kbd.read_since_load = 0;
    }
    pic.irr &= (uint8_t)~(1 << n);
    pic.isr |= (uint8_t)(1 << n);
    call_handler(vectors[(pic.base + n) & 0xFF]);
}

void pc_replay_callback(int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di)
{
    PcMouseFn fn = bios_mouse_handler();
    int saved = iflag;
    if (!fn)
        return;
    in_callback = 1;
    iflag = 0;
    isr_depth++;
    fn(ax, bx, cx, dx, si, di);
    isr_depth--;
    iflag = saved;
    in_callback = 0;
}

static void api_sync(void) { sync_event(0); }

/* The accesses of the main program to one variable that the oracle counts as one event (tools/oracle/schedule.py):
   a new event starts at another variable, after any other event, when a byte of the group is read again or
   written again, or a byte read by an earlier access is written. */
#define GROUP_MAX 1024
static uint32_t group_gen = 1, access_id, rd_gen[GROUP_MAX], wr_gen[GROUP_MAX], rd_id[GROUP_MAX];

static void group_start(const void *var, const void *ra)
{
    if (cfg.mode == PC_REPLAY) {
        replay_before_event(sync_count);
        sync_count++;
        if (trace_hi) {
            trace_what = "sync";
            trace_arg = (int)(uintptr_t)var;    /* the variable, for tools that align the traces */
            trace_event(ra);
        }
    } else {
        sync_count++;
        advance(0);
        events();
    }
    group_var = var;
    group_gen++;
}

/* the open group has accessed a byte of off..off+size-1 or one next to it */
static int group_touches(size_t off, size_t size)
{
    size_t b = off ? off - 1 : 0, e = off + size + 1;
    if (e > GROUP_MAX)
        e = GROUP_MAX;
    for (; b < e; b++)
        if (rd_gen[b] == group_gen || wr_gen[b] == group_gen)
            return 1;
    return 0;
}

static void api_sync_at(const void *var, const void *p, size_t size, int kind)
{
    const void *ra = __builtin_return_address(0);
    size_t off = (size_t)((const uint8_t *)p - (const uint8_t *)var), b;
    if (isr_depth)
        return;
    access_id++;
    if (kind == 0 || off + size > GROUP_MAX) {
        group_start(NULL, ra);
        return;
    }
    if (var != group_var)
        group_start(var, ra);
    else if (!group_touches(off, size))
        group_start(var, ra);           /* elsewhere in the variable: a new event (tools/oracle/schedule.py) */
    else if (kind & 1) {
        for (b = off; b < off + size; b++)
            if (rd_gen[b] == group_gen || wr_gen[b] == group_gen) {
                group_start(var, ra);
                break;
            }
    }
    if (kind & 1)
        for (b = off; b < off + size; b++) {
            rd_gen[b] = group_gen;
            rd_id[b] = access_id;
        }
    if (kind & 2) {
        for (b = off; b < off + size; b++)
            if (wr_gen[b] == group_gen || (rd_gen[b] == group_gen && rd_id[b] != access_id)) {
                group_start(var, ra);
                break;
            }
        for (b = off; b < off + size; b++)
            wr_gen[b] = group_gen;
    }
}
static void api_dos_call(void) { sync_poll(0); }
static int api_in_isr(void) { return isr_depth; }

static int is_poll_port(uint16_t p)
{
    return p == 0x3DA || p == 0x3BA || p == 0x40 || p == 0x41 || p == 0x42 || p == 0x60 || p == 0x64;
}

static uint8_t port_in(uint16_t port)
{
    if (port == 0x20 || port == 0x21 || port == 0xA0 || port == 0xA1)
        return pic_in(port);
    if (port >= 0x40 && port <= 0x42)
        return pit_in(port);
    if (port == 0x60 || port == 0x61 || port == 0x64)
        return kbd_in(port);
    if ((port >= 0x3C0 && port < 0x3D0) || port == 0x3D4 || port == 0x3D5 || port == 0x3DA || port == 0x3B4 ||
        port == 0x3B5 || port == 0x3BA)
        return vga_in(port);
    if (port == 0x388)
        return opl_status;
    if (port == 0x389)
        return 0xFF;
    pc_log("in from unknown port %03Xh", port);
    return 0xFF;
}

static void port_out(uint16_t port, uint8_t v)
{
    if (port == 0x20 || port == 0x21 || port == 0xA0 || port == 0xA1)
        pic_out(port, v);
    else if (port >= 0x40 && port <= 0x43)
        pit_out(port, v);
    else if (port == 0x61)
        kbd.port61 = v;
    else if ((port >= 0x3C0 && port < 0x3D0) || port == 0x3D4 || port == 0x3D5 || port == 0x3B4 || port == 0x3B5)
        vga_out(port, v);
    else if (port == 0x388 || port == 0x389)
        opl_out(port, v);
    else if (video_out(port, v))        /* the CGA's and the Tandy's display registers (video.c) */
        ;
    else if (port == 0xC0)              /* the Tandy's sound chip: not played (docs/9c-phase8.md section 4.3) */
        ;
    else
        pc_log("out %02Xh to unknown port %03Xh", v, port);
}

static uint8_t api_inb(uint16_t port)
{
    uint8_t v;
    int polling = 0;
    if (!isr_depth && is_poll_port(port)) {
        if (port == poll_port)
            polling = ++poll_count % POLL_SKIP == 0;    /* every POLL_SKIPth: a loop counting reads (retrace
                                                           calibration, 10000 of 3DAh) is not a slice each */
        else {
            poll_port = port;
            poll_count = 0;
        }
    } else
        poll_port = -1;
    sync_event_port(polling, port);
    v = port_in(port);
    if (cfg.mode == PC_REPLAY && !isr_depth) {
        uint32_t r;
        if (replay_port(port, &r))
            v = (uint8_t)r;
    }
    return v;
}

static void api_outb(uint16_t port, uint8_t v)
{
    poll_port = -1;
    sync_event_port(0, port | v << 16);   /* the value too, for the trace (EOB_TRACE: VVPPPP) */
    if (cfg.mode == PC_REPLAY && (port == 0x388 || port == 0x389))
        replay_opl(port, v);
    if (port == 0x389 && sync_count >= opl_log_lo && sync_count <= opl_log_hi)
        fprintf(stderr, "opl %llu %s %02x %02x\n", (unsigned long long)sync_count, isr_depth ? "isr" : "main",
                opl_idx, v);
    port_out(port, v);
}

static uint16_t api_inw(uint16_t port)
{
    uint8_t lo;
    uint16_t v;
    sync_event(0);
    lo = port_in(port);
    v = (uint16_t)(lo | (port_in((uint16_t)(port + 1)) << 8));
    if (cfg.mode == PC_REPLAY && !isr_depth) {
        uint32_t r;
        if (replay_port(port, &r))
            v = (uint16_t)r;
    }
    return v;
}

static void api_outw(uint16_t port, uint16_t v)
{
    sync_event(0);
    if (cfg.mode == PC_REPLAY && (port == 0x388 || port == 0x389))
        replay_opl(port, (uint8_t)v);
    port_out(port, (uint8_t)v);
    port_out((uint16_t)(port + 1), (uint8_t)(v >> 8));
}

static void api_cli(void)
{
    sync_poll(0);
    iflag = 0;
}

static void api_sti(void)
{
    sync_poll(0);
    iflag = 1;
    events();
}

static PcHandler api_getvect(int n)
{
    sync_poll(0);                       /* DOS 35h */
    return vectors[n & 0xFF];
}

static void api_setvect(int n, PcHandler h)
{
    sync_event(0);                      /* DOS 25h: a counted event (what a delivery runs changes) */
    vectors[n & 0xFF] = h ? h : bios_default_vector(n & 0xFF);
    vec_set[n & 0xFF] = h != NULL && h != bios_default_vector(n & 0xFF);
}

int pc_vector_is_default(int n) { return !vec_set[n & 0xFF]; }

/* a software interrupt: the program's own handler, or the BIOS's and DOS's services */
static void api_intr(int n, PcRegs *r)
{
    poll_port = -1;
    n &= 0xFF;
    if (n == 0x16 || n == 0x1A || n == 0x33)
        sync_event_port(0, n);
    else
        sync_poll(0);
    r->cflag = 0;
    if (vec_set[n]) {
        pc_log("INT %02Xh to the program's handler (registers not passed)", n);
        pc_call_vector(n);
        return;
    }
    if (n == 0x21 || n == 0x20) {
        if (!dos_int21(r))
            pc_log("unhandled INT 21h AH=%02Xh", r->ax >> 8);
        return;
    }
    if (!bios_int(n, r))
        pc_log("unhandled INT %02Xh AX=%04Xh", n, r->ax);
}

/* a blocking BIOS or DOS call waits for the next event (a key comes with IRQ1) */
void pc_wait_event(void)
{
    if (cfg.mode == PC_REPLAY && isr_depth)
        pc_fatal("replay: a blocking BIOS call inside an interrupt handler");
    sync_event(1);                      /* the oracle runs the INT again: one more event */
}

static void api_mouse_handler(int mask, PcMouseFn fn)
{
    sync_event(0);                      /* INT 33h function 0Ch */
    bios_mouse_set_handler(mask, fn);
}

void pc_queue_callback(PcMouseFn fn, int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di)
{
    int nt = (cb_tail + 1) % CB_Q;
    if (cfg.mode == PC_REPLAY)          /* the schedule calls the routine */
        return;
    if (nt == cb_head)
        return;
    cbq[cb_tail].fn = fn;
    cbq[cb_tail].ax = ax; cbq[cb_tail].bx = bx; cbq[cb_tail].cx = cx;
    cbq[cb_tail].dx = dx; cbq[cb_tail].si = si; cbq[cb_tail].di = di;
    cb_tail = nt;
}

void pc_mouse(int x, int y, int buttons) { bios_mouse_event(x, y, buttons); }

/* ---- files and process ---------------------------------------------------------------------------------- */
static int api_open(const char *name, int mode) { sync_poll(0); return dos_open(name, mode); }
static int api_create(const char *name) { sync_poll(0); return dos_create(name); }
static int32_t api_read(int h, void *buf, uint32_t n) { sync_poll(0); return dos_read(h, buf, n); }
static int32_t api_write(int h, const void *buf, uint32_t n) { sync_poll(0); return dos_write(h, buf, n); }
static int32_t api_seek(int h, int32_t off, int whence) { sync_poll(0); return dos_seek(h, off, whence); }
static int api_close(int h) { sync_poll(0); return dos_close(h); }
static int api_unlink(const char *name) { sync_poll(0); return dos_unlink(name); }
static int api_truncate(int h) { sync_poll(0); return dos_truncate(h); }
static long api_file_size(const char *name) { return dos_file_size(name); }

static void api_exec(const char *path, const char *tail)
{
    snprintf(pc_next_program, sizeof pc_next_program, "%s", path);
    snprintf(pc_next_tail, sizeof pc_next_tail, "%s", tail ? tail : "");
}

static void api_console(const char *s, size_t n) { bios_write_text(s, n); }
static void api_fatal(const char *msg) { pc_fatal("%s", msg); }
static void api_log(const char *msg) { pc_log("%s", msg); }
static uint32_t api_dos_time(int which)
{
    uint32_t v;
    if (cfg.mode == PC_REPLAY && replay_dos_time(which, &v))
        return v;
    return dos_time(which);
}

static void api_set_state(size_t (*fn)(uint8_t *buf, size_t cap)) { replay_set_state(fn); }

/* the running program's state for the inspector (src/inspect/inspect.c) */
static size_t (*inspect_fn)(uint8_t *buf, size_t cap);
static const PcStateVar *inspect_vars;
static void api_set_inspect(const PcStateVar *v, size_t (*fn)(uint8_t *buf, size_t cap))
{
    inspect_vars = v;
    inspect_fn = fn;
}
const PcStateVar *pc_inspect_vars(void) { return inspect_fn ? inspect_vars : NULL; }
size_t pc_inspect_read(uint8_t *buf, size_t cap) { return inspect_fn ? inspect_fn(buf, cap) : 0; }
static int (*inspect_write_fn)(const char *name, uint32_t off, const uint8_t *src, uint32_t n);
static void api_set_inspect_write(int (*fn)(const char *name, uint32_t off, const uint8_t *src, uint32_t n))
{
    inspect_write_fn = fn;
}
int pc_inspect_write(const char *name, uint32_t off, const uint8_t *src, uint32_t n)
{
    return inspect_fn && inspect_write_fn ? inspect_write_fn(name, off, src, n) : -1;
}

/* the game's safe points (PcApi.hook): the host's (docs/9c-phase8.md section 4.6) */
void (*pc_on_hook)(int id);
static void api_hook(int id)
{
    if (pc_on_hook)
        pc_on_hook(id);
}

void pc_program_ended(void)
{
    int n;
    for (n = 0; n < 256; n++)
        if (vec_set[n]) {
            pc_log("vector %02Xh left set by the program: back to the BIOS's", n);
            vectors[n] = bios_default_vector(n);
            vec_set[n] = 0;
        }
    bios_mouse_set_handler(0, NULL);
    replay_set_state(NULL);
    inspect_fn = NULL;
    inspect_vars = NULL;
    inspect_write_fn = NULL;
    cb_head = cb_tail = 0;
    in_callback = 0;
    iflag = 1;
    dos_close_all();
}

/* the PC gone, as before pc_init: a host that runs it more than once (EOB3's, for CHGEN) starts it afresh */
void pc_shutdown(void)
{
    pc_program_ended();
    free(mem);
    mem = NULL;
    tick = frame = 0;
    retrace_until = 0;
    isr_depth = 0;
    group_var = NULL;
    sync_count = 0;
    poll_port = -1;
    poll_count = 0;
    syncs_since_event = 0;
    opl_idx = opl_status = 0;
    pc_next_program[0] = pc_next_tail[0] = 0;
}

static PcApi api;

const PcApi *pc_api(void) { return &api; }

void pc_init(const PcConfig *c)
{
    int n;
    uint32_t clock_ticks;
    cfg = *c;
    if (!cfg.sync_cost)
        cfg.sync_cost = 8;
    if (getenv("EOB_TRACE")) {
        unsigned long long lo = 0, hi = 0;
        sscanf(getenv("EOB_TRACE"), "%llu:%llu", &lo, &hi);
        trace_lo = lo;
        trace_hi = hi;
    }
    if (getenv("EOB_OPL_LOG")) {
        unsigned long long lo = 0, hi = 0;
        sscanf(getenv("EOB_OPL_LOG"), "%llu:%llu", &lo, &hi);
        opl_log_lo = lo;
        opl_log_hi = hi;
    }
    pc_log_level = cfg.log_level;
    mem = (uint8_t *)calloc(1, PC_MEM_SIZE);
    if (!mem)
        pc_fatal("no memory for the arena");
    pic.imr = 0xB8;
    pic.base = 0x08;
    pic.slave_imr = 0xFF;
    for (n = 0; n < 3; n++) {
        pit[n].div = 0;
        pit[n].mode = 3;
        pit[n].access = 3;
    }
    now = 0;
    period_start = 0;
    next_irq0 = pit_divisor(0);
    next_vsync = 0;
        pc_vga.dac_dirty = 1;
    pc_vga.seq[4] = 0x0E;
    pc_vga.misc = 0x63;
    pc_vga.mode = 3;
    vga.pel_mask = 0xFF;
    for (n = 0; n < 256; n++) {
        vectors[n] = bios_default_vector(n);
        vec_set[n] = 0;
    }
    clock_ticks = (uint32_t)(((uint64_t)(cfg.hour * 3600 + cfg.minute * 60 + cfg.second) * PIT_HZ) / 65536u);
    bios_init(cfg.mouse, clock_ticks);
    dos_init(&cfg);

    api.version = PC_API_VERSION;
    api.mem = mem;
    api.sync = api_sync;
    api.in_isr = api_in_isr;
    api.inb = api_inb;
    api.outb = api_outb;
    api.inw = api_inw;
    api.outw = api_outw;
    api.cli = api_cli;
    api.sti = api_sti;
    api.getvect = api_getvect;
    api.setvect = api_setvect;
    api.vector_is_default = pc_vector_is_default;
    api.intr = api_intr;
    api.mouse_handler = api_mouse_handler;
    api.open = api_open;
    api.create = api_create;
    api.read = api_read;
    api.write = api_write;
    api.seek = api_seek;
    api.close = api_close;
    api.unlink = api_unlink;
    api.truncate = api_truncate;
    api.file_size = api_file_size;
    api.exec = api_exec;
    api.console = api_console;
    api.fatal = api_fatal;
    api.log = api_log;
    api.dos_time = api_dos_time;
    api.set_state = api_set_state;
    api.dos_call = api_dos_call;
    api.sync_at = api_sync_at;
    api.set_inspect = api_set_inspect;
    api.set_inspect_write = api_set_inspect_write;
    api.hook = api_hook;
    api.vmem_load = video_vmem_load;
    api.vmem_store = video_vmem_store;
}
