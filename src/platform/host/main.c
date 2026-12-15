/* SPDX-License-Identifier: GPL-3.0-or-later */
/* main.c: the host executables eob1 and eob2 (docs/98-phase4.md sections 4.3 and 4.5). The host holds the PC
   (src/platform/pc/) and runs the game's DOS programs, each a shared library built by tools/port/build.py
   (<game>_<program>.dll or .so next to the executable): it loads the first (START.EXE), calls its entry with the
   PcApi, and when the program has EXECed another, unloads it and loads that one, the PC living on.

   Front ends: SDL3 (a window with the mode-13h screen scaled, the keyboard as set-1 scan codes, the mouse, the OPL2
   through Nuked-OPL3), the wall clock driving virtual time; or headless (no window, virtual time per sync event,
   a run limit in ticks, the last screen written as a PPM file).

   Usage: eob1 [--game DIR] [--save DIR] [--headless] [--ticks N] [--shot FILE] [--log] [--scale N]
               [--program NAME.EXE] [--args TAIL] [--clock YYYY-MM-DDTHH:MM:SS] [--nomouse]
               [--setup]
               [--events FILE --hashes FILE] [--frames DIR]
               [--schedule FILE.sched --digests FILE [--stride N]] [--inspect-out FILE]
               [--automap-test N] [--automap-shot FILE.png] [--automap-reveal] [--automap-dir DIR]
               [--automap-script FILE --automap-shots DIR]
               [--rules LIST --patch DIR] [--quicksave N] [--ega-planes]
   --events/--hashes: a replay's input at its ticks (free mode), the frames and OPL as the oracle's .hashes;
   --rules/--patch: EOB1's game rules from the Unofficial Patch 1.9.2's folder (rules.c, docs/9c-phase8.md E1);
   --quicksave N: the quick-save at the dungeon's N-th turn (E5, tools/port/quicksave_check.py); --ega-planes: in a
   scripted run, the EGA's reads are the card's (the latches, the read map) instead of the RAM's (E2);
   --schedule: the check against the oracle (src/platform/pc/replay.c), headless, the digests to --digests;
   --inspect-out: the inspector's views at each mark (src/inspect/, tools/inspect/check.py).
   The automap (src/automap/, docs/9a-phase6.md): Tab shows it full screen and pauses the game; a window wider than
   the game's picture shows it live beside the game. --automap-test N opens, draws (every layer, peeking) and closes
   it every N frames without a window (exit criterion A6: the game must not notice); --automap-shot writes the full
   map as the run ends; --automap-reveal counts every square as seen. The automap's sidecars (what was seen, per save
   slot) go to <save>/automap/ when played, and in scripted or checked runs only to --automap-dir's automap/.
   --automap-script runs src/automap/automap.h's am_script at the exit, its shots to --automap-shots.
   --automap-debug (or automap_debug=1 in <game>.ini) allows the automap's debug tools (F2 in the map, A7).

   In the one executable (src/frontend/eob.c, docs/9b-phase7.md section 4.1) this host's entry is ww_main(game, ...):
   `eob --play eob1|eob2` (and `eob3pc`, CHGEN.EXE alone for the check against the oracle). pc_embed_run runs a
   program of EOB3 (CHGEN.EXE) in the AESOP host's window and returns when the program ends; the PC is shut down
   after it (docs/99-phase5.md WP11). */
#include <stdio.h>
#include <setjmp.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#else
#include <dlfcn.h>
#include <unistd.h>
#include <sys/stat.h>
#endif
#ifndef PORT_HEADLESS_ONLY
#include <SDL3/SDL.h>
#include "opl3.h"
#endif
#include "../pc/pc.h"
#include "rules.h"
#include "maxstats.h"
#include "../../inspect/inspect.h"
#define WITH_AUTOMAP 1
#include "../../automap/automap.h"
#ifndef PORT_HEADLESS_ONLY
#include "../../automap/am_sdl.h"
#include "present.h"
#include "allattack.h"
#include "keymap.h"
#include "winstate.h"
#endif
#include "../../frontend/games.h"
#include "../../frontend/frontend.h"

#if defined _WIN32 && !defined PORT_HEADLESS_ONLY
void chrome_preinit(void);              /* win_chrome.c: the OS theme and the About box */
void chrome_init(void *hwnd);
void chrome_set_game(const char *id);
#elif !defined PORT_HEADLESS_ONLY
void chrome_set_game(const char *id);   /* sdl_chrome.c: the icon and the About box on macOS and Linux */
void chrome_window(SDL_Window *win);
#endif
static const char *game_id = "eob1";    /* ww_main's game: eob1, eob2, eob3 (CHGEN.EXE) */
#define GAME_ID game_id
#define GAME_CAPTION game_caption(game_id)
static int embedded;                    /* pc_embed_run: CHGEN.EXE in the AESOP host's window */
static int automap_on;                  /* the automap follows this game (not CHGEN) */

static int headless;
static uint32_t tick_limit;
static const char *shot_path;
static const char *frames_dir;          /* --frames: each distinct frame as <n>-<tick>.ppm */
static int frames_n;
static int scale = 3;
static int scale_given;                 /* --scale: the settings' scale is not used */
static GameSettings gset;               /* eob.ini's section of the game (src/frontend/settings.c) */
static const char *sched_path, *digests_path;
static int stride = 1;
#ifdef WITH_AUTOMAP
static int automap_test;                /* --automap-test N */
static const char *automap_shot;        /* --automap-shot FILE */
static const char *automap_dir;         /* --automap-dir DIR: the sidecars' directory in scripted runs */
static const char *automap_script, *automap_shots;     /* --automap-script FILE --automap-shots DIR */
static int automap_debug;               /* --automap-debug or <game>.ini automap_debug=1: the debug tools (A7) */
#endif

/* ---- the screen ------------------------------------------------------------------------------------------ */
/* the picture in any graphics mode (src/platform/pc/video.c: VGA, EGA, CGA, Tandy) */
static void frame_rgb(uint8_t *rgb)
{
    static uint8_t idx[320 * 200], pal[256][3];
    int i;
    if (!video_picture(idx, pal))
        memset(idx, 0, sizeof idx), memset(pal, 0, sizeof pal);
#ifndef PORT_HEADLESS_ONLY
    else
        aa_overlay(idx, pal);           /* ALL ATTACK's button (only on with EOB_ALL_ATTACK_TURN headless) */
#endif
    for (i = 0; i < 320 * 200; i++)
        memcpy(rgb + i * 3, pal[idx[i]], 3);
}

static void write_shot(const char *path)
{
    static uint8_t rgb[320 * 200 * 3];
    FILE *f = fopen(path, "wb");
    if (!f) {
        fprintf(stderr, "eob: cannot write %s\n", path);
        return;
    }
    frame_rgb(rgb);
    fprintf(f, "P6\n320 200\n255\n");
    fwrite(rgb, 1, sizeof rgb, f);
    fclose(f);
}

#ifndef PORT_HEADLESS_ONLY
static void window_shot(void);
#endif

static jmp_buf embed_jmp;
static int embed_rc;
int pc_embed_quit;                      /* the window was closed while the program ran */

#ifdef WITH_AUTOMAP
/* --automap-shot: at the exit, however the run ends (the replay's end exits from src/platform/pc/replay.c) */
static void automap_at_exit(void)
{
    if (automap_shot && am_shot_png(automap_shot, 640, 400, 0))
        fprintf(stderr, "eob: cannot write %s\n", automap_shot);
    if (automap_script && am_script(automap_script, automap_shots ? automap_shots : "."))
        fprintf(stderr, "eob: the automap script %s failed\n", automap_script);
}
#endif

static void finish(int code)
{
    if (shot_path)
        write_shot(shot_path);
#ifndef PORT_HEADLESS_ONLY
    window_shot();
#endif
    fflush(stdout);
    fflush(stderr);
    if (embedded) {
        embed_rc = code;
        longjmp(embed_jmp, 1);
    }
    exit(code);
}

