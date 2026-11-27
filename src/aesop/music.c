/* SPDX-License-Identifier: GPL-3.0-or-later */
/* XMIDI on an OPL2 (music.h). The sequencer follows the XMIDI format: IFF FORM XDIR / CAT XMID / FORM XMID with a
   TIMB and an EVNT chunk; the events' intervals are counts of 1/120 s; note-ons carry their duration (no note-offs);
   controller 114 selects the patch bank of the next program change, 116/117 are FOR/NEXT loops (116: the count, 0
   for ever; 117: NEXT from 64 on, BREAK below). The voices follow AIL 2's AdLib model: nine melodic voices; timbres
   from the Global Timbre Library (14-byte records: length, transpose, the modulator's 20/40/60/80/E0 registers, the
   feedback/connection byte, the carrier's five); MIDI channel 10's keys as bank 127's timbres at the timbre's fixed
   key; a free voice, else the oldest, for a new note; the carrier's level (and the modulator's for additive
   timbres) scaled by velocity (AIL's sensitivity curve), volume and expression; pitch bend over +-2 semitones; the
   sustain pedal. Written from the formats and by ear: the OPL stream is not compared with AIL's (docs/99-phase5.md
   §4.5). */
#include "music.h"

#include <math.h>
#include <string.h>

void (*music_opl)(uint8_t reg, uint8_t val);
void (*music_trigger)(int channel, int value);
void (*music_midi)(const uint8_t *msg, int len);
int music_gm;

/* the MT-32's 128 preset timbres as General MIDI programs (by their names: Acou Piano 1 -> Acoustic Grand Piano ...);
   an approximation, as every such table is */
static const uint8_t mt32_gm[128] = {
    0, 1, 0, 4, 5, 4, 5, 3, 16, 17, 18, 18, 19, 19, 20, 21,
    6, 6, 6, 7, 7, 7, 8, 8, 62, 63, 62, 63, 38, 39, 38, 39,
    88, 90, 52, 98, 97, 99, 14, 85, 98, 96, 68, 87, 86, 103, 88, 80,
    48, 48, 49, 45, 40, 40, 42, 42, 43, 46, 46, 24, 25, 26, 27, 104,
    32, 32, 33, 34, 36, 37, 35, 35, 73, 73, 72, 72, 74, 75, 64, 65,
    66, 67, 71, 71, 68, 69, 70, 22, 56, 56, 57, 57, 60, 60, 58, 61,
    61, 11, 11, 12, 9, 9, 14, 13, 12, 107, 111, 77, 78, 78, 76, 121,
    47, 117, 118, 115, 118, 116, 118, 119, 115, 112, 55, 124, 123, 94, 98, 122};

static void midi3(uint8_t st, uint8_t a, uint8_t b)
{
    uint8_t m[3];
    m[0] = st;
    m[1] = a;
    m[2] = b;
    music_midi(m, (st & 0xF0) == 0xC0 || (st & 0xF0) == 0xD0 ? 2 : 3);
}

static const uint8_t *gtl;
static uint32_t gtl_size;

#define NV 9
static const uint8_t op_mod[NV] = {0x00, 0x01, 0x02, 0x08, 0x09, 0x0A, 0x10, 0x11, 0x12};
static const uint8_t vel_graph[16] = {82, 85, 88, 91, 94, 97, 100, 103, 106, 109, 112, 115, 118, 121, 124, 127};

static struct {
    int on, sus, ch, note, key, vel;
    uint32_t age;
    const uint8_t *tim;
} vc[NV];
static uint32_t age_clock;

static struct { int program, bank, bank_sel, volume, expr, bend, sustain; } chn[16];

static const uint8_t *pc, *seq_end;
static uint32_t wait;
static int playing, opl_ready;
static struct { const uint8_t *start; int left; } loops[4];
static int nloops;
static struct { uint8_t ch, note; uint32_t left; } pend[256];
static int npend;

static void w(uint8_t reg, uint8_t val)
{
    if (music_opl)
        music_opl(reg, val);
}

