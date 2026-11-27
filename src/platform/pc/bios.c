/* SPDX-License-Identifier: GPL-3.0-or-later */
/* bios.c: the PC's BIOS as the oracle's (tools/oracle/bios.py, docs/93-hle.md section 4): the data area, INT 08h
   and 09h (the timer and keyboard interrupts the game chains to), 10h video (text console and mode 13h, the DAC),
   11h, 12h, 15h, 16h keyboard, 1Ah clock, 33h the mouse driver (its position in the driver's 640x200 screen). */
#include <stdio.h>
#include <string.h>
#include "pc.h"

void pc_wait_event(void);
void pc_queue_callback(PcMouseFn fn, int16_t ax, int16_t bx, int16_t cx, int16_t dx, int16_t si, int16_t di);

#define BDA 0x400u
#define TEXT 0xB8000u
#define VGA 0xA0000u

static uint8_t *m;
static int shift_state, e0;
static uint16_t ascii[128][2];

static uint16_t rw(uint32_t a) { return (uint16_t)(m[a] | (m[a + 1] << 8)); }
static void ww(uint32_t a, uint16_t v) { m[a] = (uint8_t)v; m[a + 1] = (uint8_t)(v >> 8); }

/* ---- the default 256-colour DAC (as INT 10h mode 13h loads it; hw.py _vga_default_palette) --------------- */
uint8_t pc_vga_default_dac_buf[768];

static void build_default_dac(uint8_t *pal)
{
    static const uint8_t ega[16][3] = {{0, 0, 0}, {0, 0, 42}, {0, 42, 0}, {0, 42, 42}, {42, 0, 0}, {42, 0, 42},
        {42, 21, 0}, {42, 42, 42}, {21, 21, 21}, {21, 21, 63}, {21, 63, 21}, {21, 63, 63}, {63, 21, 21},
        {63, 21, 63}, {63, 63, 21}, {63, 63, 63}};
    static const uint8_t grey[16] = {0, 5, 8, 11, 14, 17, 20, 24, 28, 32, 36, 40, 45, 50, 56, 63};
    static const uint8_t levels[9][5] = {{0, 16, 31, 47, 63}, {31, 39, 47, 55, 63}, {45, 49, 54, 58, 63},
        {0, 7, 14, 21, 28}, {14, 17, 21, 24, 28}, {20, 22, 24, 26, 28}, {0, 4, 8, 12, 16}, {8, 10, 12, 14, 16},
        {11, 12, 13, 15, 16}};
    int n = 0, i, l;
    for (i = 0; i < 16; i++, n++)
        memcpy(pal + n * 3, ega[i], 3);
    for (i = 0; i < 16; i++, n++)
        pal[n * 3] = pal[n * 3 + 1] = pal[n * 3 + 2] = grey[i];
    for (l = 0; l < 9; l++) {
        const uint8_t *up = levels[l];
        uint8_t lo = up[0], hi = up[4], down[5];
        for (i = 0; i < 5; i++)
            down[i] = up[4 - i];
#define PUT(r, g, b) (pal[n * 3] = (r), pal[n * 3 + 1] = (g), pal[n * 3 + 2] = (b), n++)
        for (i = 0; i < 4; i++) PUT(up[i], lo, hi);
        for (i = 0; i < 4; i++) PUT(hi, lo, down[i]);
        for (i = 0; i < 4; i++) PUT(hi, up[i], lo);
        for (i = 0; i < 4; i++) PUT(down[i], hi, lo);
        for (i = 0; i < 4; i++) PUT(lo, hi, up[i]);
        for (i = 0; i < 4; i++) PUT(lo, down[i], hi);
#undef PUT
    }
    while (n < 256) {
        pal[n * 3] = pal[n * 3 + 1] = pal[n * 3 + 2] = 0;
        n++;
    }
}