/* ---- SDL3 ----------------------------------------------------------------------------------------------- */
#ifndef PORT_HEADLESS_ONLY
static SDL_Window *win;
static SDL_Renderer *ren;
static SDL_Texture *tex;
static SDL_AudioStream *audio;
static opl3_chip opl;
static uint64_t opl_last;               /* virtual time of the samples made so far */
static uint64_t wall_base_ns;
static int speed = 100;                 /* the game's speed in percent (docs/9c-phase8.md E7) */
#define RATE 44100

static uint8_t scancode_of(SDL_Scancode s)
{
    switch (s) {
    case SDL_SCANCODE_ESCAPE: return 0x01;
    case SDL_SCANCODE_1: return 0x02; case SDL_SCANCODE_2: return 0x03; case SDL_SCANCODE_3: return 0x04;
    case SDL_SCANCODE_4: return 0x05; case SDL_SCANCODE_5: return 0x06; case SDL_SCANCODE_6: return 0x07;
    case SDL_SCANCODE_7: return 0x08; case SDL_SCANCODE_8: return 0x09; case SDL_SCANCODE_9: return 0x0A;
    case SDL_SCANCODE_0: return 0x0B; case SDL_SCANCODE_MINUS: return 0x0C; case SDL_SCANCODE_EQUALS: return 0x0D;
    case SDL_SCANCODE_BACKSPACE: return 0x0E; case SDL_SCANCODE_TAB: return 0x0F;
    case SDL_SCANCODE_Q: return 0x10; case SDL_SCANCODE_W: return 0x11; case SDL_SCANCODE_E: return 0x12;
    case SDL_SCANCODE_R: return 0x13; case SDL_SCANCODE_T: return 0x14; case SDL_SCANCODE_Y: return 0x15;
    case SDL_SCANCODE_U: return 0x16; case SDL_SCANCODE_I: return 0x17; case SDL_SCANCODE_O: return 0x18;
    case SDL_SCANCODE_P: return 0x19; case SDL_SCANCODE_LEFTBRACKET: return 0x1A;
    case SDL_SCANCODE_RIGHTBRACKET: return 0x1B; case SDL_SCANCODE_RETURN: return 0x1C;
    case SDL_SCANCODE_KP_ENTER: return 0x1C; case SDL_SCANCODE_LCTRL: case SDL_SCANCODE_RCTRL: return 0x1D;
    case SDL_SCANCODE_A: return 0x1E; case SDL_SCANCODE_S: return 0x1F; case SDL_SCANCODE_D: return 0x20;
    case SDL_SCANCODE_F: return 0x21; case SDL_SCANCODE_G: return 0x22; case SDL_SCANCODE_H: return 0x23;
    case SDL_SCANCODE_J: return 0x24; case SDL_SCANCODE_K: return 0x25; case SDL_SCANCODE_L: return 0x26;
    case SDL_SCANCODE_SEMICOLON: return 0x27; case SDL_SCANCODE_APOSTROPHE: return 0x28;
    case SDL_SCANCODE_GRAVE: return 0x29; case SDL_SCANCODE_LSHIFT: return 0x2A;
    case SDL_SCANCODE_BACKSLASH: return 0x2B; case SDL_SCANCODE_Z: return 0x2C; case SDL_SCANCODE_X: return 0x2D;
    case SDL_SCANCODE_C: return 0x2E; case SDL_SCANCODE_V: return 0x2F; case SDL_SCANCODE_B: return 0x30;
    case SDL_SCANCODE_N: return 0x31; case SDL_SCANCODE_M: return 0x32; case SDL_SCANCODE_COMMA: return 0x33;
    case SDL_SCANCODE_PERIOD: return 0x34; case SDL_SCANCODE_SLASH: return 0x35;
    case SDL_SCANCODE_RSHIFT: return 0x36; case SDL_SCANCODE_KP_MULTIPLY: return 0x37;
    case SDL_SCANCODE_LALT: case SDL_SCANCODE_RALT: return 0x38; case SDL_SCANCODE_SPACE: return 0x39;
    case SDL_SCANCODE_CAPSLOCK: return 0x3A;
    case SDL_SCANCODE_F1: return 0x3B; case SDL_SCANCODE_F2: return 0x3C; case SDL_SCANCODE_F3: return 0x3D;
    case SDL_SCANCODE_F4: return 0x3E; case SDL_SCANCODE_F5: return 0x3F; case SDL_SCANCODE_F6: return 0x40;
    case SDL_SCANCODE_F7: return 0x41; case SDL_SCANCODE_F8: return 0x42; case SDL_SCANCODE_F9: return 0x43;
    case SDL_SCANCODE_F10: return 0x44;
    case SDL_SCANCODE_HOME: case SDL_SCANCODE_KP_7: return 0x47;
    case SDL_SCANCODE_UP: case SDL_SCANCODE_KP_8: return 0x48;
    case SDL_SCANCODE_PAGEUP: case SDL_SCANCODE_KP_9: return 0x49; case SDL_SCANCODE_KP_MINUS: return 0x4A;
    case SDL_SCANCODE_LEFT: case SDL_SCANCODE_KP_4: return 0x4B; case SDL_SCANCODE_KP_5: return 0x4C;
    case SDL_SCANCODE_RIGHT: case SDL_SCANCODE_KP_6: return 0x4D; case SDL_SCANCODE_KP_PLUS: return 0x4E;
    case SDL_SCANCODE_END: case SDL_SCANCODE_KP_1: return 0x4F;
    case SDL_SCANCODE_DOWN: case SDL_SCANCODE_KP_2: return 0x50;
    case SDL_SCANCODE_PAGEDOWN: case SDL_SCANCODE_KP_3: return 0x51;
    case SDL_SCANCODE_INSERT: case SDL_SCANCODE_KP_0: return 0x52;
    case SDL_SCANCODE_DELETE: case SDL_SCANCODE_KP_PERIOD: return 0x53;
    default: return 0;
    }
}

#ifdef WITH_AUTOMAP
static int nevents_any(void);
static int tab_taken;                   /* the automap took Tab's press: its release is not the game's either */
#endif

static int quicksave_wanted;            /* the quick-save key was pressed (docs/9c-phase8.md E5) */
static uint64_t play_turn;              /* SDL_GetTicks at the dungeon's input (hooks.tsv id 1) last */

/* the game is at its dungeon's input: the typing keys' rows of the key scheme apply (keymap.c) */
static int in_play(void)
{
    return play_turn && SDL_GetTicks() - play_turn < 1000;
}

