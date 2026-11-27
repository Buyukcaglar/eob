/* SPDX-License-Identifier: GPL-3.0-or-later */
/* cinerun: plays one of EOB3's cut-scenes with the native player (derived/port/eob3/cine) without a screen or sound
   and writes the trace of the oracle's CineSession (tools/oracle/cine.py) for tools/aesop/cine_check.py (docs/
   99-phase5.md WP10, Q6):

     cinerun GFF SCENE [OUT [START]]   SCENE 1 INTRO, 2 LICH, 3 DARK, 4 FINALE; OUT default stdout ('-')

   With EOB_CINE_MIDI=FILE the song's MIDI messages (music.c's music_midi, as music=mt32 sends them to a device; gm
   with EOB_CINE_MIDI_GM set) go to FILE, one a line in hex (tools/aesop/midi_check.py, docs/9c-phase8.md E6).

   'T n sha1' at every music trigger that moves the counter (n its value before, sha1 the screen as the CRTC shows
   it, 64000 indices, then the DAC), 'E n sha1' at the end. The music is the scene's song on the XMIDI player of
   src/aesop/music.c, without an OPL: only its callback triggers matter here.

   Time is the oracle's machine with an infinitely fast CPU: the player's work takes none; the music advances at
   every IRQ0 of AIL's PIT rate (divisor 9943, 120 Hz, from time 0), the song's first events at the first moment the
   player waits after the song starts (in the original an interrupt 50 us after it, during the next flip's wait); a page
   flip waits for the next vertical retrace (70 Hz from time 0), so a transition's steps fall between the music's
   triggers as on the original. START is the time the scene's first script op runs, as a fraction 'a/b' of seconds;
   by default 821/1400, the end of the 42nd retrace (41 frames and the oracle's retrace of 1/1400 s): CINE's start-up
   waits that long on the oracle, for every scene and CPU speed. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "music.h"
#include "cine.h"
#include "pc.h"                         /* SHA-1 (src/platform/pc/sha1.c) */

static FILE *out;
static FILE *midi_out;                  /* EOB_CINE_MIDI: the song's MIDI messages, one a line in hex (docs/9c E6) */

static void midi_log(const uint8_t *m, int len)
{
    int i;
    for (i = 0; i < len; i++)
        fprintf(midi_out, i ? " %02x" : "%02x", m[i]);
    fputc('\n', midi_out);
}
static uint8_t dac0[768];
static uint32_t ticks;

/* the clock, in units of 1/(1193182 * 70) s: a PIT tick is 70, a frame 1193182 */
#define IRQ_PERIOD (9943ull * 70)
#define FRAME 1193182ull
#define UNITS_PER_S (1193182ull * 70)
static uint64_t now = 821 * UNITS_PER_S / 1400, next_irq;
static int playing, first;          /* the song's first events not played yet */

static void first_events(void)
{
    if (first) {
        first = 0;
        music_tick();
    }
}

static void tick(void)
{
    now = next_irq;
    next_irq += IRQ_PERIOD;
    music_tick();
    ticks++;
}

/* the BIOS's mode 13h DAC (tools/oracle/hw.py _vga_default_palette) */
static void default_dac(uint8_t *p)
{
    static const uint8_t ega[16][3] = {{0, 0, 0}, {0, 0, 42}, {0, 42, 0}, {0, 42, 42}, {42, 0, 0}, {42, 0, 42},
                                       {42, 21, 0}, {42, 42, 42}, {21, 21, 21}, {21, 21, 63}, {21, 63, 21},
                                       {21, 63, 63}, {63, 21, 21}, {63, 21, 63}, {63, 63, 21}, {63, 63, 63}};
    static const uint8_t grey[16] = {0, 5, 8, 11, 14, 17, 20, 24, 28, 32, 36, 40, 45, 50, 56, 63};
    static const uint8_t lv[9][5] = {{0, 16, 31, 47, 63}, {31, 39, 47, 55, 63}, {45, 49, 54, 58, 63},
                                     {0, 7, 14, 21, 28}, {14, 17, 21, 24, 28}, {20, 22, 24, 26, 28},
                                     {0, 4, 8, 12, 16}, {8, 10, 12, 14, 16}, {11, 12, 13, 15, 16}};
    int i, k, n = 0;
    for (i = 0; i < 16; i++, n++)
        memcpy(p + 3 * n, ega[i], 3);
    for (i = 0; i < 16; i++, n++)
        p[3 * n] = p[3 * n + 1] = p[3 * n + 2] = grey[i];
    for (k = 0; k < 9; k++) {
        const uint8_t *u = lv[k];
        uint8_t lo = u[0], hi = u[4];
        for (i = 0; i < 4; i++, n++) { p[3 * n] = u[i]; p[3 * n + 1] = lo; p[3 * n + 2] = hi; }
        for (i = 0; i < 4; i++, n++) { p[3 * n] = hi; p[3 * n + 1] = lo; p[3 * n + 2] = u[4 - i]; }
        for (i = 0; i < 4; i++, n++) { p[3 * n] = hi; p[3 * n + 1] = u[i]; p[3 * n + 2] = lo; }
        for (i = 0; i < 4; i++, n++) { p[3 * n] = u[4 - i]; p[3 * n + 1] = hi; p[3 * n + 2] = lo; }
        for (i = 0; i < 4; i++, n++) { p[3 * n] = lo; p[3 * n + 1] = hi; p[3 * n + 2] = u[i]; }
        for (i = 0; i < 4; i++, n++) { p[3 * n] = lo; p[3 * n + 1] = u[4 - i]; p[3 * n + 2] = hi; }
    }
    memset(p + 3 * n, 0, 768 - 3 * n);
}

