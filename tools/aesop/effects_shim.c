/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The native side of tools/aesop/effectstest.py: the VM's natives in a DLL, on windows the test sets up. */
#include "aesop.h"
#include "graphics.h"
#include "eob3.h"

#include <stdio.h>
#include <string.h>

#ifdef _WIN32
#define EXPORT __declspec(dllexport)
#else
#define EXPORT __attribute__((visibility("default")))
#endif

extern uint32_t (*bios_tick)(void);
static uint32_t seed;
static uint32_t tick(void) { return seed; }
static int registered;

EXPORT void t_reset(uint32_t rnd_seed, void (*vblank)(void))
{
    if (!registered) {
        natives_generic_register();
        eob3_natives_register();
        registered = 1;
    }
    memset(gfx_windows, 0, sizeof gfx_windows);    /* the test owns the buffers: graphics' reset must not free them */
    aesop_reset();
    seed = rnd_seed;
    bios_tick = tick;
    gfx_active = 1;
    vfx_driver.wait_vblank = vblank;
}

/* window i (with its full pane i): buf is w*h bytes, the window spans (x0,y0)-(x1,y1) */
EXPORT void t_window(int i, uint8_t *buf, int32_t x0, int32_t y0, int32_t x1, int32_t y1)
{
    gfx_windows[i].buffer = buf;
    gfx_windows[i].x0 = x0; gfx_windows[i].y0 = y0; gfx_windows[i].x1 = x1; gfx_windows[i].y1 = y1;
    gfx_panes[i].window = &gfx_windows[i];
    gfx_panes[i].x0 = x0; gfx_panes[i].y0 = y0; gfx_panes[i].x1 = x1; gfx_panes[i].y1 = y1;
}

/* bytes into the arena; their address */
EXPORT uint32_t t_data(const uint8_t *p, uint32_t n)
{
    VA v = vm_alloc(n);
    memcpy(vm_ptr(v, n), p, n);
    return v;
}

EXPORT uint32_t t_call(const char *name, int32_t argc, const uint32_t *args)
{
    NativeFn f = native_find(name);
    return f ? f(argc, args) : 0xDEADBEEFu;
}

EXPORT int t_rand(void) { return aesop_rand(); }

EXPORT void t_root(const char *dir)
{
    snprintf(aesop_file_root, sizeof aesop_file_root, "%s", dir);
}

EXPORT void *t_ptr(uint32_t va) { return vm_ptr(va, 1); }