static void pump(void)
{
    SDL_Event e;
    while (SDL_PollEvent(&e)) {
        if (winstate_key(win, &e))      /* Alt+Enter: full screen and back; not the game's key */
            continue;
#ifdef WITH_AUTOMAP
        if ((e.type == SDL_EVENT_KEY_DOWN || e.type == SDL_EVENT_KEY_UP) && e.key.scancode == SDL_SCANCODE_TAB &&
            automap_on && !nevents_any()) {
            if (e.type == SDL_EVENT_KEY_DOWN && !e.key.repeat)
                tab_taken = am_key(AMK_TAB, 0);
            if (tab_taken) {
                if (e.type == SDL_EVENT_KEY_UP)
                    tab_taken = 0;
                continue;
            }
        }
#endif
        if (e.type == SDL_EVENT_QUIT) {
            if (embedded)
                pc_embed_quit = 1;
            finish(0);
        }
        else if (e.type == SDL_EVENT_KEY_DOWN || e.type == SDL_EVENT_KEY_UP) {
            /* a held key repeats its make code, as the keyboard's typematic does (CHGEN's +/- step on); the
               player's keys first (keymap.c) */
            int to = keymap_event(e.key.scancode, e.type == SDL_EVENT_KEY_DOWN, in_play());
            uint8_t sc;
            if (to == SDL_SCANCODE_SPACE && aa_space(e.type == SDL_EVENT_KEY_DOWN, e.key.repeat))
                continue;                   /* ALL ATTACK (allattack.c) */
            if (to == KEYMAP_QUICKSAVE) {
                if (e.type == SDL_EVENT_KEY_DOWN && !e.key.repeat)
                    quicksave_wanted = 1;
                continue;
            }
            sc = scancode_of((SDL_Scancode)to);
            if (sc)
                pc_key(e.type == SDL_EVENT_KEY_DOWN ? sc : (uint8_t)(sc | 0x80));
        } else if (e.type == SDL_EVENT_MOUSE_MOTION || e.type == SDL_EVENT_MOUSE_BUTTON_DOWN ||
                   e.type == SDL_EVENT_MOUSE_BUTTON_UP) {
            float fx, fy;
            SDL_MouseButtonFlags b = SDL_GetMouseState(&fx, &fy);
            int x, y, buttons = 0;
            present_mouse(ren, fx, fy, 320, 200, &x, &y);
            if (b & SDL_BUTTON_LMASK) buttons |= 1;
            if (b & SDL_BUTTON_RMASK) buttons |= 2;
            pc_mouse(x, y, aa_mouse(x, y, buttons));
        }
    }
}

static void opl_render_to(uint64_t t)
{
    static int16_t buf[2 * 4096];
    uint64_t want;
    if (!audio || t <= opl_last)
        return;
    if (SDL_GetAudioStreamQueued(audio) == 0) {     /* the device ran dry (or the start): a cushion of 40 ms */
        static const int16_t quiet[2 * RATE / 25];
        SDL_PutAudioStreamData(audio, quiet, (int)sizeof quiet);
    }
    want = (t - opl_last) * RATE / PIT_HZ;
    while (want > 0) {
        uint32_t n = want > 4096 ? 4096 : (uint32_t)want;
        OPL3_GenerateStream(&opl, buf, n);
        {   /* at most a quarter of a second ahead of the device (its clock and the wall clock part slowly): only
               what would go beyond is left out, not the whole piece */
            int room = RATE * 4 / 4 - SDL_GetAudioStreamQueued(audio);
            int bytes = (int)(n * 4) < room ? (int)(n * 4) : room & ~3;
            if (bytes > 0)
                SDL_PutAudioStreamData(audio, buf, bytes);
        }
        want -= n;
        opl_last += (uint64_t)n * PIT_HZ / RATE;
    }
}

static void opl_write(uint8_t reg, uint8_t val, uint64_t now)
{
    opl_render_to(now);
    OPL3_WriteRegBuffered(&opl, reg, val);
}

/* the text modes (START's questions): the 80x25 cells at B8000h in SDL's 8x8 debug font, doubled in height to
   640x400, in the 16 CGA colours, with the BIOS cursor; CP437's line drawing as ASCII */
static char text_glyph(uint8_t c)
{
    if (c >= 0x20 && c < 0x7F)
        return (char)c;
    if (c == 0xB3 || c == 0xBA)
        return '|';
    if (c == 0xC4 || c == 0xCD)
        return '-';
    if ((c >= 0xB4 && c <= 0xDA) || c == 0xC5 || c == 0xCE)
        return '+';
    if ((c >= 0xB0 && c <= 0xB2) || c == 0xDB || c == 0xFE)
        return '#';
    return ' ';
}

static void keep_window(void);

static void draw_text(void)
{
    static const uint8_t cga[16][3] = {
        {0, 0, 0}, {0, 0, 170}, {0, 170, 0}, {0, 170, 170}, {170, 0, 0}, {170, 0, 170}, {170, 85, 0},
        {170, 170, 170}, {85, 85, 85}, {85, 85, 255}, {85, 255, 85}, {85, 255, 255}, {255, 85, 85},
        {255, 85, 255}, {255, 255, 85}, {255, 255, 255}};
    const uint8_t *t = pc_mem() + 0xB8000, *bda = pc_mem() + 0x400;
    int row, col;
    SDL_SetRenderLogicalPresentation(ren, 640, 400, SDL_LOGICAL_PRESENTATION_LETTERBOX);
    SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
    SDL_RenderClear(ren);
    SDL_SetRenderScale(ren, 1.0f, 2.0f);
    for (row = 0; row < 25; row++)
        for (col = 0; col < 80; col++) {
            uint8_t ch = t[(row * 80 + col) * 2], at = t[(row * 80 + col) * 2 + 1];
            char str[2] = {text_glyph(ch), 0};
            const uint8_t *bg = cga[at >> 4 & 7], *fg = cga[at & 15];
            if (at >> 4 & 7) {
                SDL_FRect r = {(float)col * 8, (float)row * 8, 8, 8};
                SDL_SetRenderDrawColor(ren, bg[0], bg[1], bg[2], 255);
                SDL_RenderFillRect(ren, &r);
            }
            if (str[0] != ' ') {
                SDL_SetRenderDrawColor(ren, fg[0], fg[1], fg[2], 255);
                SDL_RenderDebugText(ren, (float)col * 8, (float)row * 8, str);
            }
        }
    if (SDL_GetTicks() / 250 % 2 && bda[0x51] < 25 && bda[0x50] < 80) {
        SDL_FRect r = {(float)bda[0x50] * 8, (float)bda[0x51] * 8 + 7, 8, 1};
        SDL_SetRenderDrawColor(ren, 170, 170, 170, 255);
        SDL_RenderFillRect(ren, &r);
    }
    SDL_SetRenderScale(ren, 1.0f, 1.0f);
    SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
    keep_window();
    SDL_RenderPresent(ren);
}

/* debugging: EOB_WINDOW_SHOT=FILE.bmp saves what the window showed last, at the end of the run */
static SDL_Surface *last_window;

static void window_shot(void)
{
    const char *path = getenv("EOB_WINDOW_SHOT");
    if (path && last_window)
        SDL_SaveBMP(last_window, path);
}

static void keep_window(void)
{
    if (!getenv("EOB_WINDOW_SHOT"))
        return;
    SDL_DestroySurface(last_window);
    last_window = SDL_RenderReadPixels(ren, NULL);
}

#ifdef WITH_AUTOMAP
/* the automap's screen: the game's key releases go on to it (no key stays held), the clock skips the pause */
static void automap_key_up(SDL_Scancode s)
{
    uint8_t sc = scancode_of(s);
    if (sc)
        pc_key((uint8_t)(sc | 0x80));
}

static void automap_quit(void)
{
    finish(0);
}

static void automap_screen(void)
{
    wall_base_ns += am_sdl_screen(ren, automap_key_up, automap_quit, 320, 200);
    tab_taken = 0;
}
#endif

