/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's conio.h for the native build (bcrtl.h): the text screen is video memory at B800h in the arena. */
#ifndef BC_CONIO_H
#define BC_CONIO_H
#include "bcrtl.h"
enum text_modes { LASTMODE = -1, BW40 = 0, C40, BW80, C80, MONO = 7, C4350 = 64 };
void clreol(void);
void clrscr(void);
int cprintf(char *format, ...);
int cputs(char *s);
int getch(void);
int getche(void);
void gotoxy(int x, int y);
int kbhit(void);
int putch(int c);
void textattr(int attr);
void textbackground(int color);
void textcolor(int color);
void textmode(int mode);
int wherex(void);
int wherey(void);
void window(int left, int top, int right, int bottom);
#endif