/* ---- the keyboard's ASCII table (bios.py ASCII, from the replay's key table) --------------------------- */
static void build_ascii(void)
{
    static const char *rows[4] = {"1234567890-=", "qwertyuiop[]", "asdfghjkl;'`", "\\zxcvbnm,./"};
    static const int starts[4] = {0x02, 0x10, 0x1E, 0x2B};
    static const char *shifted = "!@#$%^&*()_+";
    static const char *upper = "QWERTYUIOP{}ASDFGHJKL:\"~|ZXCVBNM<>?";
    static const char *lower = "qwertyuiop[]asdfghjkl;'`\\zxcvbnm,./";
    int r, i;
    memset(ascii, 0, sizeof ascii);
    for (r = 0; r < 4; r++)
        for (i = 0; rows[r][i]; i++) {
            int sc = starts[r] + i;
            char ch = rows[r][i];
            ascii[sc][0] = (uint8_t)ch;
            if (ch >= 'a' && ch <= 'z' && !ascii[sc][1])
                ascii[sc][1] = (uint8_t)(ch - 32);
        }
    for (i = 0; shifted[i]; i++)
        ascii[0x02 + i][1] = (uint8_t)shifted[i];
    for (i = 0; upper[i]; i++) {
        const char *p;
        for (r = 0; r < 4; r++)
            if ((p = strchr(rows[r], lower[i])) != NULL)
                ascii[starts[r] + (p - rows[r])][1] = (uint8_t)upper[i];
    }
    ascii[0x39][0] = ' ';
    ascii[0x1C][0] = ascii[0x1C][1] = 13;
    ascii[0x0E][0] = ascii[0x0E][1] = 8;
    ascii[0x01][0] = ascii[0x01][1] = 27;
    ascii[0x0F][0] = 9;
    ascii[0x0F][1] = 0;
}

/* ---- text console ---------------------------------------------------------------------------------------- */
static void set_cursor(int row, int col)
{
    m[BDA + 0x50] = (uint8_t)col;
    m[BDA + 0x51] = (uint8_t)row;
}

static void clear_text(void)
{
    int i;
    for (i = 0; i < 2000; i++) {
        m[TEXT + i * 2] = 0x20;
        m[TEXT + i * 2 + 1] = 0x07;
    }
    set_cursor(0, 0);
}

static int text_mode(void) { return pc_vga.mode == 2 || pc_vga.mode == 3 || pc_vga.mode == 7; }

static void scroll(int top, int left, int bottom, int right, int lines, uint8_t attr, int up)
{
    int width = right - left + 1, nrows = bottom - top + 1, i;
    if (width <= 0 || nrows <= 0)
        return;
    if (lines == 0 || lines > nrows)
        lines = nrows;
    for (i = 0; i < nrows; i++) {
        int r = up ? top + i : bottom - i;
        int src = up ? r + lines : r - lines;
        int inside = up ? src <= bottom : src >= top;
        if (inside && i + lines < nrows)
            memmove(m + TEXT + (r * 80 + left) * 2, m + TEXT + (src * 80 + left) * 2, (size_t)width * 2);
        else {
            int k;
            for (k = 0; k < width; k++) {
                m[TEXT + (r * 80 + left + k) * 2] = 0x20;
                m[TEXT + (r * 80 + left + k) * 2 + 1] = attr;
            }
        }
    }
}

static void tty_attr(uint8_t ch, int attr)
{
    int col = m[BDA + 0x50], row = m[BDA + 0x51];
    if (ch == 13)
        col = 0;
    else if (ch == 10)
        row++;
    else if (ch == 8)
        col = col > 0 ? col - 1 : 0;
    else if (ch == 7)
        ;
    else {
        if (text_mode()) {
            m[TEXT + (row * 80 + col) * 2] = ch;
            if (attr >= 0)
                m[TEXT + (row * 80 + col) * 2 + 1] = (uint8_t)attr;
        }
        if (++col >= 80) {
            col = 0;
            row++;
        }
    }
    if (row >= 25) {
        if (text_mode())
            scroll(0, 0, 24, 79, 1, 0x07, 1);
        row = 24;
    }
    set_cursor(row, col);
}

void bios_tty(uint8_t ch) { tty_attr(ch, -1); }

void bios_write_text(const char *s, size_t n)
{
    size_t i;
    for (i = 0; i < n; i++)
        bios_tty((uint8_t)s[i]);
    if (pc_log_level > 0)
        fwrite(s, 1, n, stderr);
}

