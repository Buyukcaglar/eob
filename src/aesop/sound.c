/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The SOUND natives (docs/99-phase5.md WP7): init_sound, shutdown_sound, load_sound_block, sound_effect,
   set_sound_status, play_sequence, load_music, unload_music. Re-implemented from the runtime's observed behaviour
   (docs/10-aesop.md §1.1); the drivers themselves (AIL) are replaced by the host's hooks in sound.h.

   State as in the original: a digital (samples) and a music (XMIDI) side, each present or not after init_sound;
   a global enable (set_sound_status); a music driver loaded by load_music. Sound effects are numbered slots
   (0..49 for the block loaded with first bank 0, 50.. for the others) naming a resource; the original packs the
   samples into 64 KB banks first..last of a 960 KB buffer and fails when they do not fit, which is kept so the
   game fails where the original did. */
#include "aesop.h"
#include "sound.h"
#include "music.h"

#include <string.h>

#define NUM_BANKS  15
#define NUM_SLOTS  100
#define BANK_LIMIT 0xFFF0u

AesopSoundHost aesop_sound_host;

static int digital, music, enabled, music_loaded;
static uint16_t bank_used[NUM_BANKS];
static uint32_t slot_res[NUM_SLOTS];
static int slot_used[NUM_SLOTS];
static uint32_t sequence = 0xFFFFFFFFu;     /* the playing sequence's resource, -1 none */

/* the mixer's channels: a sample plays on the first free one, or not at all */
#define NUM_CHANNELS 4
static struct { const uint8_t *p; uint32_t len, pos; int on; } chan[NUM_CHANNELS];

static void stop_samples(void)
{
    memset(chan, 0, sizeof chan);
}

/* the average of the playing channels' samples, as the original's mixers for one to four channels */
void aesop_sound_mix(uint8_t *out, uint32_t n)
{
    uint32_t i;
    int c;
    for (i = 0; i < n; i++) {
        unsigned sum = 0, k = 0;
        for (c = 0; c < NUM_CHANNELS; c++)
            if (chan[c].on) {
                sum += chan[c].p[chan[c].pos++];
                k++;
                if (chan[c].pos >= chan[c].len)
                    chan[c].on = 0;
            }
        out[i] = k ? (uint8_t)(sum / k) : 0x80;
    }
}

static void sound_reset(void)
{
    digital = music = enabled = music_loaded = 0;
    memset(bank_used, 0, sizeof bank_used);
    memset(slot_used, 0, sizeof slot_used);
    sequence = 0xFFFFFFFFu;
    stop_samples();
}

static void stop_sequence(void)
{
    if (sequence != 0xFFFFFFFFu)
        music_stop();
    sequence = 0xFFFFFFFFu;
}

/* init_sound(errprompt): the drivers the host offers. */
static uint32_t n_init_sound(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (digital || music)
        return 0;
    digital = aesop_sound_host.digital ? aesop_sound_host.digital() : 1;
    music = aesop_sound_host.music ? aesop_sound_host.music() : 1;
    music_loaded = 0;
    return 0;
}

static uint32_t n_shutdown_sound(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (!digital && !music)
        return 0;
    stop_samples();
    stop_sequence();
    music_loaded = digital = music = 0;
    return 0;
}

/* load_sound_block(first, last, array): the 0-terminated resource list into banks first..last. */
static uint32_t n_load_sound_block(int32_t argc, const uint32_t *a)
{
    uint32_t first = a[0], last = a[1], b, slot;
    VA p = a[2];
    (void)argc;
    if (!digital)
        return 0;
    if (last >= NUM_BANKS)
        aesop_fatal("load_sound_block: bank %u out of range", last);
    for (b = first; b <= last; b++)
        bank_used[b] = 0;
    for (slot = first ? 50 : 0; ; slot++, p += 4) {
        uint32_t res = rd32(p), size = 0;
        if (!res)
            break;
        if (!res_data(res, &size))
            aesop_fatal("Sound resource %u not found", res);
        for (b = first; b <= last && (uint32_t)bank_used[b] + size - 1 >= BANK_LIMIT; b++)
            ;
        if (b > last)
            aesop_fatal("Sound buffer overflow");
        if (slot >= NUM_SLOTS)
            aesop_fatal("load_sound_block: too many sounds");
        slot_res[slot] = res;
        slot_used[slot] = 1;
        bank_used[b] = (uint16_t)(bank_used[b] + ((size + 15) & ~15u));
    }
    return 0;
}

/* sound_effect(n) */
static uint32_t n_sound_effect(int32_t argc, const uint32_t *a)
{
    uint32_t size;
    const uint8_t *d;
    int c;
    (void)argc;
    if (!digital || !enabled || a[0] >= NUM_SLOTS || !slot_used[a[0]])
        return 0;
    for (c = 0; c < NUM_CHANNELS && chan[c].on; c++)
        ;
    d = res_data(slot_res[a[0]], &size);
    if (c == NUM_CHANNELS || !d || !size)
        return 0;
    chan[c].p = d;
    chan[c].len = size;
    chan[c].pos = 0;
    chan[c].on = 1;
    return 0;
}

/* play_sequence(a, b, c): the sequence for the music driver: a for the MT-32 (A32MT32), c for the PC speaker
   (A32SPKR), b for the others (A32ADLIB, the one music.c models). */
static uint32_t n_play_sequence(int32_t argc, const uint32_t *a)
{
    uint32_t res, size;
    const uint8_t *d;
    int kind = aesop_sound_host.music_kind ? aesop_sound_host.music_kind() : 1;
    (void)argc;
    if (!music || !music_loaded || !enabled)
        return 0;
    res = kind == 0 ? a[0] : kind == 2 ? a[2] : a[1];
    stop_sequence();
    d = res_data(res, &size);
    if (!d)
        aesop_fatal("Music resource %u not found", res);
    sequence = res;
    music_play(d, size);
    return 0;
}

static uint32_t n_load_music(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (music && enabled && !music_loaded)
        music_loaded = 1;
    return 0;
}

static uint32_t n_unload_music(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (!music || !music_loaded)
        return 0;
    stop_sequence();
    music_loaded = 0;
    return 0;
}

/* set_sound_status(on): off stops the sequence and the samples. */
static uint32_t n_set_sound_status(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (!digital && !music)
        return 0;
    if (a[0]) {
        enabled = 1;
        return 0;
    }
    if (music && music_loaded)
        stop_sequence();
    if (digital)
        stop_samples();
    enabled = 0;
    return 0;
}

void sound_register(void)
{
    aesop_on_reset(sound_reset);
    native_register("init_sound", n_init_sound);
    native_register("shutdown_sound", n_shutdown_sound);
    native_register("load_sound_block", n_load_sound_block);
    native_register("sound_effect", n_sound_effect);
    native_register("play_sequence", n_play_sequence);
    native_register("load_music", n_load_music);
    native_register("unload_music", n_unload_music);
    native_register("set_sound_status", n_set_sound_status);
}