void music_timbres(const uint8_t *lib, uint32_t size)
{
    gtl = lib;
    gtl_size = size;
}

/* the timbre's transpose and eleven register bytes, NULL if the library has none */
static const uint8_t *timbre(int bank, int patch)
{
    uint32_t i;
    for (i = 0; gtl && i + 6 <= gtl_size; i += 6) {
        uint32_t off;
        if (gtl[i] == 0xFF || gtl[i + 1] == 0xFF)
            break;
        if (gtl[i] != patch || gtl[i + 1] != bank)
            continue;
        off = gtl[i + 2] | gtl[i + 3] << 8 | gtl[i + 4] << 16 | (uint32_t)gtl[i + 5] << 24;
        if (off + 14 > gtl_size || (gtl[off] | gtl[off + 1] << 8) < 14)
            return NULL;
        return gtl + off + 2;
    }
    return NULL;
}

static uint8_t level(uint8_t ksltl, int v)
{
    int att = (63 - (ksltl & 63)) * v / 127;
    return (uint8_t)((ksltl & 0xC0) | (63 - att));
}

static void voice_volume(int v)
{
    const uint8_t *t = vc[v].tim;
    int c = vc[v].ch, vol = vel_graph[vc[v].vel >> 3] * chn[c].volume / 127 * chn[c].expr / 127;
    w((uint8_t)(0x40 + op_mod[v] + 3), level(t[8], vol));
    w((uint8_t)(0x40 + op_mod[v]), (t[6] & 1) ? level(t[2], vol) : t[2]);
}

static void voice_freq(int v, int keyon)
{
    double semis = vc[v].key + (chn[vc[v].ch].bend - 8192) * 2.0 / 8192.0;
    double fn = 440.0 * pow(2.0, (semis - 69.0) / 12.0) * 1048576.0 / 49716.0;
    int block = 0, fnum;
    while (fn > 1023.0 && block < 7) {
        fn /= 2;
        block++;
    }
    fnum = (int)(fn + 0.5);
    if (fnum > 1023)
        fnum = 1023;
    w((uint8_t)(0xA0 + v), (uint8_t)fnum);
    w((uint8_t)(0xB0 + v), (uint8_t)((keyon ? 0x20 : 0) | block << 2 | fnum >> 8));
}

static void voice_off(int v)
{
    vc[v].on = vc[v].sus = 0;
    voice_freq(v, 0);
    vc[v].age = ++age_clock;
}

static void voice_timbre(int v, const uint8_t *t)
{
    uint8_t m = op_mod[v], c = (uint8_t)(op_mod[v] + 3);
    w((uint8_t)(0x20 + m), t[1]);
    w((uint8_t)(0x60 + m), t[3]);
    w((uint8_t)(0x80 + m), t[4]);
    w((uint8_t)(0xE0 + m), t[5]);
    w((uint8_t)(0xC0 + v), t[6]);
    w((uint8_t)(0x20 + c), t[7]);
    w((uint8_t)(0x60 + c), t[9]);
    w((uint8_t)(0x80 + c), t[10]);
    w((uint8_t)(0xE0 + c), t[11]);
}

static void note_off(int c, int note)
{
    int v;
    if (music_midi) {
        midi3((uint8_t)(0x80 | c), (uint8_t)note, 0);
        return;
    }
    for (v = 0; v < NV; v++)
        if (vc[v].on && !vc[v].sus && vc[v].ch == c && vc[v].note == note) {
            if (chn[c].sustain)
                vc[v].sus = 1;
            else
                voice_off(v);
        }
}

