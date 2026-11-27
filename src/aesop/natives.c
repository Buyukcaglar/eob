/* SPDX-License-Identifier: GPL-3.0-or-later */
/* The natives' table (CRFD vector offset = 4 * index, docs/data/eob3_crfd_native_functions.tsv) and the generic
   natives of the runtime: strings, numbers and memory (RTCODE), objects (RTOBJECT). The events' are in event.c. */
#include "aesop.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

const char *const native_names[NUM_NATIVES] = {
    "load_string", "load_resource", "copy_string", "string_force_lower", "string_force_upper", "string_len",
    "string_compare", "strval", "envval", "beep", "pokemem", "peekmem", "rnd", "dice", "absv", "minv", "maxv",
    "diagnose", "heapfree", "notify", "cancel", "drain_event_queue", "post_event", "send_event", "peek_event",
    "dispatch_event", "flush_event_queue", "flush_input_events", "init_interface", "shutdown_interface",
    "set_mouse_pointer", "set_wait_pointer", "standby_cursor", "resume_cursor", "show_mouse", "hide_mouse",
    "mouse_XY", "mouse_in_window", "lock_mouse", "unlock_mouse", "getkey", "init_graphics", "draw_dot", "draw_line",
    "line_to", "draw_rectangle", "fill_rectangle", "hash_rectangle", "get_bitmap_height", "draw_bitmap",
    "visible_bitmap_rect", "set_palette", "refresh_window", "wipe_window", "shutdown_graphics",
    "wait_vertical_retrace", "read_palette", "write_palette", "pixel_fade", "color_fade", "light_fade",
    "assign_window", "assign_subwindow", "release_window", "get_x1", "get_x2", "get_y1", "get_y2", "set_x1", "set_x2",
    "set_y1", "set_y2", "text_window", "text_style", "text_xy", "text_color", "text_refresh_window", "get_text_x",
    "get_text_y", "home", "print", "sprint", "dprint", "aprint", "crout", "char_width", "font_height",
    "solid_bar_graph", "init_sound", "shutdown_sound", "load_sound_block", "sound_effect", "play_sequence",
    "load_music", "unload_music", "set_sound_status", "create_object", "create_program", "destroy_object",
    "flush_cache", "thrash_cache", "step_X", "step_Y", "step_FDIR", "step_square_X", "step_square_Y", "step_region",
    "distance", "seek_direction", "spell_request", "spell_list", "magic_field", "do_dots", "do_ice",
    "read_save_directory", "savegame_title", "write_save_directory", "save_game", "suspend_game", "resume_items",
    "resume_level", "change_level", "restore_items", "restore_level_objects", "read_initial_items",
    "write_initial_tempfiles", "create_initial_binary_files", "launch", "open_transfer_file", "close_transfer_file",
    "player_attrib", "item_attrib", "arrow_count",
};

void (*release_owned_windows)(int32_t index);

/* ---- the C library's random numbers (Watcom: a 32-bit LCG, 15-bit results) -------------------------------- */
static uint32_t rand_state = 1;
static int rnd_seeded;
uint32_t (*bios_tick)(void);                   /* the BIOS tick count's low word seeds rnd at its first call */

int aesop_rand(void)
{
    rand_state = rand_state * 0x41C64E6Du + 0x3039u;
    return (int)((rand_state >> 16) & 0x7FFF);
}

uint32_t aesop_rnd(uint32_t low, uint32_t high)
{
    uint32_t span = high - low + 1;
    if (!rnd_seeded) {
        rnd_seeded = 1;
        rand_state = bios_tick ? bios_tick() & 0xFFFF : 0;
    }
    {
        uint32_t r = (uint32_t)aesop_rand();
        if (!span)
            aesop_fatal("rnd(%u,%u): division by zero", low, high);
        return low + r % span;
    }
}

/* ---- RTCODE ----------------------------------------------------------------------------------------------- */
static uint32_t n_load_string(int32_t argc, const uint32_t *a)
{
    HRES h = res_handle(a[1]);
    uint32_t size = 0;
    (void)argc;
    if (!h || (size = h_size(h)) < 2 || rd8(h_addr(h)) != 'S' || rd8(h_addr(h) + 1) != ':')
        aesop_fatal("string resource required by load_string() (%u)", a[1]);
    memmove(vm_ptr(a[0], size - 2), vm_ptr(h_addr(h) + 2, size - 2), size - 2);
    return 0;
}

static uint32_t n_load_resource(int32_t argc, const uint32_t *a)
{
    HRES h = res_handle(a[1]);
    (void)argc;
    if (!h)
        aesop_fatal("load_resource: resource %u not found", a[1]);
    memmove(vm_ptr(a[0], h_size(h)), vm_ptr(h_addr(h), h_size(h)), h_size(h));
    return 0;
}

static uint32_t n_copy_string(int32_t argc, const uint32_t *a)
{
    const char *s = vm_str(a[0]);
    size_t n = strlen(s) + 1;
    (void)argc;
    memmove(vm_ptr(a[1], (uint32_t)n), s, n);
    return 0;
}

static uint32_t n_string_force_lower(int32_t argc, const uint32_t *a)
{
    char *s = vm_str(a[0]);
    (void)argc;
    for (; *s; s++)
        *s = (char)tolower((unsigned char)*s);
    return 0;
}

static uint32_t n_string_force_upper(int32_t argc, const uint32_t *a)
{
    char *s = vm_str(a[0]);
    (void)argc;
    for (; *s; s++)
        *s = (char)toupper((unsigned char)*s);
    return 0;
}

