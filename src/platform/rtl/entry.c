/* SPDX-License-Identifier: GPL-3.0-or-later */
/* entry.c: the program library's entry and the process (exit, atexit, exec), the PC's instructions as Borland's
   dos.h names them (ports, interrupts, vectors), the real-mode addresses, the BIOS calls of bios.h, the drive and
   directory calls of dir.h, time() (docs/98-phase4.md sections 4.1, 4.3, 4.5). */
#include <stdio.h>
#include <string.h>
#include "rtl.h"

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

const PcApi *rtl_pc;

/* the program's globals of Borland's library (lowered names: int -> short) */
B16 bc_argc;
char **bc_argv;
BU16 bc_psp = 0x0800;

/* the program (tools/port/build.py generates these: the program's main is dt_main, dt.h) */
int dt_main(int argc, char **argv);
extern const uint16_t dt_prog_heap_seg;         /* the first paragraph of the far heap, as in the original */
extern const uint8_t dt_prog_overlays;          /* linked with Borland's overlay manager */

static void exit_events(void);
static jmp_buf exit_jmp;
static int exit_status;
static void (*atexit_fns[32])(void);
static int atexit_count;

void rtl_fatal(const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    rtl_pc->fatal(buf);
}

void rtl_log(const char *fmt, ...)
{
    char buf[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    rtl_pc->log(buf);
}

void rtl_dos_sync(void)
{
    rtl_pc->dos_call();
}

/* The program's PSP and its memory block's MCB, as the oracle's DOS builds them (tools/oracle/dos.py): the block
   runs to A000h (EOB2's main reads its size from the MCB), the command tail at 80h. */
static void build_psp(int argc, char **argv)
{
    uint8_t *mcb = RTL_MEM + ((uint32_t)(bc_psp - 1) << 4);
    uint8_t *psp = RTL_MEM + ((uint32_t)bc_psp << 4);
    uint16_t size = (uint16_t)(0xA000 - bc_psp);
    int i, n = 0;

    mcb[0] = 'Z';
    mcb[1] = (uint8_t)bc_psp;
    mcb[2] = (uint8_t)(bc_psp >> 8);
    mcb[3] = (uint8_t)size;
    mcb[4] = (uint8_t)(size >> 8);
    memset(psp, 0, 256);
    psp[0] = 0xCD;
    psp[1] = 0x20;
    psp[2] = 0x00;
    psp[3] = 0xA0;
    psp[0x16] = (uint8_t)bc_psp;
    psp[0x17] = (uint8_t)(bc_psp >> 8);
    psp[0x2C] = 0x01;                   /* the environment at 0701h */
    psp[0x2D] = 0x07;
    psp[0x50] = 0xCD;
    psp[0x51] = 0x21;
    psp[0x52] = 0xCB;
    for (i = 1; i < argc && n < 126; i++) {
        size_t k, len = strlen(argv[i]);
        psp[0x81 + n++] = ' ';
        for (k = 0; k < len && n < 126; k++)
            psp[0x81 + n++] = (uint8_t)argv[i][k];
    }
    psp[0x80] = (uint8_t)n;
    psp[0x81 + n] = 13;
}

/* a safe point of the game's code (derived/port/<game>/hooks.tsv, put there by tools/port/build.py; PcApi.hook) */
void rtl_hook(int16_t id)
{
    rtl_pc->hook(id);
}

/* a hook of kind `skip`: not 0 when the host wants the function left out */
int16_t rtl_skip(int16_t id)
{
    return (int16_t)rtl_pc->hook(id);
}

EXPORT int dt_program_run(const PcApi *api, int argc, char **argv)
{
    if (api->version != PC_API_VERSION)
        return 255;
    rtl_pc = api;
    rtl_writable_data((void *)dt_program_run);
    api->set_state(rtl_state_bytes);
    api->set_inspect(rtl_inspect_vars(), rtl_inspect_bytes);
    api->set_inspect_write(rtl_inspect_write);
    bc_argc = (B16)argc;
    bc_argv = argv;
    atexit_count = 0;
    build_psp(argc, argv);
    rtl_heap_init(dt_prog_heap_seg, 0xA000);
    rtl_files_init();
    if (setjmp(exit_jmp) == 0) {
        exit_status = 0;
        dt_main(argc, argv) ;
        /* main returned: Borland's C0 calls exit with main's value; the game's mains return nothing useful */
        exit_status = 0;
        while (atexit_count > 0)
            atexit_fns[--atexit_count]();
        exit_events();
    }
    rtl_files_close_all();
    return exit_status;
}

/* What Borland's exit does after the atexit functions that the oracle counts (section 4.6): the overlay manager's
   exit (__OVREXIT, from the #pragma exit table) sets INT 3Fh back, and C0's _restorezero INT 0, 4, 5 and 6: one
   sync event each (DOS 25h). */
static void exit_events(void)
{
    int k;
    if (dt_prog_overlays)
        rtl_pc->sync();
    for (k = 0; k < 4; k++)
        rtl_pc->sync();
}

void bc_exit(B16 status)
{
    while (atexit_count > 0)
        atexit_fns[--atexit_count]();
    exit_events();
    exit_status = (uint8_t)status;
    longjmp(exit_jmp, 1);
}

B16 bc_atexit(void (*fn)(void))
{
    if (atexit_count >= 32)
        return 1;
    atexit_fns[atexit_count++] = fn;
    return 0;
}

/* execl(path, arg0, arg1, ..., NULL): the program is replaced by path (P_OVERLAY): the host loads it after this
   program's library has returned (section 4.5). The command tail is the arguments after arg0, blank-separated. */
B16 bc_execl(char *path, char *arg0, ...)
{
    char tail[128];
    size_t n = 0;
    va_list ap;
    char *a;
    (void)arg0;
    tail[0] = 0;
    va_start(ap, arg0);
    for (;;) {
        uintptr_t slot = va_arg(ap, uintptr_t);
        size_t k;
        if ((uint32_t)slot == 0)        /* the list's end: a 0 that may come as a 16-bit int */
            break;
        a = (char *)slot;
        k = strlen(a);
        if (n + k + 2 >= sizeof tail)
            break;
        tail[n++] = ' ';
        memcpy(tail + n, a, k);
        n += k;
        tail[n] = 0;
    }
    va_end(ap);
    if (rtl_pc->file_size(path) < 0)
        return -1;                      /* ENOENT: the original returns to the caller */
    rtl_pc->exec(path, tail);
    exit_status = 0;
    longjmp(exit_jmp, 2);
}

/* ---- the PC's instructions ------------------------------------------------------------------------------- */
uint8_t bc_inportb(B16 port) { return rtl_pc->inb((uint16_t)port); }
B16 bc_inport(B16 port) { return (B16)rtl_pc->inw((uint16_t)port); }
void bc_outportb(B16 port, uint8_t v) { rtl_pc->outb((uint16_t)port, v); }
void bc_outport(B16 port, B16 v) { rtl_pc->outw((uint16_t)port, (uint16_t)v); }
void bc_disable(void) { rtl_pc->cli(); }
void bc_enable(void) { rtl_pc->sti(); }
void dt_sync(void) { rtl_pc->sync(); }
void dt_sync_at(const void *var, const void *p, size_t size, int8_t kind) { rtl_pc->sync_at(var, p, size, kind); }
/* DT_TOUCH (dt.h): through a null pointer the original writes the interrupt vector table, a sync event */
void dt_touch(const void *p)
{
    if (!p)
        rtl_pc->sync();
}

typedef void (*Vec)(void);
/* INT 3Fh is the overlay manager's: its vector points at the manager's code in the program, and EOB2's initSystem
   patches those bytes (the entry made callable, a retf at 65h). The platform has no overlay manager, so while the
   vector is the default, getvect gives this writable stand-in for the code, and setvect of it is the default. */
static uint8_t ovr_int3f_code[0x80];

Vec bc_getvect(B16 n)
{
    Vec v = rtl_pc->getvect(n & 0xFF);
    if ((n & 0xFF) == 0x3F && rtl_pc->vector_is_default && rtl_pc->vector_is_default(0x3F))
        return (Vec)(void *)ovr_int3f_code;
    return v;
}

void bc_setvect(B16 n, Vec h)
{
    if ((void *)h == (void *)ovr_int3f_code)
        h = NULL;
    rtl_pc->setvect(n & 0xFF, h);
}

/* union REGS and struct SREGS as lowered: eight and four unsigned shorts */
typedef struct { BU16 ax, bx, cx, dx, si, di, cflag, flags; } Regs16;
typedef struct { BU16 es, cs, ss, ds; } SRegs16;

static B16 do_int(int n, const Regs16 *in, Regs16 *out, SRegs16 *s)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = in->ax; r.bx = in->bx; r.cx = in->cx; r.dx = in->dx; r.si = in->si; r.di = in->di;
    r.es = s ? s->es : 0;
    r.ds = s ? s->ds : 0;
    rtl_pc->intr(n & 0xFF, &r);
    out->ax = r.ax; out->bx = r.bx; out->cx = r.cx; out->dx = r.dx; out->si = r.si; out->di = r.di;
    out->cflag = r.cflag & 1;
    out->flags = r.flags;
    if (s) {
        s->es = r.es;
        s->ds = r.ds;
    }
    return (B16)r.ax;
}

