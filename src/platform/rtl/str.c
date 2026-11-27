/* SPDX-License-Identifier: GPL-3.0-or-later */
/* str.c: Borland's string.h, mem.h, ctype.h and the conversions and random numbers of stdlib.h, with the original's
   results where they differ from ISO C (memcpy copies forward by words, rand is Borland's generator, itoa and atoi
   wrap at 16 bits). */
#include <string.h>
#include "rtl.h"

/* memcpy: rep movsw then movsb, forward (an overlapping copy gives the original's bytes) */
void *bc_memcpy(void *d, void *s, BU16 n)
{
    uint8_t *dp = (uint8_t *)d;
    const uint8_t *sp = (const uint8_t *)s;
    uint16_t w = n >> 1;
    while (w--) {
        uint8_t a = sp[0], b = sp[1];
        dp[0] = a;
        dp[1] = b;
        dp += 2;
        sp += 2;
    }
    if (n & 1)
        *dp = *sp;
    return d;
}

void *bc_memmove(void *d, void *s, BU16 n)
{
    memmove(d, s, n);
    return d;
}

void bc_movmem(void *s, void *d, BU16 n) { memmove(d, s, n); }

void *bc_memset(void *d, B16 c, BU16 n)
{
    memset(d, (uint8_t)c, n);
    return d;
}

void bc_setmem(void *d, BU16 n, int8_t c) { memset(d, (uint8_t)c, n); }

void *bc_memchr(void *s, B16 c, BU16 n)
{
    return memchr(s, (uint8_t)c, n);
}

B16 bc_memcmp(void *a, void *b, BU16 n)
{
    const uint8_t *x = (const uint8_t *)a, *y = (const uint8_t *)b;
    uint16_t i;
    for (i = 0; i < n; i++)
        if (x[i] != y[i])
            return (B16)(x[i] - y[i]);
    return 0;
}

char *bc_strcat(char *d, char *s)
{
    strcpy(d + strlen(d), s);
    return d;
}

char *bc_strchr(char *s, B16 c)
{
    char ch = (char)c;
    for (;; s++) {
        if (*s == ch)
            return s;
        if (!*s)
            return NULL;
    }
}

B16 bc_strcmp(char *a, char *b)
{
    const uint8_t *x = (const uint8_t *)a, *y = (const uint8_t *)b;
    while (*x && *x == *y) {
        x++;
        y++;
    }
    return (B16)(*x - *y);
}

B16 bc_strncmp(char *a, char *b, BU16 n)
{
    const uint8_t *x = (const uint8_t *)a, *y = (const uint8_t *)b;
    for (; n; n--, x++, y++) {
        if (*x != *y)
            return (B16)(*x - *y);
        if (!*x)
            break;
    }
    return 0;
}

char *bc_strcpy(char *d, char *s)
{
    char *r = d;
    while ((*d++ = *s++) != 0)
        ;
    return r;
}

char *bc_strncpy(char *d, char *s, BU16 n)
{
    char *r = d;
    while (n && *s) {
        *d++ = *s++;
        n--;
    }
    while (n--)
        *d++ = 0;
    return r;
}

BU16 bc_strlen(char *s) { return (BU16)strlen(s); }

char *bc_strstr(char *s1, char *s2) { return strstr(s1, s2); }

char *bc_strupr(char *s)
{
    char *p;
    for (p = s; *p; p++)
        if (*p >= 'a' && *p <= 'z')
            *p = (char)(*p - 'a' + 'A');
    return s;
}

char *bc_strlwr(char *s)
{
    char *p;
    for (p = s; *p; p++)
        if (*p >= 'A' && *p <= 'Z')
            *p = (char)(*p - 'A' + 'a');
    return s;
}

/* ctype: Borland's table classifies 0-127; other values (and EOF) are no class */
static int in(int c, int lo, int hi) { return c >= lo && c <= hi; }
B16 bc_isdigit(B16 c) { return in(c, '0', '9'); }
B16 bc_isupper(B16 c) { return in(c, 'A', 'Z'); }
B16 bc_islower(B16 c) { return in(c, 'a', 'z'); }
B16 bc_isalpha(B16 c) { return in(c, 'A', 'Z') || in(c, 'a', 'z'); }
B16 bc_isalnum(B16 c) { return bc_isalpha(c) || bc_isdigit(c); }
B16 bc_isspace(B16 c) { return c == ' ' || in(c, 9, 13); }
B16 bc_isprint(B16 c) { return in(c, 0x20, 0x7E); }

/* Borland's toupper/tolower functions change the letters only and return any other value as it came */
B16 bc_toupper(B16 c) { return in(c, 'a', 'z') ? (B16)(c - 'a' + 'A') : c; }
B16 bc_tolower(B16 c) { return in(c, 'A', 'Z') ? (B16)(c - 'A' + 'a') : c; }

B16 bc_abs(B16 n) { return (B16)(n < 0 ? -n : n); }

B32 bc_atol(char *s)
{
    uint32_t v = 0;
    int neg = 0;
    while (*s == ' ' || *s == '\t')
        s++;
    if (*s == '-' || *s == '+')
        neg = *s++ == '-';
    while (*s >= '0' && *s <= '9')
        v = v * 10u + (uint32_t)(*s++ - '0');
    return (B32)(neg ? 0u - v : v);
}

B16 bc_atoi(char *s) { return (B16)bc_atol(s); }

static char *to_str(uint32_t v, int neg, char *out, int radix)
{
    char tmp[34];
    int n = 0, i = 0;
    if (radix < 2 || radix > 36) {
        out[0] = 0;
        return out;
    }
    do {
        int d = (int)(v % (uint32_t)radix);
        tmp[n++] = (char)(d < 10 ? '0' + d : 'a' + d - 10);
        v /= (uint32_t)radix;
    } while (v);
    if (neg)
        out[i++] = '-';
    while (n)
        out[i++] = tmp[--n];
    out[i] = 0;
    return out;
}

/* itoa and ltoa: signed in radix 10, the bits as unsigned in any other */
char *bc_itoa(B16 value, char *s, B16 radix)
{
    if (radix == 10 && value < 0)
        return to_str((uint32_t)(-(int32_t)value), 1, s, radix);
    return to_str(radix == 10 ? (uint32_t)value : (uint16_t)value, 0, s, radix);
}

char *bc_ltoa(B32 value, char *s, B16 radix)
{
    if (radix == 10 && value < 0)
        return to_str(0u - (uint32_t)value, 1, s, radix);
    return to_str((uint32_t)value, 0, s, radix);
}

/* Borland's rand: a 32-bit seed, seed = seed * 015A4E35h + 1, the high word's low 15 bits */
static uint32_t rand_seed = 1;

void bc_srand(BU16 seed) { rand_seed = seed; }

B16 bc_rand(void)
{
    rand_seed = rand_seed * 0x015A4E35u + 1u;
    return (B16)((rand_seed >> 16) & 0x7FFF);
}
