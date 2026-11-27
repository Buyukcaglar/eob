/* SPDX-License-Identifier: GPL-3.0-or-later */
/* am_sdl.c: the automap in an SDL3 window (am_sdl.h), shared by the hosts eob1/eob2 (src/platform/host/main.c) and
   eob3 (eob3_main.c): the full-screen map while the game is paused, and the side panel beside the game's picture. */
#include <SDL3/SDL.h>
#include "am_sdl.h"
#include "automap.h"

int am_sdl_key(const SDL_KeyboardEvent *k, int *mods)
{
    SDL_Keycode c = k->key;
    *mods = (k->mod & SDL_KMOD_SHIFT ? AMM_SHIFT : 0) | (k->mod & SDL_KMOD_CTRL ? AMM_CTRL : 0);
    switch (c) {
    case SDLK_TAB: return AMK_TAB;
    case SDLK_ESCAPE: return AMK_ESC;
    case SDLK_RETURN: case SDLK_KP_ENTER: return AMK_ENTER;
    case SDLK_BACKSPACE: return AMK_BACKSPACE;
    case SDLK_LEFT: return AMK_LEFT;
    case SDLK_RIGHT: return AMK_RIGHT;
    case SDLK_UP: return AMK_UP;
    case SDLK_DOWN: return AMK_DOWN;
    case SDLK_PAGEUP: return AMK_PGUP;
    case SDLK_PAGEDOWN: return AMK_PGDN;
    case SDLK_HOME: return AMK_HOME;
    case SDLK_F1: return AMK_F1;
    case SDLK_F2: return AMK_F2;
    default: return c >= 32 && c < 127 ? (int)c : 0;
    }
}

uint64_t am_sdl_screen(SDL_Renderer *ren, void (*key_up)(SDL_Scancode sc), void (*on_quit)(void), int gw, int gh)
{
    uint64_t t0 = SDL_GetTicksNS();
    SDL_Texture *mt = NULL;
    int mw = 0, mh = 0;
    SDL_SetRenderLogicalPresentation(ren, 0, 0, SDL_LOGICAL_PRESENTATION_DISABLED);
    SDL_ShowCursor();
    while (am_is_open()) {
        SDL_Event e;
        int w, h, pitch;
        void *pixels;
        while (SDL_PollEvent(&e)) {
            if (e.type == SDL_EVENT_QUIT) {
                if (mt)
                    SDL_DestroyTexture(mt);
                on_quit();
                return SDL_GetTicksNS() - t0;
            } else if ((e.type == SDL_EVENT_KEY_DOWN || e.type == SDL_EVENT_KEY_UP) &&
                       (e.key.mod & SDL_KMOD_ALT) &&
                       (e.key.scancode == SDL_SCANCODE_RETURN || e.key.scancode == SDL_SCANCODE_KP_ENTER)) {
                /* Alt+Enter: full screen and back, as in the game (src/platform/host/winstate.c) */
                SDL_Window *w = SDL_GetRenderWindow(ren);
                if (w && e.type == SDL_EVENT_KEY_DOWN && !e.key.repeat)
                    SDL_SetWindowFullscreen(w, !(SDL_GetWindowFlags(w) & SDL_WINDOW_FULLSCREEN));
            } else if (e.type == SDL_EVENT_KEY_DOWN) {
                int mods, k = am_sdl_key(&e.key, &mods);
                if (k && !(k == AMK_TAB && e.key.repeat))
                    am_key(k, mods);
            } else if (e.type == SDL_EVENT_KEY_UP) {
                if (e.key.scancode != SDL_SCANCODE_TAB && key_up)
                    key_up(e.key.scancode);
            } else if (e.type == SDL_EVENT_MOUSE_MOTION || e.type == SDL_EVENT_MOUSE_BUTTON_DOWN ||
                       e.type == SDL_EVENT_MOUSE_BUTTON_UP || e.type == SDL_EVENT_MOUSE_WHEEL) {
                float fx, fy, lx, ly;
                SDL_MouseButtonFlags b = SDL_GetMouseState(&fx, &fy);
                SDL_RenderCoordinatesFromWindow(ren, fx, fy, &lx, &ly);
                am_mouse((int)lx, (int)ly, (b & SDL_BUTTON_LMASK ? 1 : 0) | (b & SDL_BUTTON_RMASK ? 2 : 0),
                         e.type == SDL_EVENT_MOUSE_WHEEL ? (e.wheel.y > 0 ? 1 : e.wheel.y < 0 ? -1 : 0) : 0);
            }
        }
        if (!am_is_open())
            break;
        SDL_GetCurrentRenderOutputSize(ren, &w, &h);
        if (w < 64 || h < 64) {
            SDL_Delay(15);
            continue;
        }
        if (w != mw || h != mh) {
            if (mt)
                SDL_DestroyTexture(mt);
            mt = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, w, h);
            mw = w;
            mh = h;
        }
        if (mt && SDL_LockTexture(mt, NULL, &pixels, &pitch)) {
            AmFrame f;
            f.px = (uint32_t *)pixels;
            f.w = w;
            f.h = h;
            f.pitch = pitch / 4;
            am_draw(&f);
            SDL_UnlockTexture(mt);
        }
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
        SDL_RenderClear(ren);
        if (mt)
            SDL_RenderTexture(ren, mt, NULL, NULL);
        SDL_RenderPresent(ren);
        SDL_Delay(15);
    }
    if (mt)
        SDL_DestroyTexture(mt);
    SDL_HideCursor();
    SDL_SetRenderLogicalPresentation(ren, gw, gh, SDL_LOGICAL_PRESENTATION_LETTERBOX);
    return SDL_GetTicksNS() - t0;
}

int am_sdl_panel_width(SDL_Renderer *ren, int gw, int gh)
{
    int w, h, lw;
    if (!am_has_map() || !SDL_GetCurrentRenderOutputSize(ren, &w, &h) || h <= 0)
        return 0;
    lw = (int)((long)w * gh / h) - gw;
    return lw >= gh / 3 ? lw : 0;
}

void am_sdl_draw_panel(SDL_Renderer *ren, int gw, int gh, int lw)
{
    static SDL_Texture *tex;
    static int tw, th;
    int w, h, pw, pitch;
    void *pixels;
    SDL_FRect dst;
    SDL_GetCurrentRenderOutputSize(ren, &w, &h);
    pw = (int)((long)w * lw / (gw + lw));
    if (pw < 16 || h < 16)
        return;
    if (pw != tw || h != th) {
        if (tex)
            SDL_DestroyTexture(tex);
        tex = SDL_CreateTexture(ren, SDL_PIXELFORMAT_ARGB8888, SDL_TEXTUREACCESS_STREAMING, pw, h);
        tw = pw;
        th = h;
    }
    if (!tex || !SDL_LockTexture(tex, NULL, &pixels, &pitch))
        return;
    {
        AmFrame f;
        f.px = (uint32_t *)pixels;
        f.w = pw;
        f.h = h;
        f.pitch = pitch / 4;
        am_draw_panel(&f);
    }
    SDL_UnlockTexture(tex);
    dst.x = (float)gw;
    dst.y = 0;
    dst.w = (float)lw;
    dst.h = (float)gh;
    SDL_RenderTexture(ren, tex, NULL, &dst);
}
