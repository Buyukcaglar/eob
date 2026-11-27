/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ISO C string.h, the part the game's C uses, for the syntax check only (tools/dec/lint.py --host): see
   ../host/README.md. */
#ifndef DT_CHECK_STRING_H
#define DT_CHECK_STRING_H
#include <stddef.h>

int memcmp(const void *a, const void *b, size_t n);
void *memcpy(void *d, const void *s, size_t n);
void *memmove(void *d, const void *s, size_t n);
void *memset(void *d, int c, size_t n);
char *strcat(char *d, const char *s);
char *strchr(const char *s, int c);
int strcmp(const char *a, const char *b);
char *strcpy(char *d, const char *s);
size_t strlen(const char *s);
int strncmp(const char *a, const char *b, size_t n);
char *strncpy(char *d, const char *s, size_t n);

#endif
