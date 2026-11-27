/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The mouse pointer (the runtime's MOUSE module and the pointer natives of INTRFACE, docs/99-phase5.md §4.5),
   re-implemented from the runtime's observed behaviour (docs/10-aesop.md §1.1). As in the original the pointer is
   drawn into the screen: the screen area under it is saved and put back when it moves or hides, and a window
   refreshed to the screen gets the pointer composited in. */
#include "aesop.h"
#include "graphics.h"

#include <stdlib.h>
#include <string.h>

extern int wait_ptr_state;                    /* event.c: the heartbeat stops while the wait pointer shows */

int mouse_visible = -1;
static struct {
    int active, lock, hold, notdrawn, callbacks;
    int32_t hw_x, hw_y;                       /* the pointer device's position */
    int32_t cx, cy;                           /* the position the pointer is drawn at */
    VA table;                                 /* the shape table (its data in the arena), 0: none */
    int32_t number, w, h, size, minx, miny, nhx, nhy, maxx, maxy;
    int32_t rect[4], excl[4];                 /* the drawn pointer's screen rectangle; the area it must avoid */
    VWindow save, comp;                       /* the screen under the pointer; the pointer composited on it */
    VPane comp_pane;
} M;

/* INTRFACE's pointer */
static struct {
    int interface_active;
    uint32_t cur_table, pointer_set_entry;
    int32_t cur_number, cur_hx, cur_hy, save_number, save_hx, save_hy, wait_number, wait_hx, wait_hy;
    int32_t pointer_num, pointer_scale, pointer_fade_table, pointer_fade_level;
    int ptr_valid, wait_ptr_valid;
} I;

static const uint8_t *table_bytes(void)
{
    return (const uint8_t *)vm_ptr(M.table, 8);
}

static int shape_in_area(const int32_t *area)
{
    if (M.notdrawn || mouse_visible < 0)
        return 0;
    return M.rect[0] <= area[2] && M.rect[2] >= area[0] && M.rect[3] >= area[1] && M.rect[1] <= area[3];
}

static void mouse_draw(void)
{
    int32_t x0, y0;
    if (!M.active || !M.table)
        return;
    M.lock++;
    x0 = M.cx + M.minx + M.nhx;
    y0 = M.cy + M.miny + M.nhy;
    M.rect[0] = x0;
    M.rect[1] = y0;
    M.rect[2] = x0 + M.w - 1;
    M.rect[3] = y0 + M.h - 1;
    if (M.rect[0] > M.maxx || M.rect[1] > M.maxy || M.rect[2] < 0 || M.rect[3] < 0) {
        M.notdrawn = 1;
        M.lock--;
        return;
    }
    if (M.rect[0] < 0) M.rect[0] = 0;
    if (M.rect[1] < 0) M.rect[1] = 0;
    if (M.rect[2] > M.maxx) M.rect[2] = M.maxx;
    if (M.rect[3] > M.maxy) M.rect[3] = M.maxy;
    if (M.excl[0] != -1 && shape_in_area(M.excl)) {
        M.notdrawn = 1;
        M.lock--;
        return;
    }
    M.notdrawn = 0;
    M.save.x1 = M.comp.x1 = M.comp_pane.x1 = M.rect[2] - M.rect[0];
    M.save.y1 = M.comp.y1 = M.comp_pane.y1 = M.rect[3] - M.rect[1];
    gfx_window_read(&M.save, M.rect[0], M.rect[1], M.rect[2], M.rect[3]);
    memmove(M.comp.buffer, M.save.buffer, (size_t)M.size);
    vfx_shape_draw(&M.comp_pane, table_bytes(), M.number, x0 < 0 ? M.cx + M.nhx : -M.minx,
                   y0 < 0 ? M.cy + M.nhy : -M.miny);
    gfx_window_refresh(&M.comp, M.rect[0], M.rect[1], M.rect[2], M.rect[3]);
    M.lock--;
}

static void mouse_restore_area(void)
{
    if (!M.active)
        return;
    M.lock++;
    if (!M.notdrawn && M.save.buffer)
        gfx_window_refresh(&M.save, M.rect[0], M.rect[1], M.rect[2], M.rect[3]);
    M.lock--;
}

void mouse_show(void)
{
    M.lock++;
    if (mouse_visible && ++mouse_visible == 0)
        mouse_draw();
    M.lock--;
}

void mouse_hide(void)
{
    M.lock++;
    if (mouse_visible == 0)
        mouse_restore_area();
    mouse_visible--;
    M.lock--;
}

/* the pointer's position is read, the move reported to INTRFACE and the pointer redrawn (the original does this
   from its 60 Hz timer and after every refresh) */
static void mouse_serve(void)
{
    if (M.lock > 0)
        return;
    M.lock++;
    if (M.hold <= 0 && (M.hw_x != M.cx || M.hw_y != M.cy)) {
        M.cx = M.hw_x;
        M.cy = M.hw_y;
        if (M.callbacks)
            input_mouse_move(M.cx, M.cy);
        if (mouse_visible >= 0) {
            mouse_restore_area();
            mouse_draw();
        }
    }
    M.lock--;
}

void mouse_hw_move(int32_t x, int32_t y)
{
    M.hw_x = x;
    M.hw_y = y;
    if (M.active && M.callbacks)
        mouse_serve();
    else
        input_mouse_move(x, y);
}

void mouse_hw_position(int32_t *x, int32_t *y)
{
    *x = M.hw_x;
    *y = M.hw_y;
}

static void mouse_set_pointer(VA table, int32_t number, int32_t hx, int32_t hy)
{
    uint32_t res, mxy;
    if (table == M.table && number == M.number)
        return;
    M.lock += 2;
    if (mouse_visible == 0)
        mouse_restore_area();
    mouse_visible--;
    M.lock--;
    M.table = table;
    M.number = number;
    res = vfx_shape_resolution(table_bytes(), number);
    mxy = vfx_shape_minxy(table_bytes(), number);
    M.w = (int32_t)res >> 16;
    M.h = (int32_t)(res & 0xFFFF);
    M.size = M.w * M.h;
    M.minx = (int16_t)(mxy >> 16);
    M.miny = (int16_t)mxy;
    M.nhx = -hx;
    M.nhy = -hy;
    free(M.comp.buffer);
    free(M.save.buffer);
    M.save.buffer = (uint8_t *)calloc((size_t)(M.size > 0 ? M.size : 1), 1);
    M.comp.buffer = (uint8_t *)calloc((size_t)(M.size > 0 ? M.size : 1), 1);
    M.lock++;
    if (mouse_visible && ++mouse_visible == 0)
        mouse_draw();
    M.lock -= 2;
}

/* MOUSE's pane refresh: src copied to dst; where dst holds the pointer, src's pixels there are kept aside, the
   pointer drawn over them (placed by dst's corner), copied, and src restored */
void mouse_pane_refresh(const VPane *src, const VPane *dst)
{
    if (!src->window || !dst->window)
        return;
    if (mouse_visible < 0) {
        vfx_pane_copy(src, 0, 0, dst, 0, 0, VFX_NO_COLOR);
        return;
    }
    M.hold++;
    if (M.rect[0] > dst->x1 || M.rect[2] < dst->x0 || M.rect[3] < dst->y0 || M.rect[1] > dst->y1 || !M.table) {
        M.excl[0] = dst->x0; M.excl[1] = dst->y0; M.excl[2] = dst->x1; M.excl[3] = dst->y1;
        M.hold--;
        vfx_pane_copy(src, 0, 0, dst, 0, 0, VFX_NO_COLOR);
        M.excl[0] = M.excl[1] = M.excl[2] = M.excl[3] = -1;
    } else {
        VPane t, s;
        t.window = src->window;
        t.x0 = dst->x0 > M.rect[0] ? dst->x0 : M.rect[0];
        t.y0 = dst->y0 > M.rect[1] ? dst->y0 : M.rect[1];
        t.x1 = dst->x1 < M.rect[2] ? dst->x1 : M.rect[2];
        t.y1 = dst->y1 < M.rect[3] ? dst->y1 : M.rect[3];
        s.window = &M.save;
        s.x0 = M.rect[0] < dst->x0 ? dst->x0 - M.rect[0] : 0;
        s.y0 = M.rect[1] < dst->y0 ? dst->y0 - M.rect[1] : 0;
        s.x1 = (M.rect[2] - M.rect[0]) - (M.rect[2] > dst->x1 ? M.rect[2] - dst->x1 : 0);
        s.y1 = (M.rect[3] - M.rect[1]) - (M.rect[3] > dst->y1 ? M.rect[3] - dst->y1 : 0);
        vfx_pane_copy(&t, 0, 0, &s, 0, 0, VFX_NO_COLOR);
        vfx_shape_draw(&t, table_bytes(), M.number, M.cx + M.minx < dst->x0 ? M.cx - dst->x0 : -M.minx,
                       M.cy + M.miny < dst->y0 ? M.cy - dst->y0 : -M.miny);
        vfx_pane_copy(src, 0, 0, dst, 0, 0, VFX_NO_COLOR);
        vfx_pane_copy(&s, 0, 0, &t, 0, 0, VFX_NO_COLOR);
        M.hold--;
    }
    mouse_serve();
}

/* ---- INTRFACE ----------------------------------------------------------------------------------------------- */
static void mouse_reset(void)
{
    free(M.save.buffer);
    free(M.comp.buffer);
    memset(&M, 0, sizeof M);
    memset(&I, 0, sizeof I);
    mouse_visible = -1;
    M.hw_x = GFX_W / 2;
    M.hw_y = GFX_H / 2;
}

/* init_interface: the mouse driver centers the pointer (hidden) */
static uint32_t n_init_interface(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    M.maxx = GFX_W - 1;
    M.maxy = GFX_H - 1;
    M.hw_x = GFX_W / 2;
    M.hw_y = GFX_H / 2;
    free(M.save.buffer);
    free(M.comp.buffer);
    M.save.buffer = M.comp.buffer = NULL;
    M.save.x0 = M.save.y0 = M.comp.x0 = M.comp.y0 = 0;
    M.comp_pane.window = &M.comp;
    M.comp_pane.x0 = M.comp_pane.y0 = 0;
    M.lock = M.hold = M.notdrawn = M.callbacks = 0;
    M.table = 0;
    M.number = 0;
    mouse_visible = -1;
    M.excl[0] = M.excl[1] = M.excl[2] = M.excl[3] = -1;
    M.cx = M.cy = -1;
    mouse_serve();
    M.active = 1;
    M.callbacks = 1;
    heartbeat = 0;
    point_x = M.hw_x;
    point_y = M.hw_y;
    I.pointer_set_entry = 0xFFFFFFFFu;
    I.ptr_valid = I.wait_ptr_valid = 0;
    wait_ptr_state = 0;
    I.interface_active = 1;
    return 0;
}

static uint32_t n_shutdown_interface(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (I.interface_active) {
        I.interface_active = 0;
        mouse_hide();
        M.active = 0;
        M.callbacks = 0;
    }
    return 0;
}

static void set_mouse_pointer(int32_t argc, uint32_t table, int32_t number, int32_t hx, int32_t hy, int32_t scale,
                              int32_t fade_table, int32_t fade_level)
{
    HRES h;
    if (wait_ptr_state && argc) {
        I.save_number = number;
        I.save_hx = hx;
        I.save_hy = hy;
        return;
    }
    I.cur_table = table;
    I.cur_number = number;
    I.cur_hx = hx;
    I.cur_hy = hy;
    if (table == I.pointer_set_entry && number == I.pointer_num && scale == I.pointer_scale &&
        fade_table == I.pointer_fade_table && fade_level == I.pointer_fade_level)
        return;
    I.pointer_set_entry = table;
    I.pointer_scale = scale;
    I.pointer_fade_table = fade_table;
    I.pointer_fade_level = fade_level;
    I.ptr_valid = 1;
    I.pointer_num = number;
    h = res_handle(table);
    if (!h)
        aesop_fatal("set_mouse_pointer: resource %u not found", table);
    mouse_set_pointer(h_addr(h), number, hx, hy);
}

static uint32_t n_set_mouse_pointer(int32_t argc, const uint32_t *a)
{
    set_mouse_pointer(argc, a[0], (int32_t)a[1], (int32_t)a[2], (int32_t)a[3], (int32_t)a[4], (int32_t)a[5],
                      (int32_t)a[6]);
    return 0;
}

static uint32_t n_set_wait_pointer(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if ((int32_t)a[0] == -1)
        I.wait_ptr_valid = 0;
    else {
        I.wait_number = (int32_t)a[0];
        I.wait_hx = (int32_t)a[1];
        I.wait_hy = (int32_t)a[2];
        I.wait_ptr_valid = 1;
    }
    return 0;
}

static uint32_t n_standby_cursor(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (I.wait_ptr_valid && I.ptr_valid && ++wait_ptr_state == 1) {
        I.save_number = I.cur_number;
        I.save_hx = I.cur_hx;
        I.save_hy = I.cur_hy;
        set_mouse_pointer(0, I.cur_table, I.wait_number, I.wait_hx, I.wait_hy, I.pointer_scale,
                          I.pointer_fade_table, I.pointer_fade_level);
    }
    return 0;
}

static uint32_t n_resume_cursor(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    if (I.wait_ptr_valid && I.ptr_valid && --wait_ptr_state == 0)
        set_mouse_pointer(0, I.cur_table, I.save_number, I.save_hx, I.save_hy, I.pointer_scale,
                          I.pointer_fade_table, I.pointer_fade_level);
    return 0;
}

static uint32_t n_lock_mouse(int32_t argc, const uint32_t *a) { (void)argc; (void)a; M.lock++; return 0; }
static uint32_t n_unlock_mouse(int32_t argc, const uint32_t *a) { (void)argc; (void)a; M.lock--; return 0; }
static uint32_t n_show_mouse(int32_t argc, const uint32_t *a) { (void)argc; (void)a; mouse_show(); return 0; }
static uint32_t n_hide_mouse(int32_t argc, const uint32_t *a) { (void)argc; (void)a; mouse_hide(); return 0; }

void mouse_register(void)
{
    aesop_on_reset(mouse_reset);
    native_register("init_interface", n_init_interface);
    native_register("shutdown_interface", n_shutdown_interface);
    native_register("set_mouse_pointer", n_set_mouse_pointer);
    native_register("set_wait_pointer", n_set_wait_pointer);
    native_register("standby_cursor", n_standby_cursor);
    native_register("resume_cursor", n_resume_cursor);
    native_register("lock_mouse", n_lock_mouse);
    native_register("unlock_mouse", n_unlock_mouse);
    native_register("show_mouse", n_show_mouse);
    native_register("hide_mouse", n_hide_mouse);
}
