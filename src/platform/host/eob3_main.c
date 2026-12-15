/* SPDX-License-Identifier: GPL-3.0-or-later */
/* eob3_main.c: the AESOP host (docs/99-phase5.md WP12), `eob --play eob3` in the one executable (src/frontend/eob.c,
   docs/9b-phase7.md section 4.1; its entry is aesop_main): the AESOP VM (src/aesop/) with EOB3's natives
   (derived/port/eob3/natives/) in an SDL3 window. It runs the game's program `start` from EYE.RES as the original's
   AESOP.EXE runs `INTERP eye start`, and starts it again after a launch (exit code 127). Of the helpers the game
   launches, CHARGEN\CHGEN.EXE runs in this process and window (docs/99-phase5.md WP11): its native library
   (eob3_chgen.dll, tools/port/build.py) on the PC of src/platform/pc/ (main.c built with PC_EMBED), reading the
   game's CHARGEN\ and writing CREATE.SAV to the save directory's CHARGEN\, where the game reads it. CINE.EXE's
   cut-scenes play in the window too (WP10): the native player of derived/port/eob3/cine/ on the game's GFF file, paced
   by its song's triggers as the music is heard; a key or a click ends one where the original took a key (the
   intro). With --events they are skipped, as the scripted input's times leave them out.

   The original's interrupt-time input (INTRFACE's 60 Hz timer, the mouse, the keyboard) is delivered at the VM's
   sync points (before each native call and at the polls of busy-waiting natives), the timer by the wall clock.
   The screen (window 0, the pointer drawn in) is shown at each retrace wait and at least 60 times a second; when
   the program idles (runs of dispatch_event, polls) the host sleeps until the next timer tick.

   The game's files are read from its directory (EYE.RES); its saves (SAVEGAME\) live in save/eob3/ beside the
   executable (eob3.ini save=), seeded from the game's own SAVEGAME\ at the first start.

   The EOB2 import (CHARCOPY.EXE's job, docs/50-eob3.md): the game's "Summon the Heroes of Darkmoon" reads
   TRANSFER.SAV, which CHARCOPY made by copying an EOB2 save under that name. Here "Import EOB II Party..." (the
   window's system menu on Windows, Ctrl+I everywhere) asks for an EOB2 save (starting in eob2's save/eob2/ beside
   the executable) and --import-eob2 FILE takes one at the start; an EOB2 save (46,891 bytes; CHARCOPY refuses
   EOB1's) becomes the save directory's TRANSFER.SAV.

   The automap (src/automap/, docs/9a-phase6.md): Tab shows it full screen while the game waits; a window wider than
   the game's picture shows it live beside the game. What the party has seen is kept per save slot in
   <save>/automap/ (not with --events).

   Usage: eob3 [--game DIR] [--save DIR] [--scale N] [--program NAME] [--import-eob2 FILE]
               [--events FILE [--shots DIR]] [--automap-debug] [--quicksave TICK] [--midi FILE [--music mt32|gm]]
   --events: scripted input instead of the user's (tools/aesop/hostrun.py writes it from a replay): lines
   "T m X Y BUTTONS", "T k BIOSKEY" (hex), "T mark NAME" (the screen to DIR/NAME.ppm), "T end", T in 70 Hz ticks of
   the wall clock since the start. --quicksave: the quick-save at that tick (docs/9c-phase8.md E5). --midi: the
   music's MIDI messages, one a line in hex, to FILE instead of a device, as mt32 or gm would send them (E6). */
#include "../../aesop/aesop.h"
#include "../../aesop/graphics.h"
#include "../../aesop/sound.h"
#include "../../aesop/music.h"
#include "eob3.h"
#include "cine.h"
#include "../../automap/automap.h"
#include "../../automap/am_sdl.h"
#include "present.h"
#include "keymap.h"
#include "winstate.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <mmsystem.h>                   /* midiOut: MIDI music (docs/9c-phase8.md section 4.7) */
#else
#include <dirent.h>
#include <strings.h>
#include <sys/stat.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CoreMIDI/CoreMIDI.h>          /* MIDI music on macOS */
#elif defined HAVE_ALSA
#include <alsa/asoundlib.h>             /* MIDI music on Linux: ALSA's sequencer */
#endif
#endif
#include <SDL3/SDL.h>
#include "opl3.h"

#include "../../frontend/games.h"
#include "../../inspect/inspect.h"
#include "../../frontend/frontend.h"
#define GAME_ID "eob3"
#define GAME_CAPTION game_caption(GAME_ID)
#ifdef _WIN32
void chrome_preinit(void);              /* win_chrome.c: the OS theme and the About box */
void chrome_init(void *hwnd);
void chrome_set_game(const char *id);
#else
void chrome_set_game(const char *id);   /* sdl_chrome.c: the icon and the About box on macOS and Linux */
void chrome_window(SDL_Window *win);
#endif

static SDL_Window *win;
static SDL_Renderer *ren;
static SDL_Texture *tex;
static SDL_AudioStream *pcm, *fm;
static opl3_chip opl;
static uint8_t *gtl_data;
#define FM_RATE 44100
static int scale = 3;
static GameSettings gset;               /* eob.ini's [eob3] (src/frontend/settings.c) */
static uint64_t t0, last_present, last_pump;
static uint64_t ticks_done;
static int idle_native = -1;             /* dispatch_event's index */
static unsigned idle_run;

/* --events */
typedef struct { uint64_t t; char kind; int32_t a, b, c; char name[32]; } HostEvent;
static HostEvent *hev;
static int nhev, ihev;
static const char *shots_dir;

#define TICK_NS (1000000000ull / 60)
static uint64_t tick_ns = TICK_NS;      /* the timer's period at the game's speed (docs/9c-phase8.md E7) */
#define VBL_NS  (1000000000ull / 70)

/* ---- the screen ------------------------------------------------------------------------------------------ */
static void present_buf(const uint8_t *screen, const uint8_t *dac)
{
    void *pixels;
    int pitch, x, y;
    if (SDL_LockTexture(tex, NULL, &pixels, &pitch)) {
        uint32_t pal[256];
        int i;
        for (i = 0; i < 256; i++) {
            const uint8_t *c = dac + i * 3;
            pal[i] = 0xFF000000u | (uint32_t)(c[0] << 2 | c[0] >> 4) << 16 | (uint32_t)(c[1] << 2 | c[1] >> 4) << 8 |
                     (uint32_t)(c[2] << 2 | c[2] >> 4);
        }
        present_palette(pal);
        for (y = 0; y < GFX_H; y++) {
            uint32_t *row = (uint32_t *)((uint8_t *)pixels + y * pitch);
            for (x = 0; x < GFX_W; x++)
                row[x] = pal[screen[y * GFX_W + x]];
        }
        SDL_UnlockTexture(tex);
    }
    {
        int lw = gset.automap_panel ? am_sdl_panel_width(ren, GFX_W, present_height(GFX_H)) : 0;
        SDL_FRect dst;
        present_layout(ren, tex, GFX_W, GFX_H, lw, &dst);
        SDL_RenderClear(ren);
        present_picture(ren, tex, &dst, GFX_H);
        if (lw)
            am_sdl_draw_panel(ren, GFX_W, present_height(GFX_H), lw);
    }
    SDL_RenderPresent(ren);
    last_present = SDL_GetTicksNS();
}

static void present(void)
{
    static unsigned n;
    if (++n % 3 == 0)                   /* the automap follows the game 20 times a second */
        am_update();
    present_buf(gfx_screen, gfx_dac);
}

static void automap_quit(void)
{
    exit(0);
}