static uint32_t n_string_len(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)strlen(vm_str(a[0]));
}

static uint32_t n_string_compare(int32_t argc, const uint32_t *a)
{
    const unsigned char *x = (const unsigned char *)vm_str(a[0]), *y = (const unsigned char *)vm_str(a[1]);
    (void)argc;
    for (;; x++, y++) {
        int c = tolower(*x), d = tolower(*y);
        if (c != d || !c)
            return (uint32_t)(c - d);
    }
}

static uint32_t n_strval(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return a[0] ? (uint32_t)ascnum(vm_str(a[0])) : 0xFFFFFFFFu;
}

const char *(*aesop_getenv)(const char *name);   /* the game's environment (none by default) */

static uint32_t n_envval(int32_t argc, const uint32_t *a)
{
    const char *v = aesop_getenv ? aesop_getenv(vm_str(a[0])) : NULL;
    (void)argc;
    return v ? (uint32_t)ascnum(v) : 0xFFFFFFFFu;
}

static uint32_t n_beep(int32_t argc, const uint32_t *a) { (void)argc; (void)a; return 0; }

/* The first 1.5 KB of the PC's memory as the game sees it through peekmem/pokemem: the bootstrap keeps a marker
   in the intra-application area at 0:04F0 across the launch of a helper. The host may read (or fill) it. */
uint8_t aesop_lowmem[0x600];

static uint32_t n_pokemem(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (a[0] + 4 <= sizeof aesop_lowmem)
        memcpy(aesop_lowmem + a[0], &a[1], 4);
    else
        wr32(a[0], a[1]);
    return 0;
}

static uint32_t n_peekmem(int32_t argc, const uint32_t *a)
{
    uint32_t v;
    (void)argc;
    if (a[0] + 4 <= sizeof aesop_lowmem) {
        memcpy(&v, aesop_lowmem + a[0], 4);
        return v;
    }
    return rd32(a[0]);
}

static uint32_t n_rnd(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return aesop_rnd(a[0], a[1]);
}

static uint32_t n_dice(int32_t argc, const uint32_t *a)
{
    uint32_t n, total = a[2];
    (void)argc;
    for (n = 0; n < a[0]; n++)
        total += aesop_rnd(1, a[1]);
    return total;
}

static uint32_t n_absv(int32_t argc, const uint32_t *a) { (void)argc; return (int32_t)a[0] < 0 ? 0u - a[0] : a[0]; }
static uint32_t n_minv(int32_t argc, const uint32_t *a) { (void)argc; return (int32_t)a[0] < (int32_t)a[1] ? a[0] : a[1]; }
static uint32_t n_maxv(int32_t argc, const uint32_t *a) { (void)argc; return (int32_t)a[0] > (int32_t)a[1] ? a[0] : a[1]; }

static uint32_t n_diagnose(int32_t argc, const uint32_t *a)
{
    (void)argc;
    if (a[0] == 1)
        fprintf(stderr, "%X ", a[1]);
    return 0;
}

uint32_t (*heap_free_bytes)(void);              /* the check answers heapfree from the oracle's record */

static uint32_t n_heapfree(int32_t argc, const uint32_t *a)
{
    (void)argc; (void)a;
    return heap_free_bytes ? heap_free_bytes() : 600000;
}

/* ---- RTOBJECT --------------------------------------------------------------------------------------------- */
static uint32_t n_create_object(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)obj_create(a[0], -1, 0);
}

static uint32_t n_create_program(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return (uint32_t)obj_create(a[1], (int32_t)a[0], 1);
}

static uint32_t n_destroy_object(int32_t argc, const uint32_t *a)
{
    (void)argc;
    return obj_destroy((int32_t)a[0]);
}

static uint32_t n_flush_cache(int32_t argc, const uint32_t *a) { (void)argc; (void)a; return 1; }
static uint32_t n_thrash_cache(int32_t argc, const uint32_t *a) { (void)argc; (void)a; return 0; }

void events_register(void);
void graphics_register(void);
void mouse_register(void);
void sound_register(void);

static void natives_reset(void)
{
    rnd_seeded = 0;
    rand_state = 1;
    current_this = 0;
}

void natives_generic_register(void)
{
    aesop_on_reset(natives_reset);
    native_register("load_string", n_load_string);
    native_register("load_resource", n_load_resource);
    native_register("copy_string", n_copy_string);
    native_register("string_force_lower", n_string_force_lower);
    native_register("string_force_upper", n_string_force_upper);
    native_register("string_len", n_string_len);
    native_register("string_compare", n_string_compare);
    native_register("strval", n_strval);
    native_register("envval", n_envval);
    native_register("beep", n_beep);
    native_register("pokemem", n_pokemem);
    native_register("peekmem", n_peekmem);
    native_register("rnd", n_rnd);
    native_register("dice", n_dice);
    native_register("absv", n_absv);
    native_register("minv", n_minv);
    native_register("maxv", n_maxv);
    native_register("diagnose", n_diagnose);
    native_register("heapfree", n_heapfree);
    native_register("create_object", n_create_object);
    native_register("create_program", n_create_program);
    native_register("destroy_object", n_destroy_object);
    native_register("flush_cache", n_flush_cache);
    native_register("thrash_cache", n_thrash_cache);
    events_register();
    graphics_register();
    mouse_register();
    sound_register();
}