/* ---- INT 10h -------------------------------------------------------------------------------------------- */
static void set_mode(uint8_t mode)
{
    int clear = !(mode & 0x80);
    mode &= 0x7F;
    pc_vga.mode = mode;
    m[BDA + 0x49] = mode;
    memcpy(pc_vga.dac, pc_vga_default_dac_buf, 768);
    pc_vga.dac_dirty = 1;
    if (mode == 0x13) {
        pc_vga.seq[4] = 0x0E;
        ww(BDA + 0x4A, 40);
        if (clear)
            memset(m + VGA, 0, 0x10000);
    } else {
        ww(BDA + 0x4A, 80);
        if (clear)
            clear_text();
    }
    video_mode_set(mode, clear);       /* the display's registers (video.c): not the oracle's */
    set_cursor(0, 0);
    pc_log("video mode %02Xh", mode);
}

static uint8_t *buf_at(PcRegs *r, uint16_t seg, uint16_t off)
{
    if (r->ptr)
        return (uint8_t *)r->ptr;
    return m + ((uint32_t)seg << 4) + off;
}

static void int10_dac(PcRegs *r, uint8_t al)
{
    uint8_t *dac = pc_vga.dac;
    int i, start, n;
    switch (al) {
    case 0x10:
        i = r->bx & 0xFF;
        dac[i * 3] = (r->dx >> 8) & 63;
        dac[i * 3 + 1] = (r->cx >> 8) & 63;
        dac[i * 3 + 2] = r->cx & 63;
        break;
    case 0x12: {
        const uint8_t *src = buf_at(r, r->es, r->dx);
        start = r->bx & 0xFF;
        n = r->cx;
        if (n > 256 - start)
            n = 256 - start;
        for (i = 0; i < n * 3; i++)
            dac[start * 3 + i] = src[i] & 63;
        break;
    }
    case 0x15:
        i = r->bx & 0xFF;
        r->dx = (uint16_t)((r->dx & 0xFF) | (dac[i * 3] << 8));
        r->cx = (uint16_t)((dac[i * 3 + 1] << 8) | dac[i * 3 + 2]);
        break;
    case 0x17: {
        uint8_t *dst = buf_at(r, r->es, r->dx);
        start = r->bx & 0xFF;
        n = r->cx;
        if (n > 256 - start)
            n = 256 - start;
        memcpy(dst, dac + start * 3, (size_t)n * 3);
        break;
    }
    default:
        break;
    }
    pc_vga.dac_dirty = 1;
}

static void int10(PcRegs *r)
{
    uint8_t ah = r->ax >> 8, al = (uint8_t)r->ax;
    int row = m[BDA + 0x51], col = m[BDA + 0x50];
    switch (ah) {
    case 0x00: set_mode(al); break;
    case 0x01: ww(BDA + 0x60, r->cx); break;
    case 0x02: set_cursor(r->dx >> 8, r->dx & 0xFF); break;
    case 0x03:
        r->dx = (uint16_t)((row << 8) | col);
        r->cx = rw(BDA + 0x60) ? rw(BDA + 0x60) : 0x0607;
        break;
    case 0x05: m[BDA + 0x62] = al; break;
    case 0x06: case 0x07: {
        int dh = r->dx >> 8, dl = r->dx & 0xFF;
        scroll(r->cx >> 8, r->cx & 0xFF, dh < 24 ? dh : 24, dl < 79 ? dl : 79, al, (uint8_t)(r->bx >> 8),
               ah == 6);
        break;
    }
    case 0x08: r->ax = rw(TEXT + (row * 80 + col) * 2); break;
    case 0x09: case 0x0A:
        if (text_mode()) {
            int i, n = r->cx;
            if (n > 2000 - row * 80 - col)
                n = 2000 - row * 80 - col;
            for (i = 0; i < n; i++) {
                uint32_t p = TEXT + (row * 80 + col + i) * 2;
                m[p] = al;
                if (ah == 9)
                    m[p + 1] = (uint8_t)r->bx;
            }
        }
        break;
    case 0x0B: video_int10(ah, al, r->bx, NULL); break;
    case 0x0E: bios_tty(al); break;
    case 0x0F:
        r->ax = (uint16_t)((rw(BDA + 0x4A) << 8) | pc_vga.mode);
        r->bx = (uint16_t)((r->bx & 0xFF) | (m[BDA + 0x62] << 8));
        break;
    case 0x10:
        if (al <= 0x02)                 /* the EGA's palette registers (video.c) */
            video_int10(ah, al, r->bx, al == 0x02 ? buf_at(r, r->es, r->dx) : NULL);
        int10_dac(r, al);
        break;
    case 0x11:
        if (al == 0x30) {
            r->es = 0xF000;
            r->bp = 0xC000;
            r->cx = 16;
            r->dx = (uint16_t)((r->dx & 0xFF00) | 24);
        }
        break;
    case 0x12:
        if ((r->bx & 0xFF) == 0x10) {
            r->bx = 0x0003;
            r->cx = 0x0009;
        }
        break;
    case 0x1A:
        if (al == 0) {
            r->ax = (uint16_t)((r->ax & 0xFF00) | 0x1A);
            r->bx = 0x0008;
        }
        break;
    default:
        pc_log("unhandled INT 10h AH=%02Xh", ah);
    }
}