/* ---- input ----------------------------------------------------------------------------------------------- */
/* BIOS keyboard codes (INT 16h function 10h: scan code << 8 | character; E0 for the grey keys) */
static uint32_t bios_key(const SDL_KeyboardEvent *k)
{
    SDL_Keycode c;
    int sc;
    switch (k->scancode) {
    case SDL_SCANCODE_ESCAPE: return 0x011B;
    case SDL_SCANCODE_BACKSPACE: return 0x0E08;
    case SDL_SCANCODE_TAB: return (k->mod & SDL_KMOD_SHIFT) ? 0x0F00 : 0x0F09;
    case SDL_SCANCODE_RETURN: return 0x1C0D;
    case SDL_SCANCODE_KP_ENTER: return 0xE00D;
    case SDL_SCANCODE_SPACE: return 0x3920;
    case SDL_SCANCODE_UP: return 0x48E0;
    case SDL_SCANCODE_DOWN: return 0x50E0;
    case SDL_SCANCODE_LEFT: return 0x4BE0;
    case SDL_SCANCODE_RIGHT: return 0x4DE0;
    case SDL_SCANCODE_HOME: return 0x47E0;
    case SDL_SCANCODE_END: return 0x4FE0;
    case SDL_SCANCODE_PAGEUP: return 0x49E0;
    case SDL_SCANCODE_PAGEDOWN: return 0x51E0;
    case SDL_SCANCODE_INSERT: return 0x52E0;
    case SDL_SCANCODE_DELETE: return 0x53E0;
    case SDL_SCANCODE_KP_7: return 0x4700;
    case SDL_SCANCODE_KP_8: return 0x4800;
    case SDL_SCANCODE_KP_9: return 0x4900;
    case SDL_SCANCODE_KP_4: return 0x4B00;
    case SDL_SCANCODE_KP_5: return 0x4CF0;
    case SDL_SCANCODE_KP_6: return 0x4D00;
    case SDL_SCANCODE_KP_1: return 0x4F00;
    case SDL_SCANCODE_KP_2: return 0x5000;
    case SDL_SCANCODE_KP_3: return 0x5100;
    case SDL_SCANCODE_KP_0: return 0x5200;
    case SDL_SCANCODE_KP_PERIOD: return 0x5300;
    case SDL_SCANCODE_KP_MINUS: return 0x4A2D;
    case SDL_SCANCODE_KP_PLUS: return 0x4E2B;
    case SDL_SCANCODE_KP_MULTIPLY: return 0x372A;
    case SDL_SCANCODE_KP_DIVIDE: return 0xE02F;
    default: break;
    }
    if (k->scancode >= SDL_SCANCODE_F1 && k->scancode <= SDL_SCANCODE_F10)
        return (uint32_t)(0x3B + (k->scancode - SDL_SCANCODE_F1)) << 8;
    /* the character keys: the set-1 scan code of the US layout's position and the layout's character */
    {
        static const struct { SDL_Scancode s; uint8_t code; } pos[] = {
            {SDL_SCANCODE_1, 0x02}, {SDL_SCANCODE_2, 0x03}, {SDL_SCANCODE_3, 0x04}, {SDL_SCANCODE_4, 0x05},
            {SDL_SCANCODE_5, 0x06}, {SDL_SCANCODE_6, 0x07}, {SDL_SCANCODE_7, 0x08}, {SDL_SCANCODE_8, 0x09},
            {SDL_SCANCODE_9, 0x0A}, {SDL_SCANCODE_0, 0x0B}, {SDL_SCANCODE_MINUS, 0x0C}, {SDL_SCANCODE_EQUALS, 0x0D},
            {SDL_SCANCODE_Q, 0x10}, {SDL_SCANCODE_W, 0x11}, {SDL_SCANCODE_E, 0x12}, {SDL_SCANCODE_R, 0x13},
            {SDL_SCANCODE_T, 0x14}, {SDL_SCANCODE_Y, 0x15}, {SDL_SCANCODE_U, 0x16}, {SDL_SCANCODE_I, 0x17},
            {SDL_SCANCODE_O, 0x18}, {SDL_SCANCODE_P, 0x19}, {SDL_SCANCODE_LEFTBRACKET, 0x1A},
            {SDL_SCANCODE_RIGHTBRACKET, 0x1B}, {SDL_SCANCODE_A, 0x1E}, {SDL_SCANCODE_S, 0x1F},
            {SDL_SCANCODE_D, 0x20}, {SDL_SCANCODE_F, 0x21}, {SDL_SCANCODE_G, 0x22}, {SDL_SCANCODE_H, 0x23},
            {SDL_SCANCODE_J, 0x24}, {SDL_SCANCODE_K, 0x25}, {SDL_SCANCODE_L, 0x26},
            {SDL_SCANCODE_SEMICOLON, 0x27}, {SDL_SCANCODE_APOSTROPHE, 0x28}, {SDL_SCANCODE_GRAVE, 0x29},
            {SDL_SCANCODE_BACKSLASH, 0x2B}, {SDL_SCANCODE_Z, 0x2C}, {SDL_SCANCODE_X, 0x2D}, {SDL_SCANCODE_C, 0x2E},
            {SDL_SCANCODE_V, 0x2F}, {SDL_SCANCODE_B, 0x30}, {SDL_SCANCODE_N, 0x31}, {SDL_SCANCODE_M, 0x32},
            {SDL_SCANCODE_COMMA, 0x33}, {SDL_SCANCODE_PERIOD, 0x34}, {SDL_SCANCODE_SLASH, 0x35},
        };
        size_t i;
        sc = 0;
        for (i = 0; i < sizeof pos / sizeof pos[0]; i++)
            if (pos[i].s == k->scancode)
                sc = pos[i].code;
        if (!sc)
            return 0;
        c = SDL_GetKeyFromScancode(k->scancode, k->mod & (SDL_KMOD_SHIFT | SDL_KMOD_CAPS), false);
        if (c >= 0x80)
            c = 0;
        if (k->mod & SDL_KMOD_CTRL)
            c = (c >= 'a' && c <= 'z') ? c - 'a' + 1 : (c >= 'A' && c <= 'Z') ? c - 'A' + 1 : 0;
        if (k->mod & SDL_KMOD_ALT)
            c = 0;
        return (uint32_t)sc << 8 | (uint32_t)c;
    }
}

