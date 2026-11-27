/* SPDX-License-Identifier: GPL-3.0-or-later */
/* EOB3's music (docs/99-phase5.md WP7, §4.5): XMIDI sequences on an OPL2 as AIL's AdLib driver plays them, with the
   game's Global Timbre Library (STDPATCH.AD). The host gives the library, connects music_opl to its OPL emulator and
   calls music_tick 120 times a second of the audio it renders. */
#ifndef AESOP_MUSIC_H
#define AESOP_MUSIC_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#define MUSIC_TICK_HZ 120                       /* XMIDI's interval rate */
extern void (*music_opl)(uint8_t reg, uint8_t val);
/* XMIDI callback triggers (controller 119): called with the channel and the value as the event plays; EOB3's
   cut-scene player paces itself by them (derived/port/eob3/cine) */
extern void (*music_trigger)(int channel, int value);
/* a MIDI device instead of the OPL (docs/9c-phase8.md section 4.7): the sequence's channel messages and system
   exclusive messages (F0 ... F7) go to music_midi, XMIDI's own controllers (loops, triggers, banks) stay here; with
   music_gm the MT-32's programs are mapped to General MIDI's */
extern void (*music_midi)(const uint8_t *msg, int len);
extern int music_gm;
void music_timbres(const uint8_t *gtl, uint32_t size);   /* the library (kept by the caller) */
void music_play(const uint8_t *xmi, uint32_t size);      /* the first sequence of an XMIDI file, from its start */
void music_stop(void);
int  music_playing(void);
void music_tick(void);

#ifdef __cplusplus
}
#endif
#endif
