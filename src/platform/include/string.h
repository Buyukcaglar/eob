/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's string.h for the native build (bcrtl.h): what the game uses; the _f versions are the same. */
#ifndef BC_STRING_H
#define BC_STRING_H
#include "bcrtl.h"
#include <stddef.h>
int memcmp(void *a, void *b, size_t n);
void *memcpy(void *d, void *s, size_t n);
void *memmove(void *d, void *s, size_t n);
void *memset(void *d, int c, size_t n);
void *memchr(void *s, int c, size_t n);
char *strcat(char *d, char *s);
char *strchr(char *s, int c);
int strcmp(char *a, char *b);
char *strcpy(char *d, char *s);
size_t strlen(char *s);
int strncmp(char *a, char *b, size_t n);
char *strncpy(char *d, char *s, size_t n);
char *strupr(char *s);
char *strlwr(char *s);
char *strstr(char *s1, char *s2);
#endif
