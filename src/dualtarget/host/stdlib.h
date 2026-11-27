/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's extensions of stdlib.h, declared for host mode: see README.md. The ISO part is the platform's (or
   ../check/'s for the syntax check), which this header includes first. */
#ifndef DT_HOST_STDLIB_H
#define DT_HOST_STDLIB_H
#include_next <stdlib.h>

char *itoa(int value, char *string, int radix);
char *ltoa(long value, char *string, int radix);

#endif
