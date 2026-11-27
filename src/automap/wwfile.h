/* SPDX-License-Identifier: GPL-3.0-or-later */
/* wwfile.h: the game's own files for the automap (EOB1/EOB2): loose or in EOB1's PAK archives, and CPS/LCW. */
#ifndef WWFILE_H
#define WWFILE_H

#include <stdint.h>

/* the file's bytes (malloc'ed; NULL when missing), from dir or dir's EOBDATA1-6.PAK */
uint8_t *ww_read(const char *dir, const char *name, uint32_t *size);
/* a CPS container's contents, unpacked (malloc'ed) */
uint8_t *ww_cps(const uint8_t *b, uint32_t size, uint32_t *out_size);

#endif