B16 bc_int86(B16 n, Regs16 *in, Regs16 *out) { return do_int(n, in, out, NULL); }
B16 bc_int86x(B16 n, Regs16 *in, Regs16 *out, SRegs16 *s) { return do_int(n, in, out, s); }
B16 bc_intdos(Regs16 *in, Regs16 *out) { return do_int(0x21, in, out, NULL); }
B16 bc_intdosx(Regs16 *in, Regs16 *out, SRegs16 *s) { return do_int(0x21, in, out, s); }

void bc_geninterrupt(B16 n)
{
    Regs16 r;
    memset(&r, 0, sizeof r);
    do_int(n, &r, &r, NULL);
}

void bc_segread(SRegs16 *s)
{
    s->es = s->ds = s->ss = 0;
    s->cs = 0;
}

void dt_mouse_handler(B16 mask, PcMouseFn fn) { rtl_pc->mouse_handler(mask, fn); }
/* the EGA's planes (dtpc.h DT_VGET, DT_VPUT; docs/9c-phase8.md section 4.3): no sync event, as a memory access */
int16_t dt_mem_top(uint16_t seg) { return (int16_t)rtl_heap_set_top(seg); }
uint8_t dt_vmem_load(uint16_t seg, uint16_t off, uint8_t plain) { return rtl_pc->vmem_load(seg, off, plain); }
void dt_vmem_store(uint16_t seg, uint16_t off, uint8_t v) { rtl_pc->vmem_store(seg, off, v); }