/* ---- keyboard ------------------------------------------------------------------------------------------- */
static void put_key(uint16_t word)
{
    uint16_t head = rw(BDA + 0x1A), tail = rw(BDA + 0x1C);
    uint16_t nxt = tail + 2 < 0x3E ? tail + 2 : 0x1E;
    if (nxt != head) {
        ww(BDA + tail, word);
        ww(BDA + 0x1C, nxt);
    }
}

uint16_t bios_get_key(int remove)
{
    uint16_t head = rw(BDA + 0x1A), tail = rw(BDA + 0x1C), word;
    if (head == tail)
        return 0;
    word = rw(BDA + head);
    if (remove)
        ww(BDA + 0x1A, head + 2 < 0x3E ? head + 2 : 0x1E);
    return word ? word : 0xFFFF;        /* a key of word 0 still counts */
}

/* INT 09h: the scan code from port 60h into the buffer, then the EOI */
static void irq1(void)
{
    uint8_t sc = pc_kbd_read_data();
    if (sc == 0xE0)
        e0 = 1;
    else {
        int make = !(sc & 0x80), code = sc & 0x7F, bit = 0;
        if (code == 0x2A) bit = 0x02;
        else if (code == 0x36) bit = 0x01;
        else if (code == 0x1D) bit = 0x04;
        else if (code == 0x38) bit = 0x08;
        if (bit)
            shift_state = make ? (shift_state | bit) : (shift_state & ~bit);
        else if (make) {
            uint16_t ch = (e0 || code >= 0x3B) ? 0 : ascii[code][(shift_state & 3) ? 1 : 0];
            put_key((uint16_t)((code << 8) | ch));
        }
        e0 = 0;
        m[BDA + 0x17] = (uint8_t)shift_state;
    }
    pc_pic_eoi();
}

/* INT 08h: the BIOS tick count, INT 1Ch, the EOI */
static void irq0(void)
{
    uint32_t t = (uint32_t)rw(BDA + 0x6C) | ((uint32_t)rw(BDA + 0x6E) << 16);
    t++;
    ww(BDA + 0x6C, (uint16_t)t);
    ww(BDA + 0x6E, (uint16_t)(t >> 16));
    pc_call_vector(0x1C);
    pc_pic_eoi();
}

static void int16(PcRegs *r)
{
    uint8_t ah = r->ax >> 8;
    uint16_t k;
    if (ah == 0x00 || ah == 0x10) {
        while ((k = bios_get_key(1)) == 0)
            pc_wait_event();
        r->ax = k == 0xFFFF ? 0 : k;
    } else if (ah == 0x01 || ah == 0x11) {
        k = bios_get_key(0);
        if (k == 0) {
            r->flags |= 0x40;
            pc_wait_event();
        } else {
            r->flags &= (uint16_t)~0x40;
            r->ax = k == 0xFFFF ? 0 : k;
        }
    } else if (ah == 0x02 || ah == 0x12)
        r->ax = (uint16_t)((r->ax & 0xFF00) | (uint8_t)shift_state);
    else if (ah == 0x05) {
        put_key(r->cx);
        r->ax &= 0xFF00;
    }
}

