/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's extensions of string.h, declared for host mode: see README.md. The ISO part is the platform's (or
   ../check/'s for the syntax check), which this header includes first. */
#ifndef DT_HOST_STRING_H
#define DT_HOST_STRING_H
#include_next <string.h>

char *strupr(char *s);
char *_fstrcat(char *dest, const char *src);       /* the far versions: the same in host mode */
char *_fstrchr(const char *s, int c);
int _fstrcmp(const char *s1, const char *s2);
char *_fstrlwr(char *s);
char *_fstrupr(char *s);
void *_fmemchr(const void *s, int c, size_t n);
void *_fmemmove(void *dest, const void *src, size_t n);

#endif