static void on_vsync(void)
{
    void *pixels;
    int pitch, y, x;
#ifdef WITH_AUTOMAP
    int lw = 0;
    SDL_FRect game_dst = { 0, 0, 320, 200 };
#endif
    pump();
    /* the music made up to now at each picture too, not only at the OPL's writes: a held note writes nothing, and
       the device would run dry until the next write (heard as a stutter: EOB2's character generator) */
    opl_render_to(pc_now());
#ifdef WITH_AUTOMAP
    if (automap_on && am_is_open())
        automap_screen();
#endif
    if (pc_vga.mode == 2 || pc_vga.mode == 3 || pc_vga.mode == 7) {
        draw_text();
        return;
    }
#ifdef WITH_AUTOMAP
    lw = automap_on && gset.automap_panel ? am_sdl_panel_width(ren, 320, present_height(200)) : 0;
    present_layout(ren, tex, 320, 200, lw, &game_dst);
#else
    {
        SDL_FRect game_dst;
        present_layout(ren, tex, 320, 200, 0, &game_dst);
    }
#endif
    if (SDL_LockTexture(tex, NULL, &pixels, &pitch)) {
        static uint8_t idx[320 * 200], rgb[256][3];
        uint32_t pal[256];
        int i, shown = video_picture(idx, rgb);     /* VGA, EGA, CGA, Tandy (src/platform/pc/video.c) */
        if (shown)
            aa_overlay(idx, rgb);           /* EOB1/EOB2's ALL ATTACK button (allattack.c) */
        for (i = 0; i < 256; i++)
            pal[i] = 0xFF000000u | (uint32_t)rgb[i][0] << 16 | (uint32_t)rgb[i][1] << 8 | rgb[i][2];
        present_palette(pal);
        for (y = 0; y < 200; y++) {
            uint32_t *row = (uint32_t *)((uint8_t *)pixels + y * pitch);
            for (x = 0; x < 320; x++)
                row[x] = shown ? pal[idx[y * 320 + x]] : 0xFF000000u;
        }
        SDL_UnlockTexture(tex);
    }
    SDL_RenderClear(ren);
#ifdef WITH_AUTOMAP
    present_picture(ren, tex, &game_dst, 200);
    if (lw)
        am_sdl_draw_panel(ren, 320, present_height(200), lw);
#else
    SDL_RenderTexture(ren, tex, NULL, NULL);
#endif
    keep_window();
    SDL_RenderPresent(ren);
}

static int wall_wait(uint64_t until)
{
    uint64_t target = wall_base_ns + until * 1000000000ull / PIT_HZ * 100 / (uint64_t)speed;
    uint64_t t = SDL_GetTicksNS();
    if (t + 200000 < target) {
        static uint64_t last_pump;
        if (target - t > 2000000)
            target = t + 2000000;       /* sleep at most 2 ms, then look at the window again */
        SDL_DelayNS(target - t);
        if (SDL_GetTicksNS() - last_pump > 10000000) {
            last_pump = SDL_GetTicksNS();
            pump();
        }
    }
    if (t > target + 100000000ull)       /* far behind (a stall): virtual time does not try to catch up */
        wall_base_ns += t - target;
    return 0;
}

static SDL_Window *embed_win;
static SDL_Renderer *embed_ren;

static void sdl_init(void)
{
    SDL_AudioSpec spec;
    if (embedded) {
        win = embed_win;
        ren = embed_ren;
    } else {
    if (!SDL_Init(SDL_INIT_VIDEO | SDL_INIT_AUDIO | SDL_INIT_EVENTS)) {
        fprintf(stderr, "eob: SDL_Init: %s\n", SDL_GetError());
        exit(2);
    }
#ifdef _WIN32
    chrome_set_game(GAME_ID);
    chrome_preinit();
#endif
    if (!SDL_CreateWindowAndRenderer(GAME_CAPTION, 320 * scale, 240 * scale,
                                     SDL_WINDOW_RESIZABLE | SDL_WINDOW_HIDDEN, &win, &ren)) {
        fprintf(stderr, "eob: window: %s\n", SDL_GetError());
        exit(2);
    }
#ifdef _WIN32
    chrome_init(SDL_GetPointerProperty(SDL_GetWindowProperties(win), SDL_PROP_WINDOW_WIN32_HWND_POINTER, NULL));
#else
    chrome_set_game(GAME_ID);           /* sdl_chrome.c: the window's icon; Ctrl+F1 is the About box */
    chrome_window(win);
#endif
    /* played by hand: the window where it was left (eob.ini window=, winstate.c), kept again at the end */
    winstate_restore(win, nevents_any() ? NULL : gset.window);
    if (!nevents_any())
        winstate_track(win, NULL, GAME_ID);    /* eob.ini beside the executable */
    if (gset.fullscreen && !nevents_any())
        SDL_SetWindowFullscreen(win, true);
    }
    SDL_SetRenderLogicalPresentation(ren, 320, 200, SDL_LOGICAL_PRESENTATION_LETTERBOX);
    tex = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, 320, 200);
    SDL_SetTextureScaleMode(tex, SDL_SCALEMODE_NEAREST);
    present_set(gset.scale_mode, gset.filter);
    present_set_flash(gset.no_flash);
    keymap_init(&gset);
    aa_init(GAME_ID, gset.all_attack && !nevents_any());
    SDL_HideCursor();
    spec.format = SDL_AUDIO_S16;
    spec.channels = 2;
    spec.freq = RATE;
    audio = SDL_OpenAudioDeviceStream(SDL_AUDIO_DEVICE_DEFAULT_PLAYBACK, &spec, NULL, NULL);
    if (audio)
        SDL_ResumeAudioStreamDevice(audio);
    OPL3_Reset(&opl, RATE);
    pc_opl.on_write = opl_write;
    pc_on_vsync = on_vsync;
    pc_wall_wait = wall_wait;
    if (gset.speed != 100 && !embedded) {   /* the game's speed: the PIT against the clock, the sound as fast */
        speed = gset.speed;
        if (audio)
            SDL_SetAudioStreamFrequencyRatio(audio, speed / 100.0f);
    }
    wall_base_ns = SDL_GetTicksNS();
}
#endif

/* ---- replay input and the records of the oracle (tools/oracle/oracle.py: frames, OPL, marks) --------------- */
typedef struct { uint32_t tick; char kind; int a, b, c; uint8_t codes[8]; int ncodes; char name[32]; } Event;
static Event *events;
static int nevents, ev_pos;
static FILE *hashes_out;
static FILE *inspect_out;               /* --inspect-out: the inspector's views at each mark (tools/inspect/check.py) */

static void inspect_mark(const char *name)
{
    if (inspect_out) {
        insp_write(inspect_out, name);
        fflush(inspect_out);
    }
}
static char last_frame[41] = "";
static Sha1 opl_roll;
static uint8_t opl_tick_buf[8192];
static int opl_tick_n;

static void load_events(const char *path)
{
    FILE *f = fopen(path, "r");
    char line[256];
    int cap = 0;
    if (!f) {
        fprintf(stderr, "eob: cannot read %s\n", path);
        exit(2);
    }
    while (fgets(line, sizeof line, f)) {
        Event e;
        char kind[16];
        int off = 0, n;
        memset(&e, 0, sizeof e);
        if (line[0] == '#' || sscanf(line, "%u %15s %n", &e.tick, kind, &off) < 2)
            continue;
        if (!strcmp(kind, "end")) {
            tick_limit = e.tick;
            continue;
        }
        if (!strcmp(kind, "key")) {
            unsigned v;
            const char *p = line + off;
            e.kind = 'k';
            while (e.ncodes < 8 && sscanf(p, "%x%n", &v, &n) == 1) {
                e.codes[e.ncodes++] = (uint8_t)v;
                p += n;
            }
        } else if (!strcmp(kind, "mouse")) {
            e.kind = 'm';
            sscanf(line + off, "%d %d %d", &e.a, &e.b, &e.c);
        } else if (!strcmp(kind, "mark")) {
            e.kind = 'M';
            sscanf(line + off, "%31s", e.name);
        } else
            continue;
        if (nevents == cap) {
            cap = cap ? cap * 2 : 256;
            events = (Event *)realloc(events, (size_t)cap * sizeof(Event));
        }
        events[nevents++] = e;
    }
    fclose(f);
}

/* --frames: each distinct picture (by its colours: the EGA's planes change without the bytes the oracle hashes) */
static void frame_shot(const char *hex)
{
    static uint8_t rgb[320 * 200 * 3];
    static char last_rgb[41] = "";
    char h[41], path[1024];
    uint8_t d[20];
    Sha1 s;
    frame_rgb(rgb);
    sha1_init(&s);
    sha1_update(&s, rgb, sizeof rgb);
    sha1_final(&s, d);
    sha1_hex(d, h);
    if (!strcmp(h, last_rgb))
        return;
    memcpy(last_rgb, h, 41);
    snprintf(path, sizeof path, "%s/%04d-%06u-%.8s.ppm", frames_dir, frames_n++, pc_tick(), hex);
    write_shot(path);
}

