/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's stdio.h for the native build (bcrtl.h): what the game uses. */
#ifndef BC_STDIO_H
#define BC_STDIO_H
#include "bcrtl.h"
#include <stddef.h>
#include <stdarg.h>
typedef struct bc_FILE FILE;
#define EOF (-1)
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2
int fclose(FILE *f);
FILE *fopen(char *path, char *mode);
size_t fread(void *p, size_t size, size_t n, FILE *f);
int fseek(FILE *f, long offset, int whence);
long ftell(FILE *f);
size_t fwrite(void *p, size_t size, size_t n, FILE *f);
int remove(char *filename);
int printf(char *format, ...);
int puts(char *s);
int sprintf(char *s, char *format, ...);
int vsprintf(char *s, char *format, va_list ap);
#endif
