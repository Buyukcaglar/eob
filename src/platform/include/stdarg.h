/* SPDX-License-Identifier: GPL-3.0-or-later */
/* stdarg.h for the native build: the compiler's own. */
#ifndef BC_STDARG_H
#define BC_STDARG_H
typedef __builtin_va_list va_list;
#define va_start(ap, last) __builtin_va_start(ap, last)
#define va_arg(ap, type) __builtin_va_arg(ap, type)
#define va_end(ap) __builtin_va_end(ap)
#endif
