/* SPDX-License-Identifier: GPL-3.0-or-later */
/* maxstats.h: new characters at their race's and class's best (maxstats.c) */
#ifndef EOB_MAXSTATS_H
#define EOB_MAXSTATS_H
#include <stdint.h>
#include "../pc/pcapi.h"

void ms_init(int on);                   /* on: the setting (eob.ini max_stats), played by hand; EOB_MAX_STATS wins */
/* at the character generator's safe points (hooks.tsv): 2 generateStats, 3 printStats, 4 statsAndFacesMenu */
void ms_hook(int id, void *(*call)(const char *name), const PcRule *rules);

#endif
