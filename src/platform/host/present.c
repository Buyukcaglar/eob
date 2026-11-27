/* SPDX-License-Identifier: GPL-3.0-or-later */
/* present.c: the game's picture in the window (present.h, docs/9c-phase8.md section 4.4). */
#include <string.h>
#include "present.h"

enum { FIT, INTEGER, ASPECT, FILL };
enum { SHARP, SMOOTH, SCANLINES };
static int mode = FIT, filter = SHARP, no_flash;
static uint32_t shown[256];
static int have_shown;

void present_set(const char *scale_mode, const char *f)
{
    mode = !scale_mode ? FIT : !strcmp(scale_mode, "integer") ? INTEGER : !strcmp(scale_mode, "aspect") ? ASPECT :
           !strcmp(scale_mode, "fill") ? FILL : FIT;
    filter = !f ? SHARP : !strcmp(f, "smooth") ? SMOOTH : !strcmp(f, "scanlines") ? SCANLINES : SHARP;
}

void present_set_flash(int on)
{
    no_flash = on;
    have_shown = 0;
}

/* each channel may rise by at most 24 a frame (a fade's step is smaller; a flash's jump is much larger) and falls
   freely */
void present_palette(uint32_t pal[256])
{
    int i, k;
    if (!no_flash)
        return;
    if (have_shown)
        for (i = 0; i < 256; i++) {
            uint32_t out = 0xFF000000u;
            for (k = 0; k < 24; k += 8) {
                int want = (int)(pal[i] >> k & 0xFF), was = (int)(shown[i] >> k & 0xFF);
                out |= (uint32_t)(want > was + 24 ? was + 24 : want) << k;
            }
            pal[i] = out;
        }
    memcpy(shown, pal, sizeof shown);
    have_shown = 1;
}

int present_height(int gh)
{
    return mode == ASPECT ? gh * 6 / 5 : gh;
}

void present_layout(SDL_Renderer *ren, SDL_Texture *tex, int gw, int gh, int lw, SDL_FRect *dst)
{
    int h = present_height(gh);
    SDL_RendererLogicalPresentation p = mode == INTEGER ? SDL_LOGICAL_PRESENTATION_INTEGER_SCALE :
                                        mode == FILL ? SDL_LOGICAL_PRESENTATION_STRETCH :
                                        SDL_LOGICAL_PRESENTATION_LETTERBOX;
    SDL_SetRenderLogicalPresentation(ren, gw + lw, h, p);
    SDL_SetTextureScaleMode(tex, filter == SMOOTH ? SDL_SCALEMODE_LINEAR : SDL_SCALEMODE_NEAREST);
    dst->x = 0;
    dst->y = 0;
    dst->w = (float)gw;
    dst->h = (float)h;
}

void present_picture(SDL_Renderer *ren, SDL_Texture *tex, const SDL_FRect *dst, int gh)
{
    SDL_RenderTexture(ren, tex, NULL, dst);
    if (filter == SCANLINES) {
        float line = dst->h / (float)gh;
        int y;
        SDL_SetRenderDrawBlendMode(ren, SDL_BLENDMODE_BLEND);
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 96);
        for (y = 0; y < gh; y++) {
            SDL_FRect r = {dst->x, dst->y + (y + 0.5f) * line, dst->w, line * 0.5f};
            SDL_RenderFillRect(ren, &r);
        }
        SDL_SetRenderDrawBlendMode(ren, SDL_BLENDMODE_NONE);
        SDL_SetRenderDrawColor(ren, 0, 0, 0, 255);
    }
}

void present_mouse(SDL_Renderer *ren, float wx, float wy, int gw, int gh, int *x, int *y)
{
    float lx, ly;
    SDL_RenderCoordinatesFromWindow(ren, wx, wy, &lx, &ly);
    ly = ly * (float)gh / (float)present_height(gh);
    *x = (int)lx;
    *y = (int)ly;
    *x = *x < 0 ? 0 : *x > gw - 1 ? gw - 1 : *x;
    *y = *y < 0 ? 0 : *y > gh - 1 ? gh - 1 : *y;
}