/* the screen as the oracle hashes it (video.c video_hash) */
static int sample(void)
{
    Sha1 s;
    uint8_t d[20];
    char hex[41];
    sha1_init(&s);
    video_hash(&s);                     /* src/platform/pc/video.c */
    sha1_final(&s, d);
    sha1_hex(d, hex);
    if (frames_dir && pc_vga.mode != 2 && pc_vga.mode != 3 && pc_vga.mode != 7)
        frame_shot(hex);
    if (!strcmp(hex, last_frame))
        return 0;
    memcpy(last_frame, hex, 41);
    if (hashes_out)
        fprintf(hashes_out, "@%u frame %s\n", pc_tick(), hex);
    return 1;
}

static void (*opl_audio)(uint8_t, uint8_t, uint64_t);

static void opl_write_both(uint8_t reg, uint8_t val, uint64_t now)
{
    if (opl_tick_n + 2 <= (int)sizeof opl_tick_buf) {
        opl_tick_buf[opl_tick_n++] = reg;
        opl_tick_buf[opl_tick_n++] = val;
    }
    if (opl_audio)
        opl_audio(reg, val, now);
}

static void opl_end_tick(uint32_t tick)
{
    Sha1 c;
    uint8_t d[20];
    char hex[41];
    if (!opl_tick_n)
        return;
    sha1_update(&opl_roll, opl_tick_buf, (size_t)opl_tick_n);
    opl_tick_n = 0;
    c = opl_roll;
    sha1_final(&c, d);
    sha1_hex(d, hex);
    if (hashes_out)
        fprintf(hashes_out, "@%u opl %s\n", tick, hex);
}


static void on_tick(uint32_t t)
{
    if (t)
        opl_end_tick(t - 1);
    while (ev_pos < nevents && events[ev_pos].tick <= t) {
        Event *e = &events[ev_pos++];
        int i;
        if (e->kind == 'k')
            for (i = 0; i < e->ncodes; i++)
                pc_key(e->codes[i]);
        else if (e->kind == 'm')
#ifndef PORT_HEADLESS_ONLY
            pc_mouse(e->a, e->b, aa_mouse(e->a, e->b, e->c));   /* as played (ALL ATTACK off in the replays) */
#else
            pc_mouse(e->a, e->b, e->c);
#endif
        else if (e->kind == 'M') {
            sample();
            if (hashes_out)
                fprintf(hashes_out, "@%u mark %s %s\n", t, e->name, last_frame);
            fprintf(stderr, "  mark %-12s tick %6u frame %s\n", e->name, t, last_frame);
            inspect_mark(e->name);
        }
    }
    if (tick_limit && t >= tick_limit) {
        if (hashes_out) {
            fprintf(hashes_out, "end @%u\n", t);
            fclose(hashes_out);
            hashes_out = NULL;
        }
        fprintf(stderr, "eob: tick limit %u reached\n", tick_limit);
        finish(0);
    }
}

static void (*vsync_front)(void);

#ifdef WITH_AUTOMAP
static int nevents_any(void)
{
    return nevents > 0;
}

/* each frame: the automap reads the game; --automap-test exercises it as a player would, without a window */
static void automap_frame(void)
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
#endif

static void on_vsync_record(void)
{
    sample();
#ifdef WITH_AUTOMAP
    if (!sched_path && automap_on)
        automap_frame();
#endif
    if (vsync_front)
        vsync_front();
}

/* ---- programs ------------------------------------------------------------------------------------------- */
static char exe_dir[1024];              /* where eob.ini and the saves are (data_directory) */

static void lib_name(const char *dos_path, char *out, size_t cap)
{
    const char *b = dos_path, *p;
    char base[32];
    size_t n = 0;
    for (p = dos_path; *p; p++)
        if (*p == '\\' || *p == '/' || *p == ':')
            b = p + 1;
    for (p = b; *p && *p != '.' && n + 1 < sizeof base; p++)
        base[n++] = (char)tolower((unsigned char)*p);
    base[n] = 0;
#ifdef _WIN32
    snprintf(out, cap, "%s\\%s_%s.dll", exe_directory(), GAME_ID, base);
#else
#ifdef __APPLE__
    snprintf(out, cap, "%s/%s_%s.dylib", exe_directory(), GAME_ID, base);
#else
    snprintf(out, cap, "%s/%s_%s.so", exe_directory(), GAME_ID, base);
#endif
#endif
}

#ifdef _WIN32
static HMODULE cur_lib;                 /* the program's library, while it runs */
#else
static void *cur_lib;
#endif

/* ---- the quick-save (docs/9c-phase8.md section 4.6): at the dungeon's input (hooks.tsv id 1) the game's own
   saveGame writes the save (EOB1: EOBDATA.SAV; EOB2: slot 5, named QUICK SAVE), and its printWarning says so ---- */
static void *lib_symbol(const char *name)
{
    if (!cur_lib)
        return NULL;
#ifdef _WIN32
    return (void *)GetProcAddress(cur_lib, name);
#else
    return dlsym(cur_lib, name);
#endif
}

static void *game_call(const char *name)
{
    const PcCall *c = (const PcCall *)lib_symbol(PC_CALLS);
    for (; c && c->name; c++)
        if (!strcmp(c->name, name))
            return c->fn;
    return NULL;
}

static void quicksave(void)
{
    int16_t (*save1)(void) = (int16_t (*)(void))game_call("saveGame");
    int16_t (*save2)(int16_t) = (int16_t (*)(int16_t))game_call("saveGame");
    void (*warn)(char *) = (void (*)(char *))game_call("printWarning");
    static char saved[] = "Game saved (quick-save).\r", failed[] = "The game could not be saved.\r";
    int ok;
    if (!save1 || !warn)
        return;
    if (!strcmp(GAME_ID, "eob1"))
        ok = save1() != 0;
    else {
        const PcRule *r = (const PcRule *)lib_symbol(PC_RULES);
        for (; r && r->name && strcmp(r->name, "saveSlotNames"); r++)
            ;
        if (!r || !r->name)
            return;
        memset((char *)r->p + 5 * 20, 0, 20);
        memcpy((char *)r->p + 5 * 20, "QUICK SAVE", 10);
        ok = save2(5) != 0;
    }
    warn(ok ? saved : failed);
    pc_log("quick-save: %s", ok ? "saved" : "failed");
}

static int quicksave_turn;              /* --quicksave N: at the dungeon's N-th turn (the checks) */
static int ega_planes;                  /* --ega-planes: the EGA's reads are the card's in a scripted run */

static int no_copy_protection;          /* eob.ini disable_copy_protection: the manual's word is not asked for */

static int on_hook(int id)
{
    if (id == 5) {                      /* checkPassword: not 0 leaves it out, as after the right word */
        if (no_copy_protection)
            pc_log("copy protection: the question left out");
        return no_copy_protection;
    }
    if (id >= 2 && id <= 4)             /* the character generator (maxstats.c) */
        ms_hook(id, game_call, (const PcRule *)lib_symbol(PC_RULES));
#ifndef PORT_HEADLESS_ONLY
    if (id == 1) {                      /* ALL ATTACK (allattack.c): its attack, at this safe point */
        play_turn = SDL_GetTicks();     /* the key scheme's typing keys apply (keymap.c) */
        aa_turn(game_call, (const PcRule *)lib_symbol(PC_RULES));
    }
#endif
    if (id == 1 && quicksave_turn > 0 && --quicksave_turn == 0)
        quicksave_wanted = 1;
    if (id == 1 && quicksave_wanted) {
        quicksave_wanted = 0;
        quicksave();
    }
    return 0;
}

