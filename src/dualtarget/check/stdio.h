/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ISO C stdio.h, the part the game's C uses, for the syntax check only (tools/dec/lint.py --host): see
   ../host/README.md. */
#ifndef DT_CHECK_STDIO_H
#define DT_CHECK_STDIO_H
#include <stddef.h>
#include <stdarg.h>

typedef struct DT_FILE FILE;
#define EOF (-1)
#define SEEK_SET 0
#define SEEK_CUR 1
#define SEEK_END 2

int fclose(FILE *f);
FILE *fopen(const char *path, const char *mode);
size_t fread(void *p, size_t size, size_t n, FILE *f);
int fseek(FILE *f, long offset, int whence);
long ftell(FILE *f);
size_t fwrite(const void *p, size_t size, size_t n, FILE *f);
int remove(const char *filename);
int printf(const char *format, ...);
int puts(const char *s);
int sprintf(char *s, const char *format, ...);
int vsprintf(char *s, const char *format, va_list ap);

#endif
