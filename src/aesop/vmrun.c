/* SPDX-License-Identifier: GPL-3.0-or-later */
/* vmrun: runs an AESOP program without a screen or sound and writes the VM trace in the format of the oracle's
   tools/oracle/aesop_trace.py (one line per dispatch and per native call; runs of dispatch_event compressed).
   For development and the check (WP4, WP9):

     vmrun EYE.RES start [--trace FILE] [--sched FILE] [--max N] [--stub] [--timer K] [--root DIR]

   --sched F  the oracle's input schedule (vmsched.txt): timer ticks, keys, mouse moves and buttons, rnd's seed,
              each delivered at its sync point (native calls so far, poll)
   --timer K  without a schedule: a 60 Hz timer tick before every K-th native call
   --stub     unimplemented natives return 0 instead of stopping
   --max N    stop after N native calls
   --root DIR the game's directory for its files (SAVEGAME\...); default the current directory
   --inspect-out F  the inspector's views at each replay mark (src/inspect/inspect3.c; tools/inspect/check.py)
   --automap-test N  the automap (src/automap/) follows the game at each timer tick and is opened, drawn with every
              layer and closed every N ticks (docs/9a-phase6.md exit criterion A6: the trace must not change);
              --automap-shot F.png its full map at the end, --automap-reveal every square seen, --automap-dir D
              where its sidecars go (none without it); --automap-script F --automap-shots D: am_script at the end
   The program is started again after an exit with code 127 (launch); helpers are skipped, as the oracle's
   `helpers=skip`, or stand in by the files they wrote in the oracle's run (`--helpers FILE`: lines `launch-number
   TAB path TAB source`, the oracle's helpers.txt), copied below the root at that launch. The trace also has the
   oracle's statics records (`S index bytes`, after a dispatch_event that follows any dispatch) and, at the
   schedule's `K` records, the frame of each replay mark (`K n sha1` of the screen and the DAC). */
#include "aesop.h"
#include "graphics.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pc.h"                         /* SHA-1 (src/platform/pc/sha1.c) */
#include "../inspect/inspect.h"
#include "../automap/automap.h"
#ifdef _WIN32
#include <direct.h>
#define make_dir(p) _mkdir(p)
#else
#include <sys/stat.h>
#define make_dir(p) mkdir(p, 0777)
#endif

void eob3_natives_register(void);
extern uint8_t aesop_lowmem[0x600];
extern uint32_t (*bios_tick)(void);

static FILE *tf;
static uint64_t max_calls = (uint64_t)-1, timer_every;
static unsigned dispatch_run;
static const int native_dispatch_event = 25;

typedef struct { uint64_t k; uint32_t j; char kind; int32_t v[3]; } Sched;
static Sched *sched;
static size_t nsched, isched;
static int32_t seeds[64];
static int nseeds, iseed;

static void flush_run(void);
static const char *helpers_file;
static int launches;

/* the files helper launch n wrote in the oracle's run, put below the file root */
static void helper_files(int n)
{
    char line[2048];
    FILE *f = helpers_file ? fopen(helpers_file, "r") : NULL;
    if (!f)
        return;
    while (fgets(line, sizeof line, f)) {
        char *rel = strchr(line, '\t'), *src, *p, dst[1024];
        FILE *in, *out;
        if (!rel || atoi(line) != n)
            continue;
        *rel++ = 0;
        src = strchr(rel, '\t');
        if (!src)
            continue;
        *src++ = 0;
        src[strcspn(src, "\r\n")] = 0;
        snprintf(dst, sizeof dst, "%s/%s", aesop_file_root[0] ? aesop_file_root : ".", rel);
        for (p = dst + strlen(aesop_file_root) + 1; (p = strchr(p, '/')) != NULL; p++) {
            *p = 0;
            make_dir(dst);
            *p = '/';
        }
        in = fopen(src, "rb");
        out = fopen(dst, "wb");
        if (!in || !out) {
            fprintf(stderr, "vmrun: helper file %s -> %s failed\n", src, dst);
            exit(1);
        }
        {
            char buf[8192];
            size_t k;
            while ((k = fread(buf, 1, sizeof buf, in)) > 0)
                fwrite(buf, 1, k, out);
        }
        fclose(in);
        fclose(out);
        fprintf(stderr, "vmrun: launch %d: %s from the helper's run\n", n, rel);
    }
    fclose(f);
}
static unsigned long n_exec, exec_seen;
static uint8_t *statics[NUM_OBJECTS];
static uint32_t statics_len[NUM_OBJECTS];