static void write_shot(const char *name)
{
    char path[1200];
    FILE *f;
    int i;
    snprintf(path, sizeof path, "%s/%s.ppm", shots_dir ? shots_dir : ".", name);
    if (!(f = fopen(path, "wb")))
        return;
    fprintf(f, "P6\n%d %d\n255\n", GFX_W, GFX_H);
    for (i = 0; i < GFX_W * GFX_H; i++) {
        const uint8_t *c = gfx_dac + gfx_screen[i] * 3;
        uint8_t rgb[3] = {(uint8_t)(c[0] << 2 | c[0] >> 4), (uint8_t)(c[1] << 2 | c[1] >> 4),
                          (uint8_t)(c[2] << 2 | c[2] >> 4)};
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
}

static void load_events(const char *path)
{
    FILE *f = fopen(path, "r");
    char line[256];
    int cap = 0;
    if (!f) {
        fprintf(stderr, "eob3: cannot read %s\n", path);
        exit(2);
    }
    while (fgets(line, sizeof line, f)) {
        HostEvent e;
        unsigned long long t;
        char kind[16];
        int n = 0;
        memset(&e, 0, sizeof e);
        if (sscanf(line, "%llu %15s %n", &t, kind, &n) < 2)
            continue;
        e.t = t;
        e.kind = kind[0] == 'm' && kind[1] == 'a' ? 'M' : kind[0];
        if (e.kind == 'm')
            sscanf(line + n, "%d %d %d", &e.a, &e.b, &e.c);
        else if (e.kind == 'k')
            sscanf(line + n, "%x", (unsigned *)&e.a);
        else if (e.kind == 'M')
            sscanf(line + n, "%31s", e.name);
        if (nhev == cap) {
            cap = cap ? cap * 2 : 256;
            hev = (HostEvent *)realloc(hev, (size_t)cap * sizeof *hev);
        }
        hev[nhev++] = e;
    }
    fclose(f);
}

static void scripted(uint64_t now)
{
    uint64_t t = (now - t0) * 70 / 1000000000ull;
    while (ihev < nhev && hev[ihev].t <= t) {
        HostEvent *e = &hev[ihev++];
        int32_t px, py;
        switch (e->kind) {
        case 'm':
            mouse_hw_position(&px, &py);
            if (px != e->a || py != e->b)
                mouse_hw_move(e->a, e->b);
            input_mouse_buttons(e->c & 1, !!(e->c & 2));
            break;
        case 'k': input_key((uint32_t)e->a); break;
        case 'M':
            write_shot(e->name);
            fprintf(stderr, "eob3: mark %s at %llu\n", e->name, (unsigned long long)t);
            break;
        case 'e':
            fprintf(stderr, "eob3: end at %llu\n", (unsigned long long)t);
            exit(0);
        }
    }
}

static void import_pending(void);
void chrome_import(void);

static int quicksave_wanted;            /* the quick-save key was pressed (docs/9c-phase8.md E5) */

/* the game is at its dungeon's input, where the key scheme's typing keys apply (keymap.c): the VM's programs wait
   for the keypad's 8 (a step forward) and for no key whatever. A text being typed (a save's title, the camp's
   menus, the main menu) waits for any key (measured on the eob3-camp replay, 2026-12-11). */
#define NR_KEYS 128
static int in_play(void)
{
    int32_t want[NR_KEYS];
    int n = ev_requests(SYS_KEYDOWN, want, NR_KEYS), i, step = 0;
    for (i = 0; i < n && i < NR_KEYS; i++) {
        if (want[i] == -1)
            return 0;
        if (want[i] == 0x4800)
            step = 1;
    }
    return step && n <= NR_KEYS;
}

static void pump(void)
{
    SDL_Event e;
    import_pending();
    while (SDL_PollEvent(&e)) {
        if (hev && e.type != SDL_EVENT_QUIT)
            continue;
        if (winstate_key(win, &e))      /* Alt+Enter: full screen and back; not the game's key */
            continue;
        if (e.type == SDL_EVENT_QUIT)
            exit(0);
        else if (e.type == SDL_EVENT_KEY_DOWN && e.key.scancode == SDL_SCANCODE_I && (e.key.mod & SDL_KMOD_CTRL) &&
                 !(e.key.mod & (SDL_KMOD_ALT | SDL_KMOD_SHIFT)))
            chrome_import();
        else if (e.type == SDL_EVENT_KEY_DOWN && e.key.scancode == SDL_SCANCODE_TAB && !e.key.repeat &&
                 am_key(AMK_TAB, 0)) {
            /* the automap, full screen: the game waits (its clock skips the time) */
            t0 += am_sdl_screen(ren, NULL, automap_quit, GFX_W, GFX_H);
            last_present = 0;
        } else if (e.type == SDL_EVENT_KEY_DOWN) {
            /* the player's keys first (keymap.c) */
            int to = keymap_event(e.key.scancode, 1, in_play());
            uint32_t k;
            if (to == KEYMAP_QUICKSAVE) {
                if (!e.key.repeat)
                    quicksave_wanted = 1;
                continue;
            }
            if (to != (int)e.key.scancode) {
                e.key.scancode = (SDL_Scancode)to;
                e.key.key = SDL_GetKeyFromScancode((SDL_Scancode)to, e.key.mod, false);
            }
            k = bios_key(&e.key);
            if (k)
                input_key(k);
        } else if (e.type == SDL_EVENT_KEY_UP)
            keymap_event(e.key.scancode, 0, 0);     /* the VM has no releases; the press's pairing ends */
        else if (e.type == SDL_EVENT_MOUSE_MOTION || e.type == SDL_EVENT_MOUSE_BUTTON_DOWN ||
                   e.type == SDL_EVENT_MOUSE_BUTTON_UP) {
            float fx, fy;
            SDL_MouseButtonFlags b = SDL_GetMouseState(&fx, &fy);
            int x, y, px, py;
            present_mouse(ren, fx, fy, GFX_W, GFX_H, &x, &y);
            mouse_hw_position(&px, &py);
            if (px != x || py != y)
                mouse_hw_move(x, y);
            if (e.type != SDL_EVENT_MOUSE_MOTION)
                input_mouse_buttons(!!(b & SDL_BUTTON_LMASK), !!(b & SDL_BUTTON_RMASK));
        }
    }
    last_pump = SDL_GetTicksNS();
}

/* ---- sound ------------------------------------------------------------------------------------------------ */
/* the effects' mix, kept about 60 ms ahead of the device */
static void feed_audio(void)
{
    uint8_t buf[256];
    if (!pcm)
        return;
    static FILE *dump;                   /* debugging: EOB3_PCM=FILE gets the mix (8000 Hz, unsigned 8-bit) */
    static int dump_checked;
    if (!dump_checked) {
        const char *d = getenv("EOB3_PCM");
        dump_checked = 1;
        dump = d ? fopen(d, "wb") : NULL;
    }
    while (SDL_GetAudioStreamQueued(pcm) < AESOP_PCM_RATE * 6 / 100) {
        aesop_sound_mix(buf, sizeof buf);
        SDL_PutAudioStreamData(pcm, buf, sizeof buf);
        if (dump)
            fwrite(buf, 1, sizeof buf, dump);
    }
}

/* the music: the OPL's output, the sequencer ticked every 1/120 s of it, kept about 60 ms ahead */
static uint64_t fm_frames;               /* the music's frames generated so far */

/* ---- MIDI music (docs/9c-phase8.md section 4.7): eob.ini music=mt32 or gm sends the game's MT-32 sequences to
   a MIDI device (midi_device: its name, else the first; Windows' midiOut, macOS' CoreMIDI, Linux' ALSA
   sequencer), at the music's own pace ---- */
#ifdef _WIN32
static HMIDIOUT midi_out;

static void midi_send(const uint8_t *m, int len)
{
    if (!midi_out)
        return;
    if (m[0] == 0xF0) {
        MIDIHDR h;
        memset(&h, 0, sizeof h);
        h.lpData = (LPSTR)m;
        h.dwBufferLength = h.dwBytesRecorded = (DWORD)len;
        if (midiOutPrepareHeader(midi_out, &h, sizeof h) == MMSYSERR_NOERROR) {
            midiOutLongMsg(midi_out, &h, sizeof h);
            while (midiOutUnprepareHeader(midi_out, &h, sizeof h) == MIDIERR_STILLPLAYING)
                SDL_Delay(1);
        }
    } else
        midiOutShortMsg(midi_out, (DWORD)m[0] | (DWORD)m[1] << 8 | (DWORD)(len > 2 ? m[2] : 0) << 16);
}

static int midi_open(const char *name)
{
    UINT i, n = midiOutGetNumDevs(), pick = MIDI_MAPPER;
    for (i = 0; i < n; i++) {
        MIDIOUTCAPSA caps;
        if (midiOutGetDevCapsA(i, &caps, sizeof caps) == MMSYSERR_NOERROR && name[0] && !_stricmp(caps.szPname, name))
            pick = i;
    }
    if (name[0] && pick == MIDI_MAPPER)
        fprintf(stderr, "eob3: no MIDI device %s, the default one plays\n", name);
    if (midiOutOpen(&midi_out, pick, 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR) {
        midi_out = NULL;
        return 0;
    }
    return 1;
}

static void midi_close(void)
{
    if (midi_out) {
        midiOutReset(midi_out);
        midiOutClose(midi_out);
        midi_out = NULL;
    }
}
#elif defined __APPLE__
/* macOS: CoreMIDI. The destination named by midi_device (its display name, any case), else the first one; macOS
   has no synthesiser of its own among them: an MT-32, Munt or a software synthesiser must be there. */
static MIDIClientRef midi_client;
static MIDIPortRef midi_port;
static MIDIEndpointRef midi_dest;

static void midi_send(const uint8_t *m, int len)
{
    static Byte buf[4096 + 64];
    MIDIPacketList *list = (MIDIPacketList *)buf;
    MIDIPacket *p;
    if (!midi_dest || len <= 0 || len > 4096)
        return;
    p = MIDIPacketListInit(list);
    p = MIDIPacketListAdd(list, sizeof buf, p, 0, (ByteCount)len, m);
    if (p)
        MIDISend(midi_port, midi_dest, list);
}

static int midi_open(const char *name)
{
    ItemCount i, n = MIDIGetNumberOfDestinations();
    int named = 0;
    if (!n)
        return 0;
    midi_dest = MIDIGetDestination(0);
    for (i = 0; i < n && name[0]; i++) {
        MIDIEndpointRef e = MIDIGetDestination(i);
        CFStringRef s = NULL;
        char text[128] = "";
        if (MIDIObjectGetStringProperty(e, kMIDIPropertyDisplayName, &s) == noErr && s) {
            CFStringGetCString(s, text, sizeof text, kCFStringEncodingUTF8);
            CFRelease(s);
        }
        if (!strcasecmp(text, name)) {
            midi_dest = e;
            named = 1;
        }
    }
    if (name[0] && !named)
        fprintf(stderr, "eob3: no MIDI device %s, the first one plays\n", name);
    if (MIDIClientCreate(CFSTR("Eye of the Beholder Trilogy 64bit"), NULL, NULL, &midi_client) != noErr ||
        MIDIOutputPortCreate(midi_client, CFSTR("MIDI out"), &midi_port) != noErr) {
        midi_dest = 0;
        return 0;
    }
    return 1;
}

static void midi_close(void)
{
    if (midi_dest) {
        int ch;
        for (ch = 0; ch < 16; ch++) {   /* all notes off, as midiOutReset does */
            uint8_t off[3] = {(uint8_t)(0xB0 | ch), 123, 0};
            midi_send(off, 3);
        }
        MIDIPortDispose(midi_port);
        MIDIClientDispose(midi_client);
        midi_dest = 0;
    }
}
#elif defined HAVE_ALSA
/* Linux: ALSA's sequencer (tools/port/build.py defines HAVE_ALSA when the system has its headers). Our output
   port is connected to the port named by midi_device ("client:port" numbers as `aconnect -o` lists them, or a
   part of the client's or the port's name, any case), else to the first port that takes MIDI and is not the
   system's own "Midi Through" (a synthesiser such as FluidSynth or Munt, or a hardware interface). */
static snd_seq_t *midi_seq;
static snd_midi_event_t *midi_coder;
static int midi_port = -1;

static void midi_send(const uint8_t *m, int len)
{
    snd_seq_event_t ev;
    if (!midi_seq || len <= 0)
        return;
    snd_seq_ev_clear(&ev);
    snd_midi_event_reset_encode(midi_coder);
    if (snd_midi_event_encode(midi_coder, m, len, &ev) <= 0 || ev.type == SND_SEQ_EVENT_NONE)
        return;
    snd_seq_ev_set_source(&ev, midi_port);
    snd_seq_ev_set_subs(&ev);
    snd_seq_ev_set_direct(&ev);
    snd_seq_event_output_direct(midi_seq, &ev);
}

static int midi_has(const char *text, const char *part)
{
    size_t n = strlen(part);
    for (; *text; text++)
        if (!strncasecmp(text, part, n))
            return 1;
    return 0;
}

static int midi_open(const char *name)
{
    snd_seq_client_info_t *ci;
    snd_seq_port_info_t *pi;
    snd_seq_addr_t to;
    int found = 0, first_client = -1, first_port = -1;
    if (snd_seq_open(&midi_seq, "default", SND_SEQ_OPEN_OUTPUT, 0) < 0) {
        midi_seq = NULL;
        return 0;
    }
    snd_seq_set_client_name(midi_seq, "Eye of the Beholder Trilogy 64bit");
    midi_port = snd_seq_create_simple_port(midi_seq, "MIDI out", SND_SEQ_PORT_CAP_READ | SND_SEQ_PORT_CAP_SUBS_READ,
                                           SND_SEQ_PORT_TYPE_MIDI_GENERIC | SND_SEQ_PORT_TYPE_APPLICATION);
    if (midi_port < 0 || snd_midi_event_new(4096, &midi_coder) < 0)
        goto fail;
    snd_midi_event_no_status(midi_coder, 1);    /* every message with its status byte */
    if (name[0] && strchr(name, ':') && snd_seq_parse_address(midi_seq, &to, name) == 0)
        found = 1;
    snd_seq_client_info_alloca(&ci);
    snd_seq_port_info_alloca(&pi);
    snd_seq_client_info_set_client(ci, -1);
    while (!found && snd_seq_query_next_client(midi_seq, ci) >= 0) {
        int client = snd_seq_client_info_get_client(ci);
        if (client == SND_SEQ_CLIENT_SYSTEM || client == snd_seq_client_id(midi_seq))
            continue;
        snd_seq_port_info_set_client(pi, client);
        snd_seq_port_info_set_port(pi, -1);
        while (!found && snd_seq_query_next_port(midi_seq, pi) >= 0) {
            unsigned cap = snd_seq_port_info_get_capability(pi);
            if ((cap & (SND_SEQ_PORT_CAP_WRITE | SND_SEQ_PORT_CAP_SUBS_WRITE)) !=
                (SND_SEQ_PORT_CAP_WRITE | SND_SEQ_PORT_CAP_SUBS_WRITE) ||
                !(snd_seq_port_info_get_type(pi) & SND_SEQ_PORT_TYPE_MIDI_GENERIC))
                continue;
            if (name[0] && (midi_has(snd_seq_client_info_get_name(ci), name) ||
                            midi_has(snd_seq_port_info_get_name(pi), name))) {
                to.client = (unsigned char)client;
                to.port = (unsigned char)snd_seq_port_info_get_port(pi);
                found = 1;
            } else if (first_client < 0 && !midi_has(snd_seq_client_info_get_name(ci), "Midi Through")) {
                first_client = client;
                first_port = snd_seq_port_info_get_port(pi);
            }
        }
    }
    if (!found && first_client >= 0) {
        if (name[0])
            fprintf(stderr, "eob3: no MIDI device %s, the first one plays\n", name);
        to.client = (unsigned char)first_client;
        to.port = (unsigned char)first_port;
        found = 1;
    }
    if (found && snd_seq_connect_to(midi_seq, midi_port, to.client, to.port) == 0)
        return 1;
fail:
    if (midi_coder)
        snd_midi_event_free(midi_coder);
    midi_coder = NULL;
    snd_seq_close(midi_seq);
    midi_seq = NULL;
    return 0;
}

static void midi_close(void)
{
    if (midi_seq) {
        int ch;
        for (ch = 0; ch < 16; ch++) {   /* all notes off, as midiOutReset does */
            uint8_t off[3] = {(uint8_t)(0xB0 | ch), 123, 0};
            midi_send(off, 3);
        }
        snd_seq_drain_output(midi_seq);
        snd_midi_event_free(midi_coder);
        snd_seq_close(midi_seq);
        midi_seq = NULL;
        midi_coder = NULL;
    }
}
#else
/* no MIDI interface built in (Linux without ALSA's headers): the AdLib music plays, with the message */
static int midi_open(const char *name) { (void)name; return 0; }
static void midi_send(const uint8_t *m, int len) { (void)m; (void)len; }
static void midi_close(void) {}
#endif
static int midi_on;                     /* the music goes to the MIDI device */
static uint64_t midi_ticks;
static FILE *midi_file;                 /* --midi FILE: the messages as hex lines instead of a device (E6's check) */

static void midi_log(const uint8_t *m, int len)
{
    int i;
    for (i = 0; i < len; i++)
        fprintf(midi_file, i ? " %02x" : "%02x", m[i]);
    fputc('\n', midi_file);
}

static void midi_log_close(void)
{
    if (midi_file)
        fclose(midi_file);
    midi_file = NULL;
}

static int music_kind_mt32(void) { return 0; }  /* the game's MT-32 sequences (play_sequence's first) */

static void feed_music(void)
{
    static int16_t buf[2 * (FM_RATE / MUSIC_TICK_HZ + 1)];
    static uint32_t frac;
    if (midi_on) {                      /* the music's ticks by the clock, as fast as the game's speed */
        uint64_t due = (SDL_GetTicksNS() - t0) / (tick_ns * 70 / MUSIC_TICK_HZ);
        if (due > midi_ticks + MUSIC_TICK_HZ)
            midi_ticks = due - 1;
        while (midi_ticks < due) {
            music_tick();
            midi_ticks++;
        }
        return;
    }
    if (!fm)
        return;
    while (SDL_GetAudioStreamQueued(fm) < FM_RATE * 4 * 6 / 100) {
        uint32_t n = (FM_RATE + frac) / MUSIC_TICK_HZ;
        frac = (FM_RATE + frac) % MUSIC_TICK_HZ;
        music_tick();
        OPL3_GenerateStream(&opl, buf, n);
        SDL_PutAudioStreamData(fm, buf, (int)(n * 4));
        fm_frames += n;
    }
}

static void opl_write(uint8_t reg, uint8_t val)
{
    OPL3_WriteRegBuffered(&opl, reg, val);
}

static void audio_init(const char *game)
{
    SDL_AudioSpec spec;
    char path[1200];
    FILE *f;
    spec.format = SDL_AUDIO_U8;
    spec.channels = 1;
    spec.freq = AESOP_PCM_RATE;
    pcm = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
    if (pcm)
        SDL_ResumeAudioStreamDevice(pcm);
    /* the music's timbres: the game's Global Timbre Library */
    snprintf(path, sizeof path, "%s/STDPATCH.AD", game);
    if (!(f = fopen(path, "rb"))) {
        snprintf(path, sizeof path, "%s/stdpatch.ad", game);
        f = fopen(path, "rb");
    }
    if (f) {
        long n;
        fseek(f, 0, SEEK_END);
        n = ftell(f);
        fseek(f, 0, SEEK_SET);
        gtl_data = (uint8_t *)malloc(n > 0 ? (size_t)n : 1);
        if (gtl_data && n > 0 && fread(gtl_data, 1, (size_t)n, f) == (size_t)n)
            music_timbres(gtl_data, (uint32_t)n);
        fclose(f);
    }
    OPL3_Reset(&opl, FM_RATE);
    music_opl = opl_write;
    spec.format = SDL_AUDIO_S16;
    spec.channels = 2;
    spec.freq = FM_RATE;
    fm = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
    if (fm)
        SDL_ResumeAudioStreamDevice(fm);
}

/* ---- time ------------------------------------------------------------------------------------------------- */
static void timer(uint64_t now)
{
    uint64_t due = (now - t0) / tick_ns;
    if (due > ticks_done + 6)                /* a stall (the About box, a slow frame): no burst of ticks */
        ticks_done = due - 1;
    while (ticks_done < due) {
        input_timer();
        ticks_done++;
    }
}

/* sleep until the next timer tick (the program has nothing to do before it) */
static void idle(void)
{
    uint64_t now = SDL_GetTicksNS(), next = t0 + (ticks_done + 1) * tick_ns;
    if (next > now)
        SDL_DelayNS(next - now > 2000000 ? 2000000 : next - now);
}

/* the quick-save (docs/9c-phase8.md section 4.6): the game's own save (its save_game native) into the last slot,
   titled QUICK SAVE, while the party is in the dungeon; the window's title says it for a while */
static uint64_t quicksave_tick;         /* --quicksave T: at the timer's tick T (70 Hz, the checks) */
static uint64_t title_until;

static void quicksave(uint64_t now)
{
    const InspPos *p = insp_pos();
    char title[160];
    int ok = p && p->valid && eob3_quicksave(11, (uint32_t)p->level, "QUICK SAVE");
    fprintf(stderr, "eob3: quick-save %s\n", ok ? "into slot 11" : "not possible here");
    if (win) {
        snprintf(title, sizeof title, "%s - %s", GAME_CAPTION, ok ? "game saved (quick-save)" :
                 "the game cannot be saved here");
        SDL_SetWindowTitle(win, title);
        title_until = now + 3000000000ull;
    }
}

static void host_sync(void)     /* not sync: unistd.h has one */
{
    uint64_t now = SDL_GetTicksNS();
    if (now - last_pump > 4000000)
        pump();
    if (hev)
        scripted(now);
    if (quicksave_tick && (now - t0) * 70 / 1000000000ull >= quicksave_tick) {
        quicksave_tick = 0;
        quicksave_wanted = 1;
    }
    if (quicksave_wanted) {
        quicksave_wanted = 0;
        quicksave(now);
    }
    if (title_until && now > title_until) {
        title_until = 0;
        SDL_SetWindowTitle(win, GAME_CAPTION);
    }
    timer(now);
    feed_audio();
    feed_music();
    if (now - last_present > 1000000000ull / 60)
        present();
    if (aesop_poll > 2)
        idle();
}

static void vblank(void)
{
    uint64_t now = SDL_GetTicksNS(), next = (now / VBL_NS + 1) * VBL_NS;
    SDL_DelayNS(next - now);
    present();
    pump();
    if (hev)
        scripted(SDL_GetTicksNS());
    timer(SDL_GetTicksNS());
    feed_audio();
    feed_music();
}

static void on_native(int idx, int32_t argc, const uint32_t *args, uint32_t result)
{
    (void)argc; (void)args; (void)result;
    if (idx != idle_native) {
        idle_run = 0;
        return;
    }
    if (++idle_run > 8)
        idle();
}

/* ---- files ------------------------------------------------------------------------------------------------ */
static char exe_dir[1024];              /* where eob.ini and the saves are (data_directory) */

static int file_exists(const char *path)
{
    FILE *f = fopen(path, "rb");
    if (f)
        fclose(f);
    return f != NULL;
}

static int has_game(const char *dir)
{
    char p[1200];
    snprintf(p, sizeof p, "%s/EYE.RES", dir);
    if (file_exists(p))
        return 1;
    snprintf(p, sizeof p, "%s/eye.res", dir);
    return file_exists(p);
}

static void make_dir(const char *p)
{
#ifdef _WIN32
    CreateDirectoryA(p, NULL);
#else
    mkdir(p, 0777);
#endif
}

static void make_dirs(const char *dir)
{
    char p[1200];
    size_t i;
    snprintf(p, sizeof p, "%s", dir);
    for (i = 1; p[i]; i++)
        if ((p[i] == '/' || p[i] == '\\') && p[i - 1] != ':') {
            char c = p[i];
            p[i] = 0;
            make_dir(p);
            p[i] = c;
        }
    make_dir(p);
}

static void copy_file(const char *src, const char *dst)
{
    FILE *a = fopen(src, "rb"), *b;
    char buf[8192];
    size_t n;
    if (!a)
        return;
    b = fopen(dst, "wb");
    if (b) {
        while ((n = fread(buf, 1, sizeof buf, a)) > 0)
            fwrite(buf, 1, n, b);
        fclose(b);
    }
    fclose(a);
}

/* the save directory's SAVEGAME\ at the first start: the game's own (the initial levels, GOG's Quick Start Party) */
static void seed_saves(const char *game, const char *save)
{
    char from[1200], to[1200], marker[1200];
    snprintf(to, sizeof to, "%s/SAVEGAME", save);
    snprintf(marker, sizeof marker, "%s/SAVEGAME.DIR", to);
    if (file_exists(marker))
        return;
    make_dirs(to);
    snprintf(from, sizeof from, "%s/SAVEGAME", game);
#ifdef _WIN32
    {
        WIN32_FIND_DATAA fd;
        char pat[1300];
        HANDLE h;
        snprintf(pat, sizeof pat, "%s/*", from);
        h = FindFirstFileA(pat, &fd);
        if (h == INVALID_HANDLE_VALUE)
            return;
        do
            if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)) {
                char a[1300], b[1300];
                snprintf(a, sizeof a, "%s/%s", from, fd.cFileName);
                snprintf(b, sizeof b, "%s/%s", to, fd.cFileName);
                copy_file(a, b);
            }
        while (FindNextFileA(h, &fd));
        FindClose(h);
    }
#else
    {
        DIR *d = opendir(from);
        struct dirent *e;
        if (!d)
            return;
        while ((e = readdir(d)) != NULL)
            if (e->d_name[0] != '.') {
                char a[1300], b[1300];
                snprintf(a, sizeof a, "%s/%s", from, e->d_name);
                snprintf(b, sizeof b, "%s/%s", to, e->d_name);
                copy_file(a, b);
            }
        closedir(d);
    }
#endif
}

