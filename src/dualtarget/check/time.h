/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ISO C time.h, the part the game's C uses, for the syntax check only (tools/dec/lint.py --host): see
   ../host/README.md. */
#ifndef DT_CHECK_TIME_H
#define DT_CHECK_TIME_H
#include <stddef.h>

typedef long time_t;

time_t time(time_t *t);

#endif
