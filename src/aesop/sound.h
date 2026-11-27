/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The SOUND natives' host side (sound.c). The sound effects are mixed here as the original's mixer does (four
   channels of the resources' unsigned 8-bit samples at 8000 Hz, averaged); the host pulls the mix with
   aesop_sound_mix. The music is music.c's (XMIDI on OPL). Every hook may be NULL. */
#ifndef AESOP_SOUND_H
#define AESOP_SOUND_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    int  (*digital)(void);                  /* samples available (default 1) */
    int  (*music)(void);                    /* music available (default 1) */
    int  (*music_kind)(void);               /* 0 MT-32, 1 AdLib (default), 2 PC speaker: play_sequence picks */
} AesopSoundHost;

extern AesopSoundHost aesop_sound_host;

#define AESOP_PCM_RATE 8000
void aesop_sound_mix(uint8_t *out, uint32_t n);   /* the next n samples of the effects' mix (unsigned 8-bit) */
void sound_register(void);

#ifdef __cplusplus
}
#endif
#endif