static void note_on(int c, int note, int vel)
{
    const uint8_t *t;
    int v, best = -1, key;
    if (!vel) {
        note_off(c, note);
        return;
    }
    if (music_midi) {
        midi3((uint8_t)(0x90 | c), (uint8_t)note, (uint8_t)vel);
        return;
    }
    if (c == 9) {
        t = timbre(127, note);
        key = t ? t[0] : note;
    } else {
        t = timbre(chn[c].bank, chn[c].program);
        if (!t)
            t = timbre(0, chn[c].program);
        key = note + (t ? (int8_t)t[0] : 0);
    }
    if (!t)
        return;
    for (v = 0; v < NV; v++)
        if (!vc[v].on && (best < 0 || vc[v].age < vc[best].age))
            best = v;
    if (best < 0) {
        for (v = 0; v < NV; v++)
            if (best < 0 || vc[v].age < vc[best].age)
                best = v;
        voice_off(best);
    }
    v = best;
    vc[v].on = 1;
    vc[v].sus = 0;
    vc[v].ch = c;
    vc[v].note = note;
    vc[v].key = key < 0 ? 0 : key > 127 ? 127 : key;
    vc[v].vel = vel;
    vc[v].age = ++age_clock;
    vc[v].tim = t;
    voice_timbre(v, t);
    voice_volume(v);
    voice_freq(v, 1);
}

static void all_off(void)
{
    int v;
    if (music_midi)
        for (v = 0; v < 16; v++) {
            midi3((uint8_t)(0xB0 | v), 64, 0);         /* sustain off, all notes off */
            midi3((uint8_t)(0xB0 | v), 123, 0);
        }
    for (v = 0; v < NV; v++)
        if (vc[v].on)
            voice_off(v);
    npend = 0;
}

static void controller(int c, int cc, int val)
{
    int v;
    if (music_midi && (cc < 110 || cc > 120))     /* XMIDI's own (110-120) stay here */
        midi3((uint8_t)(0xB0 | c), (uint8_t)cc, (uint8_t)val);
    switch (cc) {
    case 7:
    case 11:
        if (cc == 7)
            chn[c].volume = val;
        else
            chn[c].expr = val;
        for (v = 0; v < NV; v++)
            if (vc[v].on && vc[v].ch == c)
                voice_volume(v);
        break;
    case 64:
        chn[c].sustain = val >= 64;
        if (!chn[c].sustain)
            for (v = 0; v < NV; v++)
                if (vc[v].on && vc[v].sus && vc[v].ch == c)
                    voice_off(v);
        break;
    case 119:
        if (music_trigger)
            music_trigger(c, val);
        break;
    case 114:
        chn[c].bank_sel = val;
        break;
    case 116:
        if (nloops < 4) {
            loops[nloops].start = pc;
            loops[nloops].left = val;
            nloops++;
        }
        break;
    case 117:
        if (!nloops)
            break;
        if (val >= 64 && (loops[nloops - 1].left == 0 || --loops[nloops - 1].left > 0))
            pc = loops[nloops - 1].start;
        else
            nloops--;
        break;
    case 121:
        chn[c].volume = 127;
        chn[c].expr = 127;
        chn[c].bend = 8192;
        chn[c].sustain = 0;
        break;
    case 123:
        for (v = 0; v < NV; v++)
            if (vc[v].on && vc[v].ch == c)
                voice_off(v);
        break;
    }
}

static uint32_t vlq(void)
{
    uint32_t n = 0;
    while (pc < seq_end) {
        uint8_t b = *pc++;
        n = n << 7 | (b & 0x7F);
        if (!(b & 0x80))
            break;
    }
    return n;
}

static uint32_t be32(const uint8_t *p) { return (uint32_t)p[0] << 24 | p[1] << 16 | p[2] << 8 | p[3]; }

/* the first EVNT chunk inside the first FORM XMID */
static const uint8_t *find_events(const uint8_t *p, const uint8_t *end, uint32_t *len, int depth)
{
    while (p + 8 <= end && depth < 4) {
        uint32_t n = be32(p + 4);
        const uint8_t *body = p + 8, *next = body + n + (n & 1);
        if (next > end || next < body)
            next = end;
        if (!memcmp(p, "EVNT", 4)) {
            *len = (uint32_t)(next - body < (long)n ? next - body : n);
            return body;
        }
        if ((!memcmp(p, "FORM", 4) || !memcmp(p, "CAT ", 4)) && n >= 4) {
            const uint8_t *r = find_events(body + 4, next, len, depth + 1);
            if (r)
                return r;
        }
        p = next;
    }
    return NULL;
}