static void int1a(PcRegs *r)
{
    uint8_t ah = r->ax >> 8;
    if (ah == 0x00) {
        r->cx = rw(BDA + 0x6E);
        r->dx = rw(BDA + 0x6C);
        r->ax = (uint16_t)((r->ax & 0xFF00) | m[BDA + 0x70]);
        m[BDA + 0x70] = 0;
    } else if (ah == 0x01) {
        ww(BDA + 0x6C, r->dx);
        ww(BDA + 0x6E, r->cx);
    } else
        r->cflag = 1;
}

/* ---- INT 33h: the mouse driver -------------------------------------------------------------------------- */
static struct {
    int present, x, y, buttons, xmin, xmax, ymin, ymax, visible, mask;
    int mx, my;
    int press[2][3], release[2][3];
    PcMouseFn handler;
} mouse;

static void mouse_reset(void)
{
    mouse.x = 320;
    mouse.y = 100;
    mouse.buttons = 0;
    mouse.xmin = 0;
    mouse.xmax = 639;
    mouse.ymin = 0;
    mouse.ymax = 199;
    mouse.visible = -1;
    mouse.handler = NULL;
    mouse.mask = 0;
    mouse.mx = mouse.my = 0;
    memset(mouse.press, 0, sizeof mouse.press);
    memset(mouse.release, 0, sizeof mouse.release);
}

