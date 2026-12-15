/* SPDX-License-Identifier: GPL-3.0-or-later */
/* automap.h: the automap inside the native games (docs/9a-phase6.md sections 4.3-4.5, WP6-WP8). The core knows no
   window system: the host calls am_update once a frame, routes its keys and the mouse through am_key/am_mouse while
   the map is open, and draws am_draw's ARGB picture over (or beside) the game's frame. The core reads the game only
   through the inspector (src/inspect/inspect.h) and the game's own files (the level model, model.h); it never
   writes the game's memory or its files (exit criterion A6). What the party has seen lives in a sidecar per save
   slot, <savedir>/automap/slot_NN.map, written when the game saves and read when it loads (A3); the game's own saves
   are never touched. */
#ifndef AUTOMAP_H
#define AUTOMAP_H

#include <stdint.h>

typedef struct AmFrame {
    uint32_t *px;                       /* 0xAARRGGBB */
    int w, h, pitch;                    /* pitch in pixels */
} AmFrame;

enum {                                  /* am_key's keys: printable ASCII as is (lower case), and these */
    AMK_TAB = 0x100, AMK_ESC, AMK_ENTER, AMK_BACKSPACE, AMK_LEFT, AMK_RIGHT, AMK_UP, AMK_DOWN, AMK_PGUP, AMK_PGDN,
    AMK_HOME, AMK_F1, AMK_F2
};
enum { AMM_SHIFT = 1, AMM_CTRL = 2 };    /* am_key's modifiers */

/* game: eob1, eob2, eob3; gamedir: the game's files (the level model reads them); savedir: where the sidecars go
   (NULL: none kept) */
void am_init(const char *game, const char *gamedir, const char *savedir);
void am_set_contrast(int on);                    /* 1: high-contrast colours (docs/9c-phase8.md E7) */
void am_update(void);                   /* once a frame: reads the inspector, keeps what the party sees */
/* the game opened a file for reading (wrote 0) or wrote one (1): its saves are recognised by name (EOB1
   EOBDATA.SAV, EOB2 EOBDATA0-5.SAV, EOB3 SAVEGAME\ITEMS_nn.BIN; EOB3's are read only when a game is loaded) */
void am_file_event(const char *dos_name, int wrote);

int am_is_open(void);                   /* the full map is shown (the host pauses the game, section 8 D2) */
void am_set_open(int open);
/* a key while the map is open (or Tab to open it): 1 when the automap took it, never to reach the game.
   T toggles plain/oblique; Q/E rotate oblique left/right by 90 degrees; F1 shows help.
   PgUp/PgDn zoom around the viewport centre; the mouse wheel anchors to its pointer position.
   The last style/rotation is stored in <savedir>/automap/view.cfg independently of exploration sidecars. */
int am_key(int key, int mods);
void am_mouse(int x, int y, int buttons, int wheel);    /* in am_draw's frame's pixels */
void am_draw(AmFrame *f);               /* the full map */
void am_draw_panel(AmFrame *f);         /* the side panel: the level around the party, live */
int am_export_png(const char *path);    /* plain: 8 pixels a square; oblique: fitted 1024x768; 0 on success */
int am_shot_png(const char *path, int w, int h, int panel);   /* am_draw (or am_draw_panel) at w x h, as PNG */
int am_has_map(void);                   /* a game runs and its level has a map (the side panel is worth showing) */

/* tests and tools: everything of the current level counted as seen (1), or the party's own record (0) */
void am_reveal_all(int on);
/* the debug tools (docs/9a-phase6.md A7; off unless the host's setting turns them on: <game>.ini automap_debug=1 or
   --automap-debug): F2 in the map opens their panel; a save made after their use is marked in its sidecar */
void am_set_debug(int on);
/* tests: the UI driven by a script, a command a line: "size W H", "key NAME [ctrl] [shift]" (a letter, or tab esc
   enter backspace left right up down pgup pgdn home f1 space), "type TEXT", "mouse X Y" or "mouse party", "reveal 0|1",
   "level L [SUB]" (that level shown, visited or not),
   "mouse cell X Y" or "mouse ahead" (over that square, or the one before the party), "debug 0|1" (am_set_debug), "file NAME 0|1" (am_file_event), "state NAME" (the party's
   square and the debug tools' fields to outdir/NAME.txt), "shot NAME"
   (am_draw to outdir/NAME.png), "panel NAME" (am_draw_panel), "export NAME" (am_export_png),
   "contrast 0|1", "mapstate NAME" (style, rotation, level, party, hovered square and notes); 0 on success */
int am_script(const char *path, const char *outdir);

#endif