void music_stop(void)
{
    all_off();
    playing = 0;
    nloops = 0;
}

int music_playing(void) { return playing; }

void music_play(const uint8_t *xmi, uint32_t size)
{
    uint32_t len = 0;
    const uint8_t *ev;
    int c, v;
    music_stop();
    if (!opl_ready) {
        w(0x01, 0x20);
        w(0x08, 0x00);
        w(0xBD, 0x00);
        for (v = 0; v < NV; v++)
            w((uint8_t)(0xB0 + v), 0);
        opl_ready = 1;
    }
    ev = find_events(xmi, xmi + size, &len, 0);
    if (!ev)
        return;
    for (c = 0; c < 16; c++) {
        chn[c].program = chn[c].bank = chn[c].bank_sel = 0;
        chn[c].volume = chn[c].expr = 127;
        chn[c].bend = 8192;
        chn[c].sustain = 0;
    }
    pc = ev;
    seq_end = ev + len;
    wait = 0;
    playing = 1;
}

static void event(void)
{
    uint8_t st = *pc++;
    int c = st & 15, a, b;
    switch (st & 0xF0) {
    case 0x80:
        a = pc[0];
        pc += 2;
        note_off(c, a);
        break;
    case 0x90:
        a = pc[0];
        b = pc[1];
        pc += 2;
        {
            uint32_t d = vlq();
            note_on(c, a, b);
            if (b && npend < (int)(sizeof pend / sizeof pend[0])) {
                pend[npend].ch = (uint8_t)c;
                pend[npend].note = (uint8_t)a;
                pend[npend].left = d ? d : 1;
                npend++;
            }
        }
        break;
    case 0xA0:
    case 0xE0:
        a = pc[0];
        b = pc[1];
        pc += 2;
        if (music_midi) {
            midi3(st, (uint8_t)a, (uint8_t)b);
            break;
        }
        if ((st & 0xF0) == 0xE0) {
            int v;
            chn[c].bend = a | b << 7;
            for (v = 0; v < NV; v++)
                if (vc[v].on && vc[v].ch == c)
                    voice_freq(v, 1);
        }
        break;
    case 0xB0:
        a = pc[0];
        b = pc[1];
        pc += 2;
        controller(c, a, b);
        break;
    case 0xC0:
        chn[c].program = *pc++;
        chn[c].bank = chn[c].bank_sel;
        if (music_midi)
            midi3(st, (uint8_t)(music_gm && c != 9 ? mt32_gm[chn[c].program & 127] : chn[c].program), 0);
        break;
    case 0xD0:
        if (music_midi)
            midi3(st, pc[0], 0);
        pc++;
        break;
    default:
        if (st == 0xFF) {
            uint8_t type = *pc++;
            uint32_t n = vlq();
            if (type == 0x2F) {
                music_stop();
                return;
            }
            pc += n;
        } else {
            uint32_t n = vlq();
            if (music_midi && st == 0xF0 && !music_gm && n < 512) {     /* the MT-32's set-up */
                uint8_t m[514];
                m[0] = 0xF0;
                memcpy(m + 1, pc, n);
                music_midi(m, (int)n + 1);
            }
            pc += n;
        }
    }
}

void music_tick(void)
{
    int i;
    if (!playing)
        return;
    for (i = 0; i < npend;)
        if (--pend[i].left == 0) {
            note_off(pend[i].ch, pend[i].note);
            pend[i] = pend[--npend];
        } else
            i++;
    if (wait && --wait)
        return;
    while (playing) {
        if (pc >= seq_end) {
            music_stop();
            break;
        }
        if (*pc < 0x80) {
            uint8_t b;
            uint32_t d = 0;
            do
                d += (b = *pc++);
            while (b == 0x7F && pc < seq_end);
            if (d) {
                wait = d;
                break;
            }
            continue;
        }
        event();
    }
}
