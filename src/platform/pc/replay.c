/* SPDX-License-Identifier: GPL-3.0-or-later */
/* replay.c: PC_REPLAY, the check against the oracle (docs/98-phase4.md section 4.6, WP8). The oracle's schedule
   (EOBSCHED 1, tools/oracle/schedule.py) says after how many of the main program's sync events each interrupt, mouse
   call, mouse movement, mark and PIT period came, and what the main program read from the ports and DOS calls whose
   values depend on time. Here they come at the same sync events, and the same digests (EOBDIGEST 1) are written:
   the game state at each IRQ0, the OPL writes, the screen at each mark. tools/port/check.py compares the files.

   The sync events counted (machine.c): the program's accesses to the variables of S (lower16 --sync: one per
   access of the C), IN and OUT, INT 16h, 1Ah and 33h, setvect (DOS 25h). No time passes in this mode: the schedule is the clock. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pc.h"

typedef struct { char kind; uint64_t c; uint32_t a[6]; char name[32]; } Item;
/* an observation and the window of sync events it was made in: after the item before it, up to the one after */
typedef struct { char kind; uint32_t a, b; uint64_t lo, hi; } Obs;

static Item *items;
static size_t nitems, item_pos;
static Obs *obs;
static size_t nobs, obs_pos;
static FILE *out;
static int stride = 1;
static uint32_t irq0;
static Sha1 opl;
static size_t (*state_fn)(uint8_t *buf, size_t cap);
static int obs_warned, drift_warned;
static uint8_t state_buf[0x40000];
void (*pc_on_mark)(const char *name);
void (*pc_on_replay_irq0)(void);

static void *grow(void *p, size_t *cap, size_t n, size_t size)
{
    if (n < *cap)
        return p;
    *cap = *cap ? *cap * 2 : 4096;
    p = realloc(p, *cap * size);
    if (!p)
        pc_fatal("replay: out of memory");
    return p;
}

int replay_open(const char *sched, const char *digests, int every)
{
    FILE *f = fopen(sched, "r");
    char line[256];
    size_t icap = 0, ocap = 0, open_from = 0;
    uint64_t last_c = 0;
    if (!f) {
        fprintf(stderr, "eob: cannot read %s\n", sched);
        return 0;
    }
    if (!fgets(line, sizeof line, f) || strncmp(line, "EOBSCHED 1", 10)) {
        fprintf(stderr, "eob: %s is no EOBSCHED 1 file\n", sched);
        fclose(f);
        return 0;
    }
    while (fgets(line, sizeof line, f)) {
        char k = line[0];
        if (k == 'R' || k == 'D') {
            Obs o;
            o.kind = k;
            o.lo = last_c;
            o.hi = UINT64_MAX;
            if (sscanf(line + 1, (k == 'R') ? "%x %x" : "%u %x", &o.a, &o.b) != 2)
                continue;
            obs = (Obs *)grow(obs, &ocap, nobs, sizeof(Obs));
            obs[nobs++] = o;
        } else if (k == 'I' || k == 'C' || k == 'M' || k == 'K' || k == 'T' || k == 'E') {
            Item it;
            unsigned long long c;
            int n;
            memset(&it, 0, sizeof it);
            it.kind = k;
            if (sscanf(line + 1, "%llu%n", &c, &n) != 1)
                continue;
            it.c = c;
            last_c = c;
            for (; open_from < nobs; open_from++)
                obs[open_from].hi = c;
            if (k == 'I')
                it.a[1] = 0xFFFF, sscanf(line + 1 + n, "%u %x", &it.a[0], &it.a[1]);
            else if (k == 'C')
                sscanf(line + 1 + n, "%x %x %x %x %x %x", &it.a[0], &it.a[1], &it.a[2], &it.a[3], &it.a[4], &it.a[5]);
            else if (k == 'M')
                sscanf(line + 1 + n, "%u %u %u", &it.a[0], &it.a[1], &it.a[2]);
            else if (k == 'K')
                sscanf(line + 1 + n, "%31s", it.name);
            else if (k == 'T')
                sscanf(line + 1 + n, "%u", &it.a[0]);
            items = (Item *)grow(items, &icap, nitems, sizeof(Item));
            items[nitems++] = it;
        }
    }
    fclose(f);
    out = fopen(digests, "w");
    if (!out) {
        fprintf(stderr, "eob: cannot write %s\n", digests);
        return 0;
    }
    fprintf(out, "EOBDIGEST 1\n");
    stride = every > 0 ? every : 1;
    sha1_init(&opl);
    return 1;
}