static void put_hex(const uint8_t *p, uint32_t n)
{
    static const char hx[] = "0123456789abcdef";
    uint32_t i;
    if (!n)
        fputc('.', tf);
    for (i = 0; i < n; i++) {
        fputc(hx[p[i] >> 4], tf);
        fputc(hx[p[i] & 15], tf);
    }
}

/* each object whose instance data (after the thunk handle) changed since the last record, as the oracle's */
static void t_statics(void)
{
    uint32_t i;
    for (i = 0; i < NUM_OBJECTS; i++) {
        HRES h = objlist[i];
        if (h == HNONE || h == 0) {
            if (statics[i]) {
                flush_run();
                fprintf(tf, "0 S %u -\n", i);
                free(statics[i]);
                statics[i] = NULL;
            }
            continue;
        }
        {
            uint32_t size = h_size(h), n = size > 4 ? size - 4 : 0;
            const uint8_t *p = n ? (const uint8_t *)vm_ptr(h_addr(h) + 4, n) : (const uint8_t *)"";
            if (statics[i] && statics_len[i] == n && !memcmp(statics[i], p, n))
                continue;
            free(statics[i]);
            statics[i] = (uint8_t *)malloc(n ? n : 1);
            memcpy(statics[i], p, n);
            statics_len[i] = n;
            flush_run();
            fprintf(tf, "0 S %u ", i);
            put_hex(p, n);
            fputc('\n', tf);
        }
    }
}

static FILE *inspect_out;               /* --inspect-out FILE */
static int automap_on, automap_test;    /* --automap-test N */
static const char *automap_shot, *automap_dir, *automap_script, *automap_shots;

static void automap_tick(void)
{
    static uint32_t n;
    static uint32_t px[640 * 400];
    AmFrame f;
    am_update();
    if (!automap_test || ++n % (uint32_t)automap_test)
        return;
    f.px = px;
    f.w = 640;
    f.h = 400;
    f.pitch = 640;
    am_key(AMK_TAB, 0);
    am_key('m', 0);
    am_key('w', 0);
    am_key('z', 0);
    am_mouse(320, 200, 0, 0);
    am_draw(&f);
    /* Exercise both renderers and a reversible quarter-turn, regardless of the saved style. */
    am_key('e', 0);
    am_draw(&f);
    am_key('q', 0);
    am_key('t', 0);
    am_key('e', 0);
    am_draw(&f);
    am_key('q', 0);
    am_key('t', 0);
    am_key(AMK_PGUP, 0);
    am_draw(&f);
    am_key(AMK_PGDN, 0);
    am_key(']', 0);
    am_draw(&f);
    am_key(AMK_HOME, 0);
    am_key('z', 0);
    am_key('w', 0);
    am_key('m', 0);
    am_set_open(0);
    f.w = 200;
    am_draw_panel(&f);
}

static void automap_at_exit(void)
{
    if (automap_shot && am_shot_png(automap_shot, 640, 400, 0))
        fprintf(stderr, "vmrun: cannot write %s\n", automap_shot);
    if (automap_script && am_script(automap_script, automap_shots ? automap_shots : "."))
        fprintf(stderr, "vmrun: the automap script %s failed\n", automap_script);
}

static void t_frame(int n)
{
    Sha1 s;
    uint8_t d[20];
    char hex[41];
    sha1_init(&s);
    if (!gfx_active) {
        /* no init_graphics yet (a start after a launch: the helper left the PC in text mode): the oracle's frame
           of a blank 80x25 text screen, 'T' and 2000 cells of a space in light grey */
        static const uint8_t tag = 'T', cell[2] = {0x20, 0x07};
        int i;
        sha1_update(&s, &tag, 1);
        for (i = 0; i < 2000; i++)
            sha1_update(&s, cell, 2);
    } else {
        sha1_update(&s, gfx_screen, sizeof gfx_screen);
        sha1_update(&s, gfx_dac, sizeof gfx_dac);
    }
    sha1_final(&s, d);
    sha1_hex(d, hex);
    fprintf(tf, "0 K %d %s\n", n, hex);
    if (inspect_out) {                  /* the inspector's views at the mark (tools/inspect/check.py) */
        char name[16];
        snprintf(name, sizeof name, "%d", n);
        insp_write(inspect_out, name);
        fflush(inspect_out);
    }
}