B32 dt_overlay_size(char *path)
{
    rtl_dos_sync();                     /* DOS 4B03h */
    return (B32)rtl_pc->file_size(path);
}

/* the critical error handler: the platform's DOS never raises INT 24h */
static void *harderr_fn;
void bc_harderr(void *fn) { harderr_fn = fn; }
void bc_hardresume(B16 ax) { (void)ax; rtl_fatal("hardresume outside a critical error"); }
void bc_hardretn(B16 r) { (void)r; rtl_fatal("hardretn outside a critical error"); }

/* Borland's delay() (lib_delay.asm), access for access, as the schedule check counts them: the time as the BIOS's
   tick count (0:046Ch) above the PIT's channel 0 counted up (its latched count inverted), the tick taken one further
   when IRQ0 is pending and the count has just wrapped; 1193 counts a millisecond. */
static uint32_t delay_now(void)
{
    uint8_t irr, mask, lo, hi;
    uint16_t bx, dx;
    const uint8_t *ticks = RTL_MEM + 0x46C;
    rtl_pc->outb(0x20, 0x0A);           /* the PIC's IRR next */
    rtl_pc->outb(0x43, 0x00);           /* latch channel 0 */
    irr = rtl_pc->inb(0x20);
    lo = rtl_pc->inb(0x40);
    hi = rtl_pc->inb(0x40);
    bx = (uint16_t)~(lo | hi << 8);
    mask = rtl_pc->inb(0x21);
    rtl_pc->outb(0x21, 0xFF);
    rtl_pc->sync_at(ticks, ticks, 2, 1);
    dx = (uint16_t)(ticks[0] | ticks[1] << 8);
    rtl_pc->outb(0x21, mask);
    if ((irr & 1) && bx <= 0xFF)
        dx++;
    return (uint32_t)dx << 16 | bx;
}

