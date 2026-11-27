/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's time.h for the native build (bcrtl.h). */
#ifndef BC_TIME_H
#define BC_TIME_H
#include "bcrtl.h"
#include <stddef.h>
typedef long time_t;
time_t time(time_t *t);
#endif