static void flush_run(void)
{
    if (dispatch_run && tf)
        fprintf(tf, "  dispatch_event x%u\n", dispatch_run);
    dispatch_run = 0;
}

static void t_dispatch(uint32_t index, uint32_t msg, uint32_t vector)
{
    n_exec++;
    flush_run();
    fprintf(tf, "0 E %d %d %d\n", (int32_t)index, (int32_t)msg, (int32_t)vector);
}

static void t_native(int idx, int32_t argc, const uint32_t *args, uint32_t result)
{
    int i;
    if (idx == native_dispatch_event) {
        dispatch_run++;
        if (n_exec != exec_seen) {
            exec_seen = n_exec;
            t_statics();
        }
        return;
    }
    flush_run();
    fprintf(tf, "0 N %s(", native_names[idx]);
    for (i = 0; i < argc && i < 32; i++)
        fprintf(tf, "%s%d", i ? "," : "", (int32_t)args[i]);
    fprintf(tf, ") = %d\n", (int32_t)result);
}

static void stop(const char *why)
{
    flush_run();
    if (tf)
        fclose(tf);
    fprintf(stderr, "vmrun: %s after %llu native calls\n", why, (unsigned long long)native_calls);
    exit(0);
}

static void sync(void)
{
    if (native_calls >= max_calls)
        stop("stopped");
    if (sched) {
        while (isched < nsched && sched[isched].k == native_calls && sched[isched].j == aesop_poll) {
            Sched *s = &sched[isched++];
            switch (s->kind) {
            case 'T':
                input_timer();
                if (s->v[0] >= 0)
                    input_key((uint32_t)s->v[0]);
                if (automap_on)
                    automap_tick();
                break;
            case 'M': mouse_hw_move(s->v[0], s->v[1]); break;
            case 'B': input_mouse_buttons(s->v[0], s->v[1]); break;
            case 'K':
                if (tf) {
                    flush_run();
                    t_frame(s->v[0]);
                }
                break;
            }
        }
        if (isched < nsched && (sched[isched].k < native_calls ||
                                (sched[isched].k == native_calls && sched[isched].j < aesop_poll))) {
            fprintf(stderr, "vmrun: input for sync point %llu/%u missed (now %llu/%u)\n",
                    (unsigned long long)sched[isched].k, sched[isched].j, (unsigned long long)native_calls,
                    aesop_poll);
            stop("diverged");
        }
        if (isched == nsched && (aesop_poll > 1000 || !nsched || native_calls > sched[nsched - 1].k + 20000))
            stop("schedule exhausted");
    } else if (timer_every && aesop_poll == 0 && native_calls % timer_every == 0)
        input_timer();
    else if (timer_every && aesop_poll)
        input_timer();
}

static uint32_t next_seed(void)
{
    return iseed < nseeds ? (uint32_t)seeds[iseed++] : 0;
}

static void load_sched(const char *path)
{
    FILE *f = fopen(path, "r");
    char line[256];
    size_t cap = 0;
    if (!f) {
        fprintf(stderr, "vmrun: cannot read %s\n", path);
        exit(1);
    }
    while (fgets(line, sizeof line, f)) {
        Sched s;
        unsigned long long k;
        memset(&s, 0, sizeof s);
        if (sscanf(line, "%llu %u %c %d %d %d", &k, &s.j, &s.kind, &s.v[0], &s.v[1], &s.v[2]) < 3)
            continue;
        s.k = k;
        if (s.kind == 'S') {
            if (nseeds < 64)
                seeds[nseeds++] = s.v[0];
            continue;
        }
        if (nsched == cap) {
            cap = cap ? cap * 2 : 1024;
            sched = (Sched *)realloc(sched, cap * sizeof(Sched));
        }
        sched[nsched++] = s;
    }
    fclose(f);
    if (!sched)
        sched = (Sched *)malloc(sizeof(Sched));
    bios_tick = next_seed;
}

