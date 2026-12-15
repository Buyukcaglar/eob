/* SPDX-License-Identifier: GPL-3.0-or-later */
/* Original-game material samples for the oblique automap. All pixels are decoded in memory; no art is shipped.
   Samples remain valid until am_materials_get changes its cache key or am_materials_reset is called. */
#ifndef AUTOMAP_MATERIALS_H
#define AUTOMAP_MATERIALS_H

#include <stdint.h>
#include "model.h"

typedef struct AmTexture {
    const uint32_t *px;                 /* straight-alpha 0xAARRGGBB; transparent pixels stay transparent */
    int w, h, pitch;                    /* pitch in pixels (a floor crop shares its background's pitch) */
} AmTexture;

typedef struct AmMaterials AmMaterials;

/* wallset3: EOB3's observed dungeon.wallset resource ID; <=0 means unknown, never guessed. */
const AmMaterials *am_materials_get(const char *dir, const AmLevel *lv, int wallset3);
const AmTexture *am_materials_wall(const AmMaterials *m, const AmLevel *lv, int raw_wall);
const AmTexture *am_materials_floor(const AmMaterials *m);
int am_materials_forest(const AmMaterials *m);
uint32_t am_materials_cap(const AmMaterials *m);   /* representative opaque wall colour, not wall art on top */
void am_materials_reset(void);

#endif