static void record(char kind)
{
    static uint8_t scr[64000];
    Sha1 s;
    uint8_t d[20];
    char hex[41];
    cine_screen(scr);
    sha1_init(&s);
    sha1_update(&s, scr, sizeof scr);
    sha1_update(&s, cine_dac(), 768);
    sha1_final(&s, d);
    sha1_hex(d, hex);
    fprintf(out, "%c %u %s\n", kind, cine_counter(), hex);
}

static void trigger(int channel, int value)
{
    (void)channel;
    if (value == 0x7F)
        record('T');
    cine_trigger(value);
}

static void no_opl(uint8_t reg, uint8_t val) { (void)reg; (void)val; }

static int wait(void *ud)
{
    uint16_t c = cine_counter();
    (void)ud;
    first_events();
    while (cine_counter() == c) {
        if (!playing || !music_playing()) {
            fprintf(stderr, "cinerun: the music ended while the scene waits (counter %u, tick %u)\n", c, ticks);
            return 0;
        }
        tick();
    }
    return 1;
}

/* a flip: the CRTC shows the other page now; the player goes on at the next retrace, the music plays until then */
static void flip(void *ud)
{
    uint64_t v = (now / FRAME + 1) * FRAME;
    (void)ud;
    first_events();
    while (playing && music_playing() && next_irq < v)
        tick();
    now = v;
}

static void song(void *ud, const uint8_t *xmi, uint32_t size)
{
    (void)ud;
    music_play(xmi, size);
    playing = 1;
    next_irq = (now / IRQ_PERIOD + 1) * IRQ_PERIOD;
    first = 1;
}

int main(int argc, char **argv)
{
    FILE *f;
    long n;
    uint8_t *gff;
    int rc;
    cine_host h = {0};
    if (argc < 3) {
        fprintf(stderr, "usage: cinerun GFF SCENE [OUT]\n");
        return 2;
    }
    f = fopen(argv[1], "rb");
    if (!f) {
        perror(argv[1]);
        return 2;
    }
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fseek(f, 0, SEEK_SET);
    gff = malloc((size_t)n);
    if (!gff || fread(gff, 1, (size_t)n, f) != (size_t)n) {
        fprintf(stderr, "cinerun: cannot read %s\n", argv[1]);
        return 2;
    }
    fclose(f);
    out = argc > 3 && strcmp(argv[3], "-") ? fopen(argv[3], "wb") : stdout;
    if (argc > 4) {
        unsigned long long a = 0, b = 1;
        if (sscanf(argv[4], "%llu/%llu", &a, &b) != 2 || !b) {
            fprintf(stderr, "cinerun: START is a/b seconds\n");
            return 2;
        }
        now = (uint64_t)a * UNITS_PER_S / b;   /* fits for a < 2.2e11 */
    }
    if (!out) {
        perror(argv[3]);
        return 2;
    }
    default_dac(dac0);
    music_opl = no_opl;
    music_trigger = trigger;
    if (getenv("EOB_CINE_MIDI")) {      /* the music as music=mt32 (or EOB_CINE_MIDI_GM: gm) sends it to a device */
        midi_out = fopen(getenv("EOB_CINE_MIDI"), "w");
        if (!midi_out) {
            perror(getenv("EOB_CINE_MIDI"));
            return 2;
        }
        music_midi = midi_log;
        music_gm = getenv("EOB_CINE_MIDI_GM") != NULL;
    }
    h.wait = wait;
    h.song = song;
    h.flip = flip;
    fprintf(out, "CINETRACE 1\n");
    rc = cine_play(gff, (uint32_t)n, atoi(argv[2]), dac0, &h);
    if (rc < 0) {
        fprintf(stderr, "cinerun: %s\n", cine_error());
        return 1;
    }
    if (rc > 0)
        record('E');
    if (midi_out)
        fclose(midi_out);
    fclose(out);
    return rc > 0 ? 0 : 1;
}