static void beside_exe(char *out, size_t cap, const char *dir)
{
    int absolute = dir[0] == '/' || dir[0] == '\\' || (dir[0] && dir[1] == ':');
    if (absolute)
        snprintf(out, cap, "%s", dir);
    else
        snprintf(out, cap, "%s/%s", exe_dir, dir);
}

static void fail(const char *msg)
{
    fprintf(stderr, "eob3: %s\n", msg);
    SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, GAME_CAPTION, msg, win);
    exit(2);
}

/* ---- the EOB2 import (CHARCOPY) --------------------------------------------------------------------------- */
#define EOB2_SAVE_SIZE 46891                   /* EOBDATAn.SAV, FINAL.SAV (EOB1's saves are smaller) */
static char save_dir[1200];
static char import_path[1200];
static SDL_AtomicInt import_ready;             /* 1: import_path was chosen in the dialog (its thread) */
static SDL_AtomicInt import_open;              /* 1: the dialog is showing */

/* an EOB2 save as the save directory's TRANSFER.SAV; 0 and a message otherwise */
static int import_eob2(const char *src, char *msg, size_t cap)
{
    static uint8_t buf[EOB2_SAVE_SIZE + 1];
    char dst[1300];
    size_t n;
    FILE *f = fopen(src, "rb");
    if (!f) {
        snprintf(msg, cap, "%s could not be read.", src);
        return 0;
    }
    n = fread(buf, 1, sizeof buf, f);
    fclose(f);
    if (n != EOB2_SAVE_SIZE) {
        snprintf(msg, cap, "%s is not an Eye of the Beholder II saved game (those have %d bytes). Eye of the "
                 "Beholder III won't work with Eye I saved games.", src, EOB2_SAVE_SIZE);
        return 0;
    }
    snprintf(dst, sizeof dst, "%s/TRANSFER.SAV", save_dir);
    f = fopen(dst, "wb");
    if (!f || fwrite(buf, 1, n, f) != n) {
        if (f)
            fclose(f);
        snprintf(msg, cap, "%s could not be written.", dst);
        return 0;
    }
    fclose(f);
    snprintf(msg, cap, "The party of %s is ready. Choose \"Summon the Heroes of Darkmoon\" in the main menu "
             "to bring it into Eye of the Beholder III.", src);
    return 1;
}

