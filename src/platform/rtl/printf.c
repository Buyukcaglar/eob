/* SPDX-License-Identifier: GPL-3.0-or-later */
/* printf.c: Borland's printf family (__vprinter) for the integer, character and string conversions the games use.
   Arguments come as the lowered C passes them: Borland's int and unsigned as the host's promoted int, long as int
   (32 bits), pointers as host pointers (%Fs and %Ns are plain %s). Floating point is not supported (fatal). */
#include <string.h>
#include "rtl.h"

typedef struct { char *out; size_t cap, n; } Sink;

static void put(Sink *s, char c)
{
    if (s->n + 1 < s->cap)
        s->out[s->n] = c;
    s->n++;
}

int rtl_vformat(char *out, size_t cap, const char *fmt, va_list ap)
{
    Sink s = {out, cap, 0};
    const char *p;
    for (p = fmt; *p; p++) {
        int left = 0, plus = 0, space = 0, alt = 0, zero = 0, width = 0, prec = -1, lng = 0;
        char buf[40], *str;
        int len, neg = 0, i, pad;
        uint32_t v;
        if (*p != '%') {
            put(&s, *p);
            continue;
        }
        p++;
        for (;; p++) {
            if (*p == '-') left = 1;
            else if (*p == '+') plus = 1;
            else if (*p == ' ') space = 1;
            else if (*p == '#') alt = 1;
            else if (*p == '0') zero = 1;
            else break;
        }
        if (*p == '*') {
            width = (int16_t)va_arg(ap, int);
            if (width < 0) {
                left = 1;
                width = -width;
            }
            p++;
        } else
            while (*p >= '0' && *p <= '9')
                width = width * 10 + (*p++ - '0');
        if (*p == '.') {
            p++;
            prec = 0;
            if (*p == '*') {
                prec = (int16_t)va_arg(ap, int);
                p++;
            } else
                while (*p >= '0' && *p <= '9')
                    prec = prec * 10 + (*p++ - '0');
        }
        for (;; p++) {
            if (*p == 'l') lng = 1;
            else if (*p == 'h') lng = -1;
            else if (*p == 'F' || *p == 'N') ;
            else break;
        }
        str = buf;
        switch (*p) {
        case 'd': case 'i': case 'u': case 'x': case 'X': case 'o': {
            int radix = (*p == 'x' || *p == 'X') ? 16 : *p == 'o' ? 8 : 10;
            int sgn = (*p == 'd' || *p == 'i');
            const char *digits = *p == 'X' ? "0123456789ABCDEF" : "0123456789abcdef";
            char tmp[34];
            int k = 0;
            if (lng > 0) {
                int32_t a = va_arg(ap, int32_t);
                v = (uint32_t)a;
                if (sgn && a < 0) {
                    neg = 1;
                    v = 0u - v;
                }
            } else {
                int a = va_arg(ap, int);
                if (sgn) {
                    int16_t b = (int16_t)a;
                    v = b < 0 ? (uint32_t)(-(int32_t)b) : (uint32_t)b;
                    neg = b < 0;
                } else
                    v = (uint16_t)a;
            }
            if (!(v == 0 && prec == 0))
                do {
                    tmp[k++] = digits[v % (uint32_t)radix];
                    v /= (uint32_t)radix;
                } while (v);
            len = 0;
            if (neg) buf[len++] = '-';
            else if (sgn && plus) buf[len++] = '+';
            else if (sgn && space) buf[len++] = ' ';
            if (alt && radix == 16 && k) {
                buf[len++] = '0';
                buf[len++] = *p;
            }
            if (alt && radix == 8)
                tmp[k++] = '0';
            for (i = k; i < prec; i++)
                buf[len++] = '0';
            if (zero && !left && prec < 0) {
                int fill = width - len - k;
                /* zeros go after the sign */
                memmove(buf + len + (fill > 0 ? fill : 0), buf + len, 0);
                for (i = 0; i < fill; i++)
                    buf[len++] = '0';
            }
            while (k)
                buf[len++] = tmp[--k];
            break;
        }
        case 'c':
            buf[0] = (char)va_arg(ap, int);
            len = 1;
            break;
        case 's':
            str = va_arg(ap, char *);
            if (!str)
                str = "(null)";
            len = (int)strlen(str);
            if (prec >= 0 && len > prec)
                len = prec;
            break;
        case 'p': {
            uintptr_t a = (uintptr_t)va_arg(ap, void *);
            len = 0;
            for (i = 28; i >= 0; i -= 4)
                buf[len++] = "0123456789ABCDEF"[(a >> i) & 15];
            break;
        }
        case 'n':
            *va_arg(ap, int16_t *) = (int16_t)s.n;
            continue;
        case '%':
            put(&s, '%');
            continue;
        case 'e': case 'E': case 'f': case 'g': case 'G':
            rtl_fatal("printf: floating point conversion %%%c", *p);
            return 0;
        default:
            if (!*p)
                p--;
            continue;
        }
        pad = width - len;
        if (!left)
            for (i = 0; i < pad; i++)
                put(&s, ' ');
        for (i = 0; i < len; i++)
            put(&s, str[i]);
        if (left)
            for (i = 0; i < pad; i++)
                put(&s, ' ');
    }
    if (s.cap)
        s.out[s.n < s.cap ? s.n : s.cap - 1] = 0;
    return (int)s.n;
}