static int run_program(const char *dos_path, const char *tail)
{
    char lib[1200], *argv[16], args[128], *tok;
    int argc = 0, rc;
    PcProgramEntry entry;
    lib_name(dos_path, lib, sizeof lib);
#ifdef _WIN32
    HMODULE h = cur_lib = LoadLibraryA(lib);
    if (!h) {
        fprintf(stderr, "eob: cannot load %s (error %lu)\n", lib, GetLastError());
        return -1;
    }
    entry = (PcProgramEntry)(void *)GetProcAddress(h, PC_PROGRAM_ENTRY);
#else
    void *h = cur_lib = dlopen(lib, RTLD_NOW | RTLD_LOCAL);
    if (!h) {
        fprintf(stderr, "eob: cannot load %s: %s\n", lib, dlerror());
        return -1;
    }
    entry = (PcProgramEntry)dlsym(h, PC_PROGRAM_ENTRY);
#endif
    if (!entry) {
        fprintf(stderr, "eob: %s has no %s\n", lib, PC_PROGRAM_ENTRY);
        return -1;
    }
    {
        static char prog[128];
        snprintf(prog, sizeof prog, "C:\\%s", dos_path);
        argv[argc++] = prog;
    }
    snprintf(args, sizeof args, "%s", tail);
    for (tok = strtok(args, " "); tok && argc < 15; tok = strtok(NULL, " "))
        argv[argc++] = tok;
    argv[argc] = NULL;
    pc_log("run %s \"%s\" (%s)", dos_path, tail, lib);
    if (rules_active()) {               /* the game rules' variables, before the program runs */
#ifdef _WIN32
        rules_program(dos_path, (const PcRule *)(void *)GetProcAddress(h, PC_RULES));
#else
        rules_program(dos_path, (const PcRule *)dlsym(h, PC_RULES));
#endif
    }
    insp_program(dos_path);
    pc_next_program[0] = 0;
    rc = entry(pc_api(), argc, argv);
    pc_program_ended();
    insp_program(NULL);
#ifdef _WIN32
    FreeLibrary(h);
#else
    dlclose(h);
#endif
    cur_lib = NULL;
    return rc;
}

/* the game's files: --game, else the current directory when it holds the game, else <exe>/<game>.ini (game=DIR,
   save=DIR, the latter relative to the executable; tools/port/build.py writes it for the working copies under
   build/work/) */
static int has_game(const char *dir)
{
    char path[1200];
    FILE *f;
    snprintf(path, sizeof path, "%s/START.EXE", dir);
    if ((f = fopen(path, "rb")) == NULL) {
        snprintf(path, sizeof path, "%s/start.exe", dir);
        f = fopen(path, "rb");
    }
    if (f)
        fclose(f);
    return f != NULL;
}

/* a relative directory of <game>.ini is the executable's: the save directory lies beside the binary */
static void beside_exe(char *out, size_t cap, const char *dir)
{
    int absolute = dir[0] == '/' || dir[0] == '\\' || (dir[0] && dir[1] == ':');
    if (absolute)
        snprintf(out, cap, "%s", dir);
    else
        snprintf(out, cap, "%s/%s", exe_dir, dir);
}

/* the directory and its parents (the save directory's first use) */
static void make_dirs(const char *dir)
{
    char p[1200];
    size_t i;
    snprintf(p, sizeof p, "%s", dir);
    for (i = 1; p[i]; i++)
        if ((p[i] == '/' || p[i] == '\\') && p[i - 1] != ':') {
            char c = p[i];
            p[i] = 0;
#ifdef _WIN32
            CreateDirectoryA(p, NULL);
#else
            mkdir(p, 0777);
#endif
            p[i] = c;
        }
#ifdef _WIN32
    CreateDirectoryA(p, NULL);
#else
    mkdir(p, 0777);
#endif
}

/* played in the window, the saves go to <game>.ini's save= (relative: beside the executable), else to
   save/<game> beside the executable; the replays and checks give --save */
static void find_save(PcConfig *cfg, const char *ini_save)
{
    static char save[1200];
    char rel[64];
    if (cfg->savedir || cfg->mode != PC_INTERACTIVE)
        return;
    snprintf(rel, sizeof rel, "save/%s", GAME_ID);
    beside_exe(save, sizeof save, ini_save && ini_save[0] ? ini_save : rel);
    make_dirs(save);
    cfg->savedir = save;
}

/* eob.ini's section of the game (src/frontend/settings.c, docs/9b-phase7.md section 4.3): the game's and the saves'
   folders, and, played in the window, the settings that replace START's and SETUP's questions */
static int find_game(PcConfig *cfg)
{
    static char game[1024], save[1024];
    char path[1200], line[1400];
    Settings set;
    GameSettings *g;
    settings_load(&set, exe_dir);
    snprintf(path, sizeof path, "%s/eob.ini", exe_dir);
    g = settings_game(&set, GAME_ID);
    if (g) {
        gset = *g;
        if (g->game[0])
            beside_exe(game, sizeof game, g->game);  /* relative: beside the executable, as the launcher reads it */
        snprintf(save, sizeof save, "%s", g->save);
#ifdef WITH_AUTOMAP
        if (g->automap_debug)
            automap_debug = 1;
#endif
    } else
        settings_defaults(&gset, GAME_ID);
    if (!scale_given)
        scale = gset.scale;
    find_save(cfg, save);
    if (cfg->gamedir)
        return 1;
    if (has_game(".")) {
        cfg->gamedir = ".";
        return 1;
    }
    if (game[0] && has_game(game)) {
        cfg->gamedir = game;
        return 1;
    }
    snprintf(line, sizeof line, "The game's files (START.EXE) were not found. Choose the game's folder in the "
             "launcher (eob), give eob --play %s --game DIR, or name the folder in %s ([%s] game=DIR).", GAME_ID, path,
             GAME_ID);
    fprintf(stderr, "eob: %s\n", line);
#ifndef PORT_HEADLESS_ONLY
    if (!headless)
        SDL_ShowSimpleMessageBox(SDL_MESSAGEBOX_ERROR, GAME_CAPTION, line, NULL);
#endif
    return 0;
}

/* EOB2's START.EXE ends at once without EOSPREFS.DAT, which the original's SETUP.EXE writes (three words: the
   graphics, 3 MGA (VGA), 5 XGA (EGA); the sound, 1 AdLib or Sound Blaster, 0 none; the mouse, 1 or 0). Played in the
   window, the
   host writes SETUP's answers from the settings (graphics: docs/9c-phase8.md section 4.3) into the save directory,
   which the game reads before its own folder (docs/9b-phase7.md section 4.3; the replays bring their own). */
static void default_prefs(const PcConfig *cfg)
{
    unsigned char prefs[6] = {3, 0, 1, 0, 1, 0};
    char path[1200];
    FILE *f;
    if (!cfg->savedir)
        return;
    prefs[0] = !strcmp(gset.graphics, "ega") ? 5 : 3;
    prefs[2] = strcmp(gset.sound, "off") ? 1 : 0;
    prefs[4] = cfg->mouse ? 1 : 0;
    snprintf(path, sizeof path, "%s/EOSPREFS.DAT", cfg->savedir);
    if ((f = fopen(path, "wb")) != NULL) {
        fwrite(prefs, 1, sizeof prefs, f);
        fclose(f);
    }
}

/* Saving copies LEVELS.TMP, which the game itself creates only on leaving a level: before that, a save asks for "the
   disk containing LEVELS.TMP". The original installs ship one (EOB1 CD and EOB2 floppy in the game's directory, GOG
   in __support/save, laid over the game by its DOSBox). Played in the window without one, the host seeds the save
   directory: GOG's copy when the game's directory has it, else zeros of the file's size (the levels a new game has
   not left are never read from it). */