void replay_set_state(size_t (*fn)(uint8_t *buf, size_t cap)) { state_fn = fn; }

void replay_opl(uint16_t port, uint8_t v)
{
    uint8_t b[2];
    b[0] = (uint8_t)(port & 1);
    b[1] = v;
    sha1_update(&opl, b, 2);
}

static void hex_of(Sha1 *s, char hex[41])
{
    uint8_t d[20];
    Sha1 c = *s;
    sha1_final(&c, d);
    sha1_hex(d, hex);
}

static void frame_hash(char hex[41])
{
    Sha1 s;
    sha1_init(&s);
    video_hash(&s);                     /* every mode, as the oracle (video.c) */
    hex_of(&s, hex);
}

/* the digests due (the IRQ0s and marks of this sync event's batch): the state and the screen as the event finds
   them, as the oracle takes them at its first sync event after the delivery */
typedef struct { char kind; uint32_t j, tick; uint64_t c; const char *name; } Pending;
static Pending pending[4096];
static int npending;

static void flush(void)
{
    char hs[41] = "", ho[41];
    int i;
    size_t n = 0, k;
    const char *dump = getenv("EOB_DIGEST_BYTES");     /* debugging: the first bytes digested */
    const char *at = getenv("EOB_STATE_AT");            /* debugging: the state's bytes at that IRQ0 to a file */
    for (i = 0; i < npending; i++) {
        Pending *p = &pending[i];
        if (p->kind == 'K') {
            char h[41];
            frame_hash(h);
            fprintf(out, "K %s %s\n", p->name, h);
            if (getenv("EOB_MARK_RAW")) {      /* debugging: the bytes hashed, to a file */
                char path[64];
                Sha1 s;
                snprintf(path, sizeof path, "native-mark-%s.raw", p->name);
                sha1_init(&s);
                video_raw(&s, path);
            }
            if (pc_on_mark)
                pc_on_mark(p->name);
            if (getenv("EOB_MARK_SHOT") && pc_vga.mode == 0x13) {     /* debugging: the screen as a PPM file */
                char path[64];
                FILE *f;
                snprintf(path, sizeof path, "native-mark-%s.ppm", p->name);
                f = fopen(path, "wb");
                if (f) {
                    const uint8_t *v = pc_mem() + 0xA0000;
                    int q;
                    fprintf(f, "P6\n320 200\n255\n");
                    for (q = 0; q < 64000; q++) {
                        const uint8_t *c = pc_vga.dac + v[q] * 3;
                        fputc((c[0] << 2 | c[0] >> 4) & 0xFF, f);
                        fputc((c[1] << 2 | c[1] >> 4) & 0xFF, f);
                        fputc((c[2] << 2 | c[2] >> 4) & 0xFF, f);
                    }
                    fclose(f);
                }
            }
            fprintf(stderr, "  mark %-12s tick %6u frame %s\n", p->name, pc_tick(), h);
            continue;
        }
        if (!hs[0]) {
            Sha1 s;
            n = state_fn ? state_fn(state_buf, sizeof state_buf) : 0;
            if (at && (uint32_t)atoi(at) == p->j) {
                FILE *f = fopen("native-state.bin", "wb");
                if (f) {
                    fwrite(state_buf, 1, n, f);
                    fclose(f);
                }
            }
            sha1_init(&s);
            sha1_update(&s, state_buf, n);
            hex_of(&s, hs);
        }
        hex_of(&opl, ho);
        fprintf(out, "I %u %llu %u %s", p->j, (unsigned long long)p->c, p->tick, hs);
        if (dump) {
            fputc(' ', out);
            for (k = 0; k < n && k < (size_t)atoi(dump); k++)
                fprintf(out, "%02x", state_buf[k]);
        }
        fprintf(out, " %s\n", ho);
    }
    npending = 0;
}