static void SDLCALL import_chosen(void *ud, const char *const *files, int filter)
{
    (void)ud; (void)filter;
    if (files && files[0]) {
        snprintf(import_path, sizeof import_path, "%s", files[0]);
        SDL_SetAtomicInt(&import_ready, 1);
    }
    SDL_SetAtomicInt(&import_open, 0);
}

/* "Import EOB II Party...": the file dialog, in eob2's save directory when there is one */
void chrome_import(void)
{
    static const SDL_DialogFileFilter filters[] = { { "Eye of the Beholder II saved games", "sav;SAV" },
                                                    { "All files", "*" } };
    static char start[1300];
    if (!win || SDL_GetAtomicInt(&import_open))
        return;
    beside_exe(start, sizeof start, "save/eob2");
    if (!file_exists(start))
        start[0] = 0;
    SDL_SetAtomicInt(&import_open, 1);
    SDL_ShowOpenFileDialog(import_chosen, NULL, win, filters, 2, start[0] ? start : NULL, false);
}

static void import_pending(void)
{
    char msg[1600];
    int ok;
    if (!SDL_GetAtomicInt(&import_ready))
        return;
    SDL_SetAtomicInt(&import_ready, 0);
    ok = import_eob2(import_path, msg, sizeof msg);
    fprintf(stderr, "eob3: %s\n", msg);
    SDL_ShowSimpleMessageBox(ok ? SDL_MESSAGEBOX_INFORMATION : SDL_MESSAGEBOX_ERROR, GAME_CAPTION, msg, win);
}