void bc_delay(BU16 ms)
{
    uint32_t end = delay_now() + (uint32_t)ms * 0x4A9u;
    while (delay_now() < end)
        ;
}

void bc_sound(BU16 freq)
{
    uint16_t div;
    if (freq <= 18)
        return;
    div = (uint16_t)(1193181u / freq);
    rtl_pc->outb(0x43, 0xB6);
    rtl_pc->outb(0x42, (uint8_t)div);
    rtl_pc->outb(0x42, (uint8_t)(div >> 8));
    rtl_pc->outb(0x61, rtl_pc->inb(0x61) | 3);
}

void bc_nosound(void) { rtl_pc->outb(0x61, rtl_pc->inb(0x61) & 0xFC); }

/* ---- real-mode addresses (section 4.1) ------------------------------------------------------------------ */
int rtl_in_arena(const void *p)
{
    const uint8_t *b = (const uint8_t *)p;
    return b >= RTL_MEM && b < RTL_MEM + PC_MEM_SIZE;
}

void *rtl_lin(uint32_t lin)
{
    if (lin >= PC_MEM_SIZE)
        rtl_fatal("real-mode address %06x outside the arena", lin);
    return RTL_MEM + lin;
}

uint32_t rtl_linear(const void *p, const char *what)
{
    if (!rtl_in_arena(p))
        rtl_fatal("%s of a pointer outside the real-mode arena (%p)", what, p);
    return (uint32_t)((const uint8_t *)p - RTL_MEM);
}

void *dt_mk_fp(BU16 seg, BU16 off) { return RTL_MEM + ((uint32_t)seg << 4) + off; }
void *dt_fp(BU16 seg, BU16 off) { return RTL_MEM + ((uint32_t)seg << 4) + off; }

BU16 dt_fp_seg(void *p)
{
    if (!p)
        return 0;
    return (BU16)(rtl_linear(p, "FP_SEG") >> 4);
}

BU16 dt_fp_off(void *p)
{
    if (!p)
        return 0;
    return (BU16)(rtl_linear(p, "FP_OFF") & 15);
}

/* ---- bios.h --------------------------------------------------------------------------------------------- */
B16 bc_biosequip(void) { Regs16 r = {0}; return do_int(0x11, &r, &r, NULL); }
B16 bc_biosmemory(void) { Regs16 r = {0}; return do_int(0x12, &r, &r, NULL); }

B16 bc_bioskey(B16 cmd)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = (uint16_t)((cmd & 0xFF) << 8);
    rtl_pc->intr(0x16, &r);
    if ((cmd & 0xFF) == 1 && (r.flags & 0x40))
        return 0;                       /* ZF: no key */
    if ((cmd & 0xFF) == 2)
        return r.ax & 0xFF;
    return (B16)r.ax;
}

B32 bc_biostime(B16 cmd, B32 t)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = (uint16_t)((cmd & 0xFF) << 8);
    r.cx = (uint16_t)((uint32_t)t >> 16);
    r.dx = (uint16_t)t;
    rtl_pc->intr(0x1A, &r);
    return (B32)(((uint32_t)r.cx << 16) | r.dx);
}

