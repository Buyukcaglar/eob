/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Borland's BIOS interface (bios.h), declared for host mode: see README.md. A caller is DT_PLATFORM. */
#ifndef DT_HOST_BIOS_H
#define DT_HOST_BIOS_H

int biosequip(void);
int bioskey(int cmd);
int biosmemory(void);
long biostime(int cmd, long newtime);

#endif