int main(int argc, char **argv)
{
    int32_t i, rtn = 0;
    jmp_buf jb;
    if (argc < 3) {
        fprintf(stderr, "usage: vmrun EYE.RES program [--trace FILE] [--sched FILE] [--max N] [--stub] [--timer K]\n");
        return 2;
    }
    for (i = 3; i < argc; i++) {
        if (!strcmp(argv[i], "--trace") && i + 1 < argc)
            tf = fopen(argv[++i], "w");
        else if (!strcmp(argv[i], "--sched") && i + 1 < argc)
            load_sched(argv[++i]);
        else if (!strcmp(argv[i], "--max") && i + 1 < argc)
            max_calls = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(argv[i], "--timer") && i + 1 < argc)
            timer_every = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(argv[i], "--root") && i + 1 < argc)
            snprintf(aesop_file_root, sizeof aesop_file_root, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--helpers") && i + 1 < argc)
            helpers_file = argv[++i];
        else if (!strcmp(argv[i], "--inspect-out") && i + 1 < argc) {
            if (!(inspect_out = fopen(argv[++i], "w"))) {
                fprintf(stderr, "vmrun: cannot write %s\n", argv[i]);
                return 2;
            }
            fprintf(inspect_out, "EOBINSPECT 1\n");
        }
        else if (!strcmp(argv[i], "--automap-test") && i + 1 < argc) {
            automap_on = 1;
            automap_test = atoi(argv[++i]);
        } else if (!strcmp(argv[i], "--automap-shot") && i + 1 < argc) {
            automap_on = 1;
            automap_shot = argv[++i];
            atexit(automap_at_exit);
        } else if (!strcmp(argv[i], "--automap-reveal")) {
            automap_on = 1;
            am_reveal_all(1);
        } else if (!strcmp(argv[i], "--automap-dir") && i + 1 < argc) {
            automap_on = 1;
            automap_dir = argv[++i];
        } else if (!strcmp(argv[i], "--automap-script") && i + 1 < argc) {
            automap_on = 1;
            automap_script = argv[++i];
            if (!automap_shot)
                atexit(automap_at_exit);
        } else if (!strcmp(argv[i], "--automap-shots") && i + 1 < argc)
            automap_shots = argv[++i];
        else if (!strcmp(argv[i], "--stub"))
            native_stub = 1;
        else {
            fprintf(stderr, "vmrun: unknown option %s\n", argv[i]);
            return 2;
        }
    }
    if (res_open(argv[1])) {
        fprintf(stderr, "vmrun: cannot read %s\n", argv[1]);
        return 1;
    }
    if (automap_on) {                   /* the game's directory: EYE.RES's (the starting objects in SAVEGAME\) */
        char dir[600];
        char *p;
        snprintf(dir, sizeof dir, "%s", argv[1]);
        p = strrchr(dir, '/');
        if (!p || (strrchr(dir, '\\') && strrchr(dir, '\\') > p))
            p = strrchr(dir, '\\');
        if (p)
            *p = 0;
        else
            snprintf(dir, sizeof dir, ".");
        am_init("eob3", dir, automap_dir);
        aesop_on_file = am_file_event;
    }
    if (tf) {
        trace_dispatch = t_dispatch;
        trace_native = t_native;
    }
    aesop_sync = sync;
    natives_generic_register();
    eob3_natives_register();
    aesop_exit_jmp = &jb;
    for (;;) {
        HRES roed;
        const char *def;
        int32_t code;
        aesop_reset();
        rt_init(16384);
        roed = res_handle(RES_ROED);
        def = roed ? dict_lookup(h_addr(roed), argv[2]) : NULL;
        code = ascnum(def);
        if (code == -1) {
            fprintf(stderr, "vmrun: program %s not found\n", argv[2]);
            return 1;
        }
        if (setjmp(jb)) {
            if (aesop_exit_code == 127) {
                fprintf(stderr, "vmrun: launch %d\n", ++launches);
                helper_files(launches);
                continue;
            }
            rtn = aesop_exit_code;
            break;
        }
        rtn = obj_create((uint32_t)code, BOOTSTRAP, 1);
        rtn = (int32_t)obj_destroy(rtn);
        break;
    }
    stop(rtn == 0 ? "exit 0" : "exit");
    return rtn & 0xFF;
}
