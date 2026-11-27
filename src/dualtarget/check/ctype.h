/* SPDX-License-Identifier: GPL-3.0-or-later */
/* ISO C ctype.h for the syntax check only (tools/dec/lint.py --host): see ../host/README.md. */
#ifndef DT_CHECK_CTYPE_H
#define DT_CHECK_CTYPE_H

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
