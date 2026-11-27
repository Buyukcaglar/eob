/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's stddef.h for the native build (bcrtl.h): Borland's types. */
#ifndef BC_STDDEF_H
#define BC_STDDEF_H
#include "bcrtl.h"
#ifndef BC_SIZE_T
#define BC_SIZE_T
typedef unsigned size_t;
#endif
#ifndef NULL
#define NULL ((void *)0)
#endif
#endif