static int clampi(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

PcMouseFn bios_mouse_handler(void) { return mouse.handler; }

void bios_mouse_event(int x, int y, int buttons)
{
    int nx, ny, cond = 0, b;
    if (!mouse.present)
        return;
    nx = clampi(x * 2, mouse.xmin, mouse.xmax);
    ny = clampi(y, mouse.ymin, mouse.ymax);
    if (nx != mouse.x || ny != mouse.y) {
        cond |= 1;
        mouse.mx += (nx - mouse.x) * 8 / 8;
        mouse.my += (ny - mouse.y) * 16 / 8;
    }
    for (b = 0; b < 2; b++) {
        int was = (mouse.buttons >> b) & 1, isnow = (buttons >> b) & 1;
        if (isnow && !was) {
            cond |= 2 << (2 * b);
            mouse.press[b][0]++;
            mouse.press[b][1] = nx;
            mouse.press[b][2] = ny;
        } else if (was && !isnow) {
            cond |= 4 << (2 * b);
            mouse.release[b][0]++;
            mouse.release[b][1] = nx;
            mouse.release[b][2] = ny;
        }
    }
    mouse.x = nx;
    mouse.y = ny;
    mouse.buttons = buttons;
    if ((cond & mouse.mask) && mouse.handler)
        pc_queue_callback(mouse.handler, (int16_t)(cond & mouse.mask), (int16_t)mouse.buttons, (int16_t)mouse.x,
                          (int16_t)mouse.y, (int16_t)mouse.mx, (int16_t)mouse.my);
}

void bios_mouse_set_handler(int mask, PcMouseFn fn)
{
    mouse.mask = mask;
    mouse.handler = mask ? fn : NULL;
}

static void int33(PcRegs *r)
{
    uint16_t ax = r->ax;
    if (!mouse.present) {
        if (ax == 0)
            r->ax = 0;
        return;
    }
    switch (ax) {
    case 0x00: case 0x21:
        mouse_reset();
        r->ax = 0xFFFF;
        r->bx = 2;
        break;
    case 0x01: mouse.visible = mouse.visible + 1 < 0 ? mouse.visible + 1 : 0; break;
    case 0x02: mouse.visible--; break;
    case 0x03:
        r->bx = (uint16_t)mouse.buttons;
        r->cx = (uint16_t)mouse.x;
        r->dx = (uint16_t)mouse.y;
        break;
    case 0x04:
        mouse.x = clampi(r->cx, mouse.xmin, mouse.xmax);
        mouse.y = clampi(r->dx, mouse.ymin, mouse.ymax);
        break;
    case 0x05: case 0x06: {
        int b = r->bx ? 1 : 0;
        int (*rec)[3] = ax == 5 ? mouse.press : mouse.release;
        r->ax = (uint16_t)mouse.buttons;
        r->bx = (uint16_t)rec[b][0];
        r->cx = (uint16_t)rec[b][1];
        r->dx = (uint16_t)rec[b][2];
        rec[b][0] = 0;
        break;
    }
    case 0x07:
        mouse.xmin = r->cx < r->dx ? r->cx : r->dx;
        mouse.xmax = r->cx < r->dx ? r->dx : r->cx;
        break;
    case 0x08:
        mouse.ymin = r->cx < r->dx ? r->cx : r->dx;
        mouse.ymax = r->cx < r->dx ? r->dx : r->cx;
        break;
    case 0x0B:
        r->cx = (uint16_t)mouse.mx;
        r->dx = (uint16_t)mouse.my;
        mouse.mx = mouse.my = 0;
        break;
    case 0x0C:
        pc_log("INT 33h function 0Ch through int86: the handler is no C function (use dt_mouse_handler)");
        break;
    case 0x24:
        r->bx = 0x0626;
        r->cx = 0x0400;
        break;
    case 0x0A: case 0x0F: case 0x10: case 0x13: case 0x1A: case 0x1D:
        break;
    default:
        pc_log("unhandled INT 33h AX=%04Xh", ax);
    }
}

/* ---- dispatch and the default vectors --------------------------------------------------------------------- */
int bios_int(int n, PcRegs *r)
{
    switch (n) {
    case 0x10: int10(r); return 1;
    case 0x11: r->ax = rw(BDA + 0x10); return 1;
    case 0x12: r->ax = rw(BDA + 0x13); return 1;
    case 0x13: r->ax = (uint16_t)((r->ax & 0xFF) | 0x0100); r->cflag = 1; return 1;
    case 0x15:
        if ((r->ax >> 8) == 0x88)
            r->ax = 0;
        else {
            r->ax = (uint16_t)((r->ax & 0xFF) | 0x8600);
            r->cflag = 1;
        }
        return 1;
    case 0x16: int16(r); return 1;
    case 0x1A: int1a(r); return 1;
    case 0x29: bios_tty((uint8_t)r->ax); return 1;
    case 0x33: int33(r); return 1;
    case 0x14: case 0x17: case 0x1C: case 0x28: case 0x2F: return 1;
    default: return 0;
    }
}

/* the vectors as the program finds them (getvect): the BIOS's IRQ handlers, and for any other vector a function
   that runs the BIOS's service with zero registers (a program that chains to it passes none) */
#define STUB(n) static void vec_##n(void) { PcRegs r; memset(&r, 0, sizeof r); bios_int(0x##n, &r); }
STUB(1C) STUB(10) STUB(16) STUB(1A) STUB(33)
static void vec_none(void) {}

PcHandler bios_default_vector(int n)
{
    switch (n) {
    case 0x08: return irq0;
    case 0x09: return irq1;
    case 0x1C: return vec_1C;
    case 0x10: return vec_10;
    case 0x16: return vec_16;
    case 0x1A: return vec_1A;
    case 0x33: return vec_33;
    default: return vec_none;
    }
}

void bios_init(int has_mouse, uint32_t clock_ticks)
{
    m = pc_mem();
    build_default_dac(pc_vga_default_dac_buf);
    memcpy(pc_vga.dac, pc_vga_default_dac_buf, 768);
    build_ascii();
    shift_state = e0 = 0;
    ww(BDA + 0x10, 0x0026);
    ww(BDA + 0x13, 640);
    m[BDA + 0x49] = 3;
    ww(BDA + 0x4A, 80);
    ww(BDA + 0x4C, 4096);
    ww(BDA + 0x63, 0x3D4);
    m[BDA + 0x84] = 0x18;
    ww(BDA + 0x85, 16);
    m[BDA + 0x87] = 0x60; m[BDA + 0x88] = 0x09; m[BDA + 0x89] = 0x11; m[BDA + 0x8A] = 0x0B;
    m[BDA + 0x8A] = 0x08;
    ww(BDA + 0x1A, 0x1E);
    ww(BDA + 0x1C, 0x1E);
    ww(BDA + 0x80, 0x1E);
    ww(BDA + 0x82, 0x3E);
    ww(BDA + 0x6C, (uint16_t)clock_ticks);
    ww(BDA + 0x6E, (uint16_t)(clock_ticks >> 16));
    clear_text();
    mouse.present = has_mouse;
    mouse_reset();
    /* the ROM's date and model byte */
    memcpy(m + 0xFFFF5, "01/01/92", 8);
    m[0xFFFFE] = 0xFC;
}