static void seed_levels_tmp(const PcConfig *cfg)
{
    static const char *const names[2] = {"LEVELS.TMP", "levels.tmp"};
    const char *dirs[2] = {cfg->savedir, cfg->gamedir};
    long size = !strcmp(GAME_ID, "eob2") ? 17 * 0x852 : 12 * 0x7F8;
    char path[1200];
    FILE *f, *src;
    int i, j;
    if (!cfg->savedir)
        return;
    for (i = 0; i < 2; i++)
        for (j = 0; j < 2; j++) {
            if (!dirs[i])
                continue;
            snprintf(path, sizeof path, "%s/%s", dirs[i], names[j]);
            if ((f = fopen(path, "rb")) != NULL) {
                fclose(f);
                return;
            }
        }
    snprintf(path, sizeof path, "%s/__support/save/LEVELS.TMP", cfg->gamedir);
    src = fopen(path, "rb");
    snprintf(path, sizeof path, "%s/LEVELS.TMP", cfg->savedir);
    if ((f = fopen(path, "wb")) != NULL) {
        if (src) {
            char buf[4096];
            size_t n;
            while ((n = fread(buf, 1, sizeof buf, src)) > 0)
                fwrite(buf, 1, n, f);
        } else
            for (; size > 0; size--)
                fputc(0, f);
        fclose(f);
    }
    if (src)
        fclose(src);
}

/* EOB1's saveGame (and the camp menu's Save, and the title's Load) first opens EOBDATA.SAV to read it, which asks
   for "the disk containing EOBDATA.SAV" without end when it is missing: the CD ships one in the game's directory,
   GOG only in __support/save (laid over the game by its DOSBox), other copies none (GitHub issue #2). Played in the
   window without one, the host puts an empty one in the save directory: the save writes it whole, a load of it
   says "Unable to load your saved game!", and the launcher lists no slot for an empty file. */
static void seed_eobdata_sav(const PcConfig *cfg)
{
    static const char *const names[2] = {"EOBDATA.SAV", "eobdata.sav"};
    const char *dirs[2] = {cfg->savedir, cfg->gamedir};
    char path[1200];
    FILE *f;
    int i, j;
    if (!cfg->savedir)
        return;
    for (i = 0; i < 2; i++)
        for (j = 0; j < 2; j++) {
            if (!dirs[i])
                continue;
            snprintf(path, sizeof path, "%s/%s", dirs[i], names[j]);
            if ((f = fopen(path, "rb")) != NULL) {
                fclose(f);
                return;
            }
        }
    snprintf(path, sizeof path, "%s/EOBDATA.SAV", cfg->savedir);
    if ((f = fopen(path, "wb")) != NULL)
        fclose(f);
}

