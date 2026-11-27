/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's ctype.h for the native build (bcrtl.h): functions instead of Borland's table macros. */
#ifndef BC_CTYPE_H
#define BC_CTYPE_H
#include "bcrtl.h"
int isalnum(int c);
int isalpha(int c);
int isdigit(int c);
int islower(int c);
int isprint(int c);
int isspace(int c);
int isupper(int c);
int tolower(int c);
int toupper(int c);
#endif