B16 bc_vsprintf(char *out, char *fmt, va_list ap)
{
    return (B16)rtl_vformat(out, 0x10000, fmt, ap);
}

B16 bc_sprintf(char *out, char *fmt, ...)
{
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = rtl_vformat(out, 0x10000, fmt, ap);
    va_end(ap);
    return (B16)n;
}

static void console(const char *s, size_t n)
{
    rtl_pc->console(s, n);
}

B16 bc_printf(char *fmt, ...)
{
    char buf[1024];
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = rtl_vformat(buf, sizeof buf, fmt, ap);
    va_end(ap);
    console(buf, strlen(buf));
    return (B16)n;
}

B16 bc_puts(char *s)
{
    console(s, strlen(s));
    console("\n", 1);
    return 0;
}

B16 bc_cprintf(char *fmt, ...)
{
    char buf[1024];
    va_list ap;
    int n;
    va_start(ap, fmt);
    n = rtl_vformat(buf, sizeof buf, fmt, ap);
    va_end(ap);
    console(buf, strlen(buf));
    return (B16)n;
}

B16 bc_cputs(char *s)
{
    console(s, strlen(s));
    return 0;
}

B16 bc_putch(B16 c)
{
    char ch = (char)c;
    console(&ch, 1);
    return c;
}

/* conio's keyboard: the BIOS (INT 16h) */
B16 bc_getch(void)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = 0x0700;
    rtl_pc->intr(0x21, &r);
    return r.ax & 0xFF;
}

B16 bc_getche(void)
{
    B16 c = bc_getch();
    bc_putch(c);
    return c;
}

B16 bc_kbhit(void)
{
    PcRegs r;
    memset(&r, 0, sizeof r);
    r.ax = 0x0B00;
    rtl_pc->intr(0x21, &r);
    return (r.ax & 0xFF) ? 1 : 0;
}

void bc_clrscr(void) { console("\f", 1); }
void bc_clreol(void) {}
void bc_gotoxy(B16 x, B16 y) { (void)x; (void)y; }
void bc_textattr(B16 a) { (void)a; }
void bc_textbackground(B16 a) { (void)a; }
void bc_textcolor(B16 a) { (void)a; }
void bc_textmode(B16 a) { (void)a; }
B16 bc_wherex(void) { return 1; }
B16 bc_wherey(void) { return 1; }
void bc_window(B16 a, B16 b, B16 c, B16 d) { (void)a; (void)b; (void)c; (void)d; }