/* ---- the program ------------------------------------------------------------------------------------------ */
int pc_embed_run(SDL_Window *w, SDL_Renderer *r, const char *gamedir, const char *savedir, const char *program);
static void run_cine(const char *game, int scene);
extern int pc_embed_quit;

/* the helper the game launched: CHGEN in the window (its directory under the game's and the save directory's), a
   cut-scene; others skipped. 1 when the window was closed meanwhile. */
static int run_helper(const char *game, const char *save)
{
    char sub[260], gdir[1300], sdir[1300], *q;
    const char *p = eob3_launch.prg, *b = p;
    size_t n;
    for (; *p; p++)
        if (*p == '\\' || *p == '/' || *p == ':')
            b = p + 1;
    if (!SDL_strcasecmp(b, "CINE.EXE")) {
        if (hev)
            fprintf(stderr, "eob3: launch CINE.EXE %s: skipped with --events\n", eob3_launch.arg1);
        else
            run_cine(game, atoi(eob3_launch.arg1));
        return 0;
    }
    if (SDL_strcasecmp(b, "CHGEN.EXE")) {
        fprintf(stderr, "eob3: launch %s %s %s: not part of this build, skipped\n", eob3_launch.prg,
                eob3_launch.arg1, eob3_launch.arg2);
        return 0;
    }
    /* the directory: the program's own path (CHARGEN\CHGEN.EXE), else launch's dir */
    n = (size_t)(b - eob3_launch.prg);
    if (n)
        snprintf(sub, sizeof sub, "%.*s", (int)(n - 1), eob3_launch.prg);
    else
        snprintf(sub, sizeof sub, "%s", eob3_launch.dir[0] ? eob3_launch.dir : "CHARGEN");
    for (q = sub; *q; q++)
        if (*q == '\\')
            *q = '/';
    snprintf(gdir, sizeof gdir, "%s/%s", game, sub);
    snprintf(sdir, sizeof sdir, "%s/%s", save, sub);
    make_dirs(sdir);
    fprintf(stderr, "eob3: launch %s in %s (saves %s)\n", b, gdir, sdir);
    pc_embed_run(win, ren, gdir, sdir, b);
    SDL_SetRenderLogicalPresentation(ren, GFX_W, GFX_H, SDL_LOGICAL_PRESENTATION_LETTERBOX);
    SDL_HideCursor();
    return pc_embed_quit;
}

