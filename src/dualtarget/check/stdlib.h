/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ISO C stdlib.h, the part the game's C uses, for the syntax check only (tools/dec/lint.py --host): see
   ../host/README.md. */
#ifndef DT_CHECK_STDLIB_H
#define DT_CHECK_STDLIB_H
#include <stddef.h>

int abs(int n);
int atoi(const char *s);
long atol(const char *s);
void exit(int status);
int atexit(void (*func)(void));
void free(void *p);
void *malloc(size_t n);
int rand(void);
void *realloc(void *p, size_t n);
void srand(unsigned seed);

#endif