/* ---- dir.h ---------------------------------------------------------------------------------------------- */
static uint8_t cur_disk = 2;            /* C: */

B16 bc_getdisk(void)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = 0x1900;
    rtl_pc->intr(0x21, &r);
    cur_disk = r.ax & 0xFF;
    return cur_disk;
}

B16 bc_setdisk(B16 d)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = 0x0E00;
    r.dx = (uint16_t)d;
    rtl_pc->intr(0x21, &r);
    return r.ax & 0xFF;
}

char *bc_getcwd(char *buf, B16 len)
{
    rtl_dos_sync();                     /* DOS 47h */
    if (len < 4)
        return NULL;
    strcpy(buf, "C:\\");
    return buf;
}

B16 bc_chdir(char *path)
{
    (void)path;
    rtl_dos_sync();                     /* DOS 3Bh */
    return 0;
}

/* ---- time.h: Borland's time() with its default zone (TZ unset: EST5EDT, US daylight rules) --------------- */
static int is_dst(int year, int yday, int hour)
{
    /* first Sunday of April (last Sunday before 1987) at 2:00 to the last Sunday of October at 1:00 */
    static const int mdays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    int leap = (year % 4) == 0, i, start, end, apr1 = 0, oct31 = 0, wd;
    long days = 0;
    for (i = 1970; i < year; i++)
        days += (i % 4) ? 365 : 366;
    for (i = 0; i < 3; i++)
        apr1 += mdays[i] + (i == 1 && leap);
    for (i = 0; i < 9; i++)
        oct31 += mdays[i] + (i == 1 && leap);
    oct31 += 30;
    wd = (int)((days + apr1 + 4) % 7);          /* 1970-01-01 was a Thursday (4) */
    if (year >= 1987)
        start = apr1 + (7 - wd) % 7;
    else {
        int apr30 = apr1 + 29;
        start = apr30 - (int)((days + apr30 + 4) % 7);
    }
    wd = (int)((days + oct31 + 4) % 7);
    end = oct31 - wd;
    if (yday > start && yday < end)
        return 1;
    if (yday == start)
        return hour >= 2;
    if (yday == end)
        return hour < 1;
    return 0;
}

B32 bc_time(B32 *t)
{
    static const int mdays[12] = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31};
    uint32_t d, tm;
    int year, mon, day, hour, min, sec, i, yday;
    long days = 0;
    int32_t v;
    rtl_dos_sync();                     /* DOS 2Ah */
    d = rtl_pc->dos_time(0);
    rtl_dos_sync();                     /* DOS 2Ch */
    tm = rtl_pc->dos_time(1);
    year = (int)(d >> 16); mon = (d >> 8) & 0xFF; day = d & 0xFF;
    hour = tm >> 24; min = (tm >> 16) & 0xFF; sec = (tm >> 8) & 0xFF;
    for (i = 1970; i < year; i++)
        days += (i % 4) ? 365 : 366;
    yday = day - 1;
    for (i = 0; i < mon - 1; i++)
        yday += mdays[i] + (i == 1 && (year % 4) == 0);
    days += yday;
    v = (int32_t)(days * 86400L + hour * 3600L + min * 60L + sec + 18000L);
    if (is_dst(year, yday, hour))
        v -= 3600;
    if (t)
        *t = v;
    return v;
}

/* ---- Borland's overlay manager (VROOMM), replaced: the native programs have no overlays (section 4.4). The
   game's C names its file handle (closed before EXEC) and its EMS and extended memory calls (EOB2). ---------- */
B16 _OvrDosHandle = -1;
B16 _OvrInitEms(BU16 handle, BU16 first, BU16 pages) { (void)handle; (void)first; (void)pages; return 0; }
B16 _OvrInitExt(BU32 start, BU32 length) { (void)start; (void)length; return 0; }