/* ---- the cut-scenes (CINE.EXE) ---------------------------------------------------------------------------- */
/* The player waits for its song's callback triggers. The music is generated ahead of the device, so a trigger is
   kept with the position of its tick in the music's frames and given to the player when the device has played that
   far; without a device the music runs by the wall clock, and so it does with EOB3_CINE_CLOCK=wall (headless runs:
   SDL's dummy audio driver plays slower than real time). */
static uint64_t cine_trig[256];
static unsigned cine_tw, cine_tr;
static uint64_t cine_t0, cine_ticks;
static int cine_skip;
static int cine_wall;                    /* the music by the wall clock */

static void cine_music_trigger(int channel, int value)
{
    (void)channel;
    if (value != 0x7F)
        return;
    if (cine_wall)
        cine_trigger(value);
    else if (cine_tw - cine_tr < 256)
        cine_trig[cine_tw++ & 255] = fm_frames;
}

static void cine_present(void)
{
    static uint8_t scr[GFX_W * GFX_H];
    cine_screen(scr);
    present_buf(scr, cine_dac());
}

/* input, the sound and the music's triggers up to now */
static void cine_pace(void)
{
    SDL_Event e;
    while (SDL_PollEvent(&e)) {
        if (e.type == SDL_EVENT_QUIT)
            exit(0);
        if (winstate_key(win, &e))      /* Alt+Enter does not end the scene */
            continue;
        if (e.type == SDL_EVENT_KEY_DOWN && e.key.scancode == SDL_SCANCODE_I && (e.key.mod & SDL_KMOD_CTRL))
            chrome_import();
        else if ((e.type == SDL_EVENT_KEY_DOWN && !e.key.repeat) || e.type == SDL_EVENT_MOUSE_BUTTON_DOWN)
            cine_skip = 1;
    }
    import_pending();
    feed_audio();
    if (!cine_wall) {
        uint64_t played;
        feed_music();
        played = fm_frames - (uint64_t)SDL_GetAudioStreamQueued(fm) / 4;
        while (cine_tr != cine_tw && cine_trig[cine_tr & 255] <= played) {
            cine_tr++;
            cine_trigger(0x7F);
        }
    } else {
        uint64_t due = (SDL_GetTicksNS() - cine_t0) * MUSIC_TICK_HZ / 1000000000ull;
        while (cine_ticks < due && music_playing()) {
            music_tick();
            cine_ticks++;
        }
    }
}

static void cine_sleep(uint64_t ns)
{
    uint64_t end = SDL_GetTicksNS() + ns;
    for (;;) {
        uint64_t now = SDL_GetTicksNS();
        cine_pace();
        if (now >= end)
            break;
        if (now - last_present > 1000000000ull / 60)
            cine_present();
        SDL_DelayNS(end - now > 1000000 ? 1000000 : end - now);
    }
}

static int cine_wait(void *ud)
{
    uint16_t c = cine_counter();
    (void)ud;
    for (;;) {
        cine_pace();
        if (cine_skip && cine_skippable())
            return 0;
        if (cine_counter() != c)
            return 1;
        if (!music_playing() && cine_tr == cine_tw)
            return 0;                       /* the song is over: nothing can move the counter any more */
        if (SDL_GetTicksNS() - last_present > 1000000000ull / 60)
            cine_present();
        SDL_DelayNS(1000000);
    }
}

static void cine_flip(void *ud)
{
    uint64_t now = SDL_GetTicksNS();
    (void)ud;
    cine_present();
    cine_sleep((now / VBL_NS + 1) * VBL_NS - now);
}

static void cine_busy(void *ud, unsigned us)
{
    (void)ud;
    cine_present();
    cine_sleep((uint64_t)us * 1000);
}

static void cine_song(void *ud, const uint8_t *xmi, uint32_t size)
{
    (void)ud;
    music_play(xmi, size);
    cine_t0 = SDL_GetTicksNS();
    cine_ticks = 0;
}

/* CINE.EXE SCENE ...: the scene of its GFF file in the game's directory */
static void run_cine(const char *game, int scene)
{
    static const char *const files[5] = {NULL, "INTRO.GFF", "LICH.GFF", "DARK.GFF", "FINALE.GFF"};
    static const uint8_t dac0[768];         /* the BIOS's mode 13h DAC is set before anything is drawn: black will do */
    char path[1300], name[16];
    uint8_t *gff = NULL;
    long n = 0;
    FILE *f = NULL;
    int rc, i;
    uint64_t t;
    char *q;
    cine_host h = {0};
    if (scene < 1 || scene > 4) {
        fprintf(stderr, "eob3: launch CINE.EXE %d: no such scene\n", scene);
        return;
    }
    for (i = 0; i < 2 && !f; i++) {
        snprintf(name, sizeof name, "%s", files[scene]);
        if (i)
            for (q = name; *q; q++)
                *q = (char)SDL_tolower(*q);
        snprintf(path, sizeof path, "%s/%s", game, name);
        f = fopen(path, "rb");
    }
    if (f) {
        fseek(f, 0, SEEK_END);
        n = ftell(f);
        fseek(f, 0, SEEK_SET);
        gff = n > 0 ? (uint8_t *)malloc((size_t)n) : NULL;
        if (gff && fread(gff, 1, (size_t)n, f) != (size_t)n) {
            free(gff);
            gff = NULL;
        }
        fclose(f);
    }
    if (!gff) {
        fprintf(stderr, "eob3: %s could not be read; the cut-scene is skipped\n", files[scene]);
        return;
    }
    fprintf(stderr, "eob3: cut-scene %d (%s)\n", scene, files[scene]);
    h.wait = cine_wait;
    h.busy = cine_busy;
    h.song = cine_song;
    h.flip = cine_flip;
    cine_tw = cine_tr = 0;
    cine_skip = 0;
    cine_wall = !fm || (getenv("EOB3_CINE_CLOCK") && !strcmp(getenv("EOB3_CINE_CLOCK"), "wall"));
    music_stop();
    music_trigger = cine_music_trigger;
    t = SDL_GetTicksNS();
    rc = cine_play(gff, (uint32_t)n, scene, dac0, &h);
    if (rc < 0)
        fprintf(stderr, "eob3: cut-scene %d: %s\n", scene, cine_error());
    else
        fprintf(stderr, "eob3: cut-scene %d %s after %.1f s\n", scene, rc ? "ended" : "stopped",
                (double)(SDL_GetTicksNS() - t) / 1e9);
    music_trigger = NULL;
    music_stop();
    free(gff);
}

static void fatal_box(const char *msg)
{
    char text[700];
    snprintf(text, sizeof text, "The game stopped: %s", msg);
    SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, GAME_CAPTION, text, win);
}