static int host_main(int argc, char **argv)
{
    PcConfig cfg;
    const char *program = NULL, *tail = "", *clock = "1992-01-01T12:00:00";
    const char *rules_arg = NULL, *patch_arg = NULL;
    char cur[128], cur_tail[128];
    int i, rc = 0, setup = 0;
    memset(&cfg, 0, sizeof cfg);
    cfg.mouse = 1;
    for (i = 1; i < argc; i++) {
        const char *a = argv[i];
        const char *v = i + 1 < argc ? argv[i + 1] : NULL;
        if (!strcmp(a, "--game") && v) { cfg.gamedir = v; i++; }
        else if (!strcmp(a, "--save") && v) { cfg.savedir = v; i++; }
        else if (!strcmp(a, "--headless")) headless = 1;
        else if (!strcmp(a, "--ticks") && v) { tick_limit = (uint32_t)strtoul(v, NULL, 10); i++; }
        else if (!strcmp(a, "--shot") && v) { shot_path = v; i++; }
        else if (!strcmp(a, "--frames") && v) { frames_dir = v; i++; }
        else if (!strcmp(a, "--log")) cfg.log_level = 1;
        else if (!strcmp(a, "--scale") && v) { scale = atoi(v); scale_given = 1; i++; }
        else if (!strcmp(a, "--program") && v) { program = v; i++; }
        else if (!strcmp(a, "--args") && v) { tail = v; i++; }
        else if (!strcmp(a, "--clock") && v) { clock = v; i++; }
        else if (!strcmp(a, "--nomouse")) cfg.mouse = 0;
        else if (!strcmp(a, "--setup")) setup = 1;
        else if (!strcmp(a, "--rules") && v) { rules_arg = v; i++; }
        else if (!strcmp(a, "--patch") && v) { patch_arg = v; i++; }
        else if (!strcmp(a, "--quicksave") && v) { quicksave_turn = atoi(v); i++; }
        else if (!strcmp(a, "--ega-planes")) ega_planes = 1;
        else if (!strcmp(a, "--sync-cost") && v) { cfg.sync_cost = (uint32_t)strtoul(v, NULL, 10); i++; }
        else if (!strcmp(a, "--events") && v) { load_events(v); i++; }
        else if (!strcmp(a, "--schedule") && v) { sched_path = v; headless = 1; i++; }
        else if (!strcmp(a, "--digests") && v) { digests_path = v; i++; }
        else if (!strcmp(a, "--stride") && v) { stride = atoi(v); i++; }
        else if (!strcmp(a, "--inspect-out") && v) {
            inspect_out = fopen(v, "w");
            if (!inspect_out) {
                fprintf(stderr, "eob: cannot write %s\n", v);
                return 2;
            }
            fprintf(inspect_out, "EOBINSPECT 1\n");
            pc_on_mark = inspect_mark;
            i++;
        }
#ifdef WITH_AUTOMAP
        else if (!strcmp(a, "--automap-test") && v) { automap_test = atoi(v); i++; }
        else if (!strcmp(a, "--automap-shot") && v) { automap_shot = v; atexit(automap_at_exit); i++; }
        else if (!strcmp(a, "--automap-reveal")) am_reveal_all(1);
        else if (!strcmp(a, "--automap-debug")) automap_debug = 1;
        else if (!strcmp(a, "--automap-dir") && v) { automap_dir = v; i++; }
        else if (!strcmp(a, "--automap-script") && v) {
            automap_script = v;
            if (!automap_shot)
                atexit(automap_at_exit);
            i++;
        }
        else if (!strcmp(a, "--automap-shots") && v) { automap_shots = v; i++; }
#endif
        else if (!strcmp(a, "--hashes") && v) {
            hashes_out = fopen(v, "w");
            if (!hashes_out) {
                fprintf(stderr, "eob: cannot write %s\n", v);
                return 2;
            }
            fprintf(hashes_out, "EOBHASHES 1\n");
            i++;
        }
        else {
            fprintf(stderr, "usage: %s [--game DIR] [--save DIR] [--headless] [--ticks N] [--shot FILE] [--log]\n"
                            "          [--scale N] [--program NAME.EXE] [--args TAIL] [--clock ISO] [--nomouse]\n"
                            "          [--setup] [--inspect-out FILE] [--automap-test N] [--automap-shot FILE]\n"
                            "          [--automap-reveal] [--automap-dir DIR] [--automap-debug]\n"
                            "          [--rules LIST --patch DIR] [--quicksave TURN] [--ega-planes]\n",
                    argv[0]);
            return 2;
        }
    }
    if (sscanf(clock, "%d-%d-%dT%d:%d:%d", &cfg.year, &cfg.month, &cfg.day, &cfg.hour, &cfg.minute,
               &cfg.second) != 6) {
        fprintf(stderr, "eob: bad --clock %s\n", clock);
        return 2;
    }
    /* eob.ini and the saves: beside the executable, or in the user's folder (src/frontend/settings.c) */
    snprintf(exe_dir, sizeof exe_dir, "%s", data_directory());
    if (!embedded)                      /* inside the AESOP host its inspector stays (src/inspect/dispatch.c) */
        insp_init(GAME_ID);
    cfg.mode = sched_path ? PC_REPLAY : headless ? PC_FREE : PC_INTERACTIVE;
    if (!find_game(&cfg))
        return 2;
    if (cfg.mode == PC_INTERACTIVE && !nevents && !gset.mouse)
        cfg.mouse = 0;                  /* the settings' mouse (eob.ini mouse=0) */
    pc_on_hook = on_hook;               /* the quick-save (docs/9c-phase8.md section 4.6) */
    ms_init(cfg.mode == PC_INTERACTIVE && !nevents && gset.max_stats);    /* new characters at their best */
    {                                   /* the manual's word; EOB_NO_COPY_PROTECTION=1|0 sets it for a check's run */
        const char *t = getenv("EOB_NO_COPY_PROTECTION");
        no_copy_protection = t && *t ? atoi(t) != 0 :
                             cfg.mode == PC_INTERACTIVE && !nevents && gset.no_copy_protection;
    }
    /* the EGA's reads of the screen: the card's when played (or --ega-planes: the checks against DOSBox-X), the
       plain bytes the oracle has in its scripted and checked runs (src/platform/pc/video.c) */
    pc_video.card_reads = ega_planes || (cfg.mode == PC_INTERACTIVE && !nevents);
    /* EOB1's game rules (docs/9c-phase8.md section 4.2): eob.ini's when played, --rules/--patch in the checks; the
       replays never take eob.ini's */
    if (!strcmp(GAME_ID, "eob1")) {
        const char *rl = rules_arg ? rules_arg : cfg.mode == PC_INTERACTIVE && !nevents ? gset.rules : "";
        const char *pd = patch_arg ? patch_arg : gset.patch;
        char pdir[1200], msg[1400];
        if (pd[0] && !(pd[0] == '/' || pd[0] == '\\' || pd[1] == ':'))
            snprintf(pdir, sizeof pdir, "%s/%s", exe_dir, pd);      /* relative: the executable's folder */
        else
            snprintf(pdir, sizeof pdir, "%s", pd);
        if (rl[0]) {
            rules_init(rl, cfg.gamedir, pdir, msg, sizeof msg);
            if (msg[0])
                fprintf(stderr, "eob: %s\n", msg);
            if (rules_active())
                pc_on_open = rules_open;
        }
    }
    if (!program) {
        program = "START.EXE";
        /* played in the window, EOB1 starts as START.EXE does after its questions (start.c: execl INTRO.EXE): the
           settings' graphics (0 CGA, 1 Tandy, 2 EGA, 3 MCGA/VGA: START's answer less one), AdLib or Sound Blaster,
           the mouse; --setup asks them */
        if (cfg.mode == PC_INTERACTIVE && !nevents && !setup && !strcmp(GAME_ID, "eob1")) {
            program = "INTRO.EXE";
            static char eob1_tail[16];  /* START's answers: the graphics, the sound (1 AdLib, 4 none), the mouse */
            char mode = !strcmp(gset.graphics, "cga") ? '0' : !strcmp(gset.graphics, "tandy") ? '1' :
                        !strcmp(gset.graphics, "ega") ? '2' : '3';
            snprintf(eob1_tail, sizeof eob1_tail, "%c %c %c homie", mode, strcmp(gset.sound, "off") ? '1' : '4',
                     cfg.mouse ? '1' : '0');
            tail = eob1_tail;
        }
        if (cfg.mode == PC_INTERACTIVE && !nevents && !setup && !strcmp(GAME_ID, "eob2"))
            default_prefs(&cfg);
        if (cfg.mode == PC_INTERACTIVE && !nevents)
            seed_levels_tmp(&cfg);
        if (cfg.mode == PC_INTERACTIVE && !nevents && !strcmp(GAME_ID, "eob1"))
            seed_eobdata_sav(&cfg);
    }
    pc_init(&cfg);
#ifdef WITH_AUTOMAP
    if (strcmp(GAME_ID, "eob3")) {      /* eob3pc runs CHGEN.EXE for the oracle check: no automap there */
        /* the sidecars beside the saves when played; in the checks only where --automap-dir says */
        am_init(GAME_ID, cfg.gamedir, cfg.mode == PC_INTERACTIVE && !nevents ? cfg.savedir : automap_dir);
        am_set_contrast(cfg.mode == PC_INTERACTIVE && !nevents && gset.high_contrast);
        automap_on = 1;
        pc_on_file = am_file_event;
        pc_on_replay_irq0 = automap_frame;      /* the check against the oracle has no retraces */
        am_set_debug(automap_debug);
    }
#endif
    if (sched_path && (!digests_path || !replay_open(sched_path, digests_path, stride)))
        return 2;
    pc_on_tick = on_tick;
#ifndef PORT_HEADLESS_ONLY
    if (!headless)
        sdl_init();
#else
    if (!headless) {
        fprintf(stderr, "eob: built without SDL: --headless only\n");
        return 2;
    }
#endif
    sha1_init(&opl_roll);
    vsync_front = pc_on_vsync;
    pc_on_vsync = on_vsync_record;
    opl_audio = pc_opl.on_write;
    pc_opl.on_write = opl_write_both;
    on_tick(0);
    snprintf(cur, sizeof cur, "%s", program);
    snprintf(cur_tail, sizeof cur_tail, "%s", tail);
    for (;;) {
        rc = run_program(cur, cur_tail);
        if (rc < 0 || !pc_next_program[0])
            break;
        snprintf(cur, sizeof cur, "%s", pc_next_program);
        snprintf(cur_tail, sizeof cur_tail, "%s", pc_next_tail);
    }
    if (sched_path) {
        fprintf(stderr, "eob: the program ended before the schedule\n");
        replay_end(pc_sync_count());
    }
    finish(rc < 0 ? 1 : rc);
    return 0;
}

/* the Westwood host of the one executable (src/frontend/eob.c): game eob1, eob2 or eob3 (CHGEN.EXE alone) */
int ww_main(const char *game, int argc, char **argv)
{
    game_id = game;
    return host_main(argc, argv);
}

/* program (CHGEN.EXE) of the game's files in gamedir, writing to savedir, in the caller's window and renderer:
   the PC is made, the program runs until it ends (or the window is closed: pc_embed_quit), the PC is shut down.
   The renderer's logical size and the cursor are the caller's to set again. */
int pc_embed_run(SDL_Window *w, SDL_Renderer *r, const char *gamedir, const char *savedir, const char *program)
{
    char *argv[8];
    int rc;
    game_id = "eob3";
    embedded = 1;
    argv[0] = (char *)GAME_ID;
    argv[1] = (char *)"--game";
    argv[2] = (char *)gamedir;
    argv[3] = (char *)"--save";
    argv[4] = (char *)savedir;
    argv[5] = (char *)"--program";
    argv[6] = (char *)program;
    argv[7] = NULL;
    embed_win = w;
    embed_ren = r;
    pc_embed_quit = 0;
    headless = 0;
    nevents = ev_pos = 0;
    /* a scripted run (tests): the program's input from an events file (tools/port/run.py's), its last screen */
    if (getenv("EOB3_CHGEN_EVENTS"))
        load_events(getenv("EOB3_CHGEN_EVENTS"));
    tick_limit = 0;                     /* the program ends by itself, as when played */
    shot_path = getenv("EOB3_CHGEN_SHOT");
    if (setjmp(embed_jmp) == 0)
        rc = host_main(7, argv);
    else
        rc = embed_rc;
    if (cur_lib) {                      /* left by a jump out of the program (the window closed) */
        pc_program_ended();
#ifdef _WIN32
        FreeLibrary(cur_lib);
#else
        dlclose(cur_lib);
#endif
        cur_lib = NULL;
    }
    if (tex)
        SDL_DestroyTexture(tex);
    tex = NULL;
    if (audio)
        SDL_DestroyAudioStream(audio);
    audio = NULL;
    pc_shutdown();
    embedded = 0;
    return rc;
}