static void due(char kind, uint64_t c, const char *name)
{
    if (npending == (int)(sizeof pending / sizeof pending[0]))
        flush();
    pending[npending].kind = kind;
    pending[npending].j = irq0;
    pending[npending].tick = pc_tick();
    pending[npending].c = c;
    pending[npending].name = name;
    npending++;
}

/* before the main program's sync event c + 1: what the oracle's schedule has after c events */
void replay_before_event(uint64_t c)
{
    while (item_pos < nitems && items[item_pos].c <= c) {
        Item *it = &items[item_pos++];
        switch (it->kind) {
        case 'T':
            pc_replay_tick(it->a[0]);
            break;
        case 'I':
            if (it->a[0] == 0 && ++irq0 % stride == 0)
                due('I', c, NULL);
            pc_replay_irq((int)it->a[0], (int)it->a[1]);
            if (it->a[0] == 0 && pc_on_replay_irq0)
                pc_on_replay_irq0();
            break;
        case 'C':
            pc_replay_callback((int16_t)it->a[0], (int16_t)it->a[1], (int16_t)it->a[2], (int16_t)it->a[3],
                               (int16_t)it->a[4], (int16_t)it->a[5]);
            break;
        case 'M':
            bios_mouse_event((int)it->a[0], (int)it->a[1], (int)it->a[2]);
            break;
        case 'K':
            due('K', c, it->name);
            break;
        case 'E':
            replay_end(c);
            break;
        }
    }
    if (npending)
        flush();
}

void replay_end(uint64_t c)
{
    if (!out)
        return;
    flush();
    fprintf(out, "E %llu\n", (unsigned long long)c);
    fclose(out);
    out = NULL;
    fprintf(stderr, "eob: replay schedule ended at sync event %llu\n", (unsigned long long)c);
    fflush(stderr);
    exit(0);
}

static const Obs *next_obs(char kind, uint32_t a)
{
    const Obs *o;
    if (obs_pos >= nobs) {
        if (!obs_warned++)
            pc_log("replay: no observation left for %c %x", kind, a);
        return NULL;
    }
    o = &obs[obs_pos];
    if (!drift_warned && (pc_sync_count() < o->lo || pc_sync_count() > o->hi)) {
        /* the native program made this observation at another sync event than the original: its events have
           drifted (the counts in the digests come from the schedule and cannot show it) */
        drift_warned = 1;
        fprintf(stderr, "eob: replay: observation %lu (%c %x) at sync event %llu, the oracle's at %llu-%llu\n",
                (unsigned long)obs_pos, o->kind, o->a, (unsigned long long)pc_sync_count(),
                (unsigned long long)o->lo, (unsigned long long)o->hi);
        fprintf(out, "S %lu %c %x %llu %llu-%llu\n", (unsigned long)obs_pos, o->kind, o->a,
                (unsigned long long)pc_sync_count(), (unsigned long long)o->lo, (unsigned long long)o->hi);
    }
    if (o->kind != kind || o->a != a) {
        if (!obs_warned++)
            fprintf(stderr, "eob: replay: observation %lu is %c %x, the program wants %c %x\n",
                    (unsigned long)obs_pos, o->kind, o->a, kind, a);
        return NULL;
    }
    obs_pos++;
    return o;
}

/* a port read of the main program whose value depends on time: 1 and *v from the schedule */
int replay_port(uint16_t port, uint32_t *v)
{
    const Obs *o;
    if (!(port == 0x3DA || port == 0x3BA || port == 0x40 || port == 0x41 || port == 0x42 || port == 0x60 ||
          port == 0x64 || port == 0x388))
        return 0;
    o = next_obs('R', port);
    if (!o)
        return 0;
    *v = o->b;
    return 1;
}

unsigned long replay_obs_pos(void) { return (unsigned long)obs_pos; }

int replay_dos_time(int which, uint32_t *v)
{
    const Obs *o = next_obs('D', (uint32_t)which);
    if (!o)
        return 0;
    *v = o->b;
    return 1;
}
