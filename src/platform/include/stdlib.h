/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's stdlib.h for the native build (bcrtl.h): what the game uses. */
#ifndef BC_STDLIB_H
#define BC_STDLIB_H
#include "bcrtl.h"
#include <stddef.h>
int abs(int n);
int atoi(char *s);
long atol(char *s);
void exit(int status);
int atexit(void (*func)(void));
void free(void *p);
void *malloc(size_t n);
int rand(void);
void *realloc(void *p, size_t n);
void srand(unsigned seed);
char *itoa(int value, char *string, int radix);
char *ltoa(long value, char *string, int radix);
#endif
