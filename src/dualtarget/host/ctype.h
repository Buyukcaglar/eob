/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's extensions of ctype.h, declared for host mode: see README.md. The ISO part is the platform's (or
   ../check/'s for the syntax check), which this header includes first. */
#ifndef DT_HOST_CTYPE_H
#define DT_HOST_CTYPE_H
#include_next <ctype.h>

int _ftolower(int c);                               /* tolower as a function (Borland's ctype.h) */
int _ftoupper(int c);                               /* toupper as a function */

#endif
