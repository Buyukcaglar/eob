/* SPDX-License-Identifier: GPL-3.0-or-later */
/* res16.h: retail AESOP/16 resources in the AESOP/32 forms (res16.c, docs/10-aesop.md section 4.3a). */
#ifndef RES16_H
#define RES16_H

#include <stdint.h>

/* a GIL bitmap or font (the retail file's), converted as DAESOP 0.85 does; NULL when d is not one. The caller
   frees the result. */
int res16_is_gil_bitmap(const uint8_t *d, uint32_t n);
uint8_t *res16_bitmap(const uint8_t *d, uint32_t n, uint32_t *out_n);
int res16_is_gil_font(const uint8_t *d, uint32_t n);
uint8_t *res16_font(const uint8_t *d, uint32_t n, uint32_t *out_n);

/* calls fn for each entry of a dictionary resource's bytes (tag, definition; "" when it has none) until fn
   returns nonzero; returns 1 then, else 0 */
int res16_dict_each(const uint8_t *d, uint32_t n, int (*fn)(const char *tag, const char *def, void *ctx), void *ctx);

#endif