int aesop_main(int argc, char **argv)
{
    static char game[1024], save[1200], ini_game[1024], ini_save[1024], res[1200];
    const char *program = "start", *game_arg = NULL, *save_arg = NULL, *import_arg = NULL, *midi_arg = NULL;
    const char *music_arg = NULL;
    jmp_buf jb;
    int i, automap_debug = 0, scale_given = 0;
    for (i = 1; i < argc; i++) {
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(argv[i], "--game") && v) { game_arg = v; i++; }
        else if (!strcmp(argv[i], "--save") && v) { save_arg = v; i++; }
        else if (!strcmp(argv[i], "--scale") && v) { scale = atoi(v); scale_given = 1; i++; }
        else if (!strcmp(argv[i], "--program") && v) { program = v; i++; }
        else if (!strcmp(argv[i], "--events") && v) { load_events(v); i++; }
        else if (!strcmp(argv[i], "--shots") && v) { shots_dir = v; i++; }
        else if (!strcmp(argv[i], "--import-eob2") && v) { import_arg = v; i++; }
        else if (!strcmp(argv[i], "--automap-debug")) automap_debug = 1;
        else if (!strcmp(argv[i], "--quicksave") && v) { quicksave_tick = strtoull(v, NULL, 10); i++; }
        else if (!strcmp(argv[i], "--midi") && v) { midi_arg = v; i++; }
        else if (!strcmp(argv[i], "--music") && v) { music_arg = v; i++; }
        else {
            fprintf(stderr, "usage: %s [--game DIR] [--save DIR] [--scale N] [--program NAME] [--import-eob2 FILE] "
                            "[--events FILE [--shots DIR]] [--automap-debug] [--quicksave TICK] "
                            "[--midi FILE [--music mt32|gm]]\n", argv[0]);
            return 2;
        }
    }
    /* eob.ini and the saves: beside the executable, or in the user's folder (src/frontend/settings.c) */
    snprintf(exe_dir, sizeof exe_dir, "%s", data_directory());
    {                                   /* eob.ini's [eob3] (docs/9b-phase7.md section 4.3) */
        Settings set;
        settings_load(&set, exe_dir);
        gset = *settings_game(&set, GAME_ID);
        snprintf(ini_game, sizeof ini_game, "%s", gset.game);
        snprintf(ini_save, sizeof ini_save, "%s", gset.save);
        if (gset.automap_debug)         /* the automap's debug tools (A7) */
            automap_debug = 1;
        if (!scale_given)
            scale = gset.scale;
    }

    if (!SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_EVENTS)) {
        fprintf(stderr, "eob3: SDL_Init: %s\n", SDL_GetError());
        return 2;
    }
    if (game_arg)
        snprintf(game, sizeof game, "%s", game_arg);
    else if (has_game("."))
        snprintf(game, sizeof game, ".");
    else if (ini_game[0])
        beside_exe(game, sizeof game, ini_game);    /* relative: beside the executable, as the launcher reads it */
    if (!game[0] || !has_game(game))
        fail("The game's files (EYE.RES) were not found. Choose the game's folder in the launcher (eob), give "
             "eob --play eob3 --game DIR, or name the folder in eob.ini ([eob3] game=DIR).");
    if (save_arg)
        snprintf(save, sizeof save, "%s", save_arg);
    else
        beside_exe(save, sizeof save, ini_save[0] ? ini_save : "save/" GAME_ID);
    make_dirs(save);
    seed_saves(game, save);
    snprintf(aesop_file_root, sizeof aesop_file_root, "%s", save);
    snprintf(save_dir, sizeof save_dir, "%s", save);
    insp_init(GAME_ID);                 /* the VM's inspector (src/inspect/dispatch.c) */
    am_init(GAME_ID, game, hev ? NULL : save);     /* scripted runs keep no sidecars */
    am_set_debug(automap_debug);
    am_set_contrast(!hev && gset.high_contrast);
    aesop_on_file = am_file_event;
    if (import_arg) {
        char msg[1600];
        if (!import_eob2(import_arg, msg, sizeof msg))
            fail(msg);
        fprintf(stderr, "eob3: %s\n", msg);
    }
    snprintf(res, sizeof res, "%s/EYE.RES", game);
    if (res_open(res)) {
        snprintf(res, sizeof res, "%s/eye.res", game);
        if (res_open(res))
            fail("EYE.RES could not be read.");
    }
    if (!hev && gset.no_copy_protection && !res_no_copy_protection())
        fprintf(stderr, "eob3: the copy protection could not be left out (another EYE.RES)\n");

#ifdef _WIN32
    chrome_set_game(GAME_ID);
    chrome_preinit();
#endif
    if (!SDL_CreateWindowAndRenderer(GAME_CAPTION, 320 * scale, 240 * scale,
                                     SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIDDEN, &win, &ren))
        fail(SDL_GetError());
#ifdef _WIN32
    chrome_init(SDL_GetPointerProperty(SDL_GetWindowProperties(win), SDL_PROP_WINDOW_WIN32_HWND_POINTER, NULL));
#else
    chrome_set_game(GAME_ID);           /* sdl_chrome.c: the window's icon; Ctrl+F1 is the About box */
    chrome_window(win);
#endif
    /* played by hand: the window where it was left (eob.ini window=, winstate.c), kept again at the end */
    winstate_restore(win, hev ? NULL : gset.window);
    if (!hev)
        winstate_track(win, exe_dir, GAME_ID);
    SDL_SetRenderLogicalPresentation(ren, GFX_W, GFX_H, SDL_LOGICAL_PRESENTATION_LETTERBOX);
    tex = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, GFX_W, GFX_H);
    SDL_SetTextureScaleMode(tex, SDL_SCALEMODE_NEAREST);
    present_set(gset.scale_mode, gset.filter);
    present_set_flash(gset.no_flash);
    keymap_init(&gset);
    if (gset.fullscreen && !hev)
        SDL_SetWindowFullscreen(win, true);
    SDL_HideCursor();
    audio_init(game);
    if (midi_arg) {                     /* --midi: the MIDI messages to a file, in any run (--music: mt32 or gm) */
        midi_file = fopen(midi_arg, "w");
        if (!midi_file)
            fail("the MIDI file could not be written.");
        midi_on = 1;
        music_midi = midi_log;
        music_gm = music_arg && !strcmp(music_arg, "gm");
        aesop_sound_host.music_kind = music_kind_mt32;
        atexit(midi_log_close);
    } else if (!hev && (!strcmp(gset.music, "mt32") || !strcmp(gset.music, "gm")) && strcmp(gset.sound, "off")) {
        if (midi_open(gset.midi_device)) {
            midi_on = 1;
            music_midi = midi_send;
            music_gm = !strcmp(gset.music, "gm");
            aesop_sound_host.music_kind = music_kind_mt32;
            atexit(midi_close);
        } else
            fprintf(stderr, "eob3: no MIDI device; the music plays on the OPL\n");
    }
    if (!strcmp(gset.sound, "off")) {   /* the settings' sound=off: the mix runs on, unheard (the same pacing) */
        if (pcm)
            SDL_SetAudioStreamGain(pcm, 0.0f);
        if (fm)
            SDL_SetAudioStreamGain(fm, 0.0f);
    }

    for (i = 0; i < NUM_NATIVES; i++)
        if (!strcmp(native_names[i], "dispatch_event"))
            idle_native = i;
    natives_generic_register();
    eob3_natives_register();
    aesop_sync = host_sync;
    aesop_fatal_hook = fatal_box;
    trace_native = on_native;
    gfx_vblank = vblank;
    if (!hev && gset.speed != 100) {    /* the game's speed: its timer, and the sound played as much faster */
        tick_ns = TICK_NS * 100 / (uint64_t)gset.speed;
        if (pcm)
            SDL_SetAudioStreamFrequencyRatio(pcm, gset.speed / 100.0f);
        if (fm)
            SDL_SetAudioStreamFrequencyRatio(fm, gset.speed / 100.0f);
    }
    t0 = last_present = last_pump = SDL_GetTicksNS();
    aesop_exit_jmp = &jb;
    for (;;) {
        HRES roed;
        const char *def;
        int32_t code;
        aesop_reset();
        rt_init(16384);
        roed = res_handle(RES_ROED);
        def = roed ? dict_lookup(h_addr(roed), program) : NULL;
        code = ascnum(def);
        if (code == -1)
            fail("The program was not found in EYE.RES.");
        if (setjmp(jb)) {
            if (aesop_exit_code == 127) {
                /* 127 was the launch, not the game's result: a game that then ends by returning (its Quit) or a
                   window closed in the helper is a clean end, not this code left over */
                aesop_exit_code = 0;
                if (run_helper(game, save))
                    break;
                program = "start";
                continue;
            }
            break;
        }
        code = obj_create((uint32_t)code, BOOTSTRAP, 1);
        obj_destroy(code);
        break;
    }
    winstate_save();
    SDL_Quit();
    return aesop_exit_code & 0xFF;
}
