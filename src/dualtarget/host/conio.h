/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's text console (conio.h), declared for host mode: see README.md. */
#ifndef DT_HOST_CONIO_H
#define DT_HOST_CONIO_H

enum text_modes { LASTMODE = -1, BW40 = 0, C40, BW80, C80, MONO = 7, C4350 = 64 };

void clreol(void);
void clrscr(void);
int cprintf(const char *format, ...);
int cputs(const char *s);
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
