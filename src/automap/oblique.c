/* SPDX-License-Identifier: GPL-3.0-or-later */
/* A fixed oblique cutaway, independent of the game's framebuffer and window system. */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "oblique.h"

#define NCELLS (AM_W * AM_H)
#define NEDGES ((AM_W + 1) * AM_H + AM_W * (AM_H + 1))
enum { OB_SEEN = 1, OB_FACE_N = 2, OB_VISITED = 32 };
static const int dx[4] = {0, 1, 0, -1}, dy[4] = {-1, 0, 1, 0};

typedef struct Wall {
    double ax, ay, bx, by, height, depth;
    int cell, face, edge;
} Wall;

typedef struct Quad {
    double x, y, ux, uy, vx, vy, det;
    double wx, wy;                    /* floor's unrotated world origin */
    const AmTexture *texture;
    uint32_t color;
    int floor, shade, source_height;
} Quad;

static void rotate(const AmOblique *p, double x, double y, double *rx, double *ry)
{
    switch (p->rotation & 3) {
    case 1: *rx = AM_W - y; *ry = x; break;
    case 2: *rx = AM_W - x; *ry = AM_H - y; break;
    case 3: *rx = y; *ry = AM_H - x; break;
    default: *rx = x; *ry = y; break;
    }
}

void am_oblique_project(const AmOblique *p, double x, double y, double z, double *sx, double *sy)
{
    double rx, ry;
    rotate(p, x, y, &rx, &ry);
    *sx = p->ox + p->s * (rx + .35 * ry);
    *sy = p->oy + p->s * (.72 * ry - z);
}

void am_oblique_unproject(const AmOblique *p, double sx, double sy, double *x, double *y)
{
    double rx, ry;
    if (!(p->s > 0)) { *x = *y = -1; return; }
    ry = (sy - p->oy) / (.72 * p->s);
    rx = (sx - p->ox) / p->s - .35 * ry;
    switch (p->rotation & 3) {
    case 1: *x = ry; *y = AM_W - rx; break;
    case 2: *x = AM_W - rx; *y = AM_H - ry; break;
    case 3: *x = AM_H - ry; *y = rx; break;
    default: *x = rx; *y = ry; break;
    }
}

void am_oblique_bounds(const AmOblique *p, double *minx, double *miny, double *maxx, double *maxy)
{
    int i;
    *minx = *miny = 1e30;
    *maxx = *maxy = -1e30;
    for (i = 0; i < 8; ++i) {
        double x, y;
        am_oblique_project(p, i & 1 ? AM_W : 0, i & 2 ? AM_H : 0, i & 4 ? .8 : 0, &x, &y);
        if (x < *minx) *minx = x;
        if (x > *maxx) *maxx = x;
        if (y < *miny) *miny = y;
        if (y > *maxy) *maxy = y;
    }
}

static int visible_floor(int c, const uint8_t *seen, const uint8_t *floor_mask)
{
    return c >= 0 && c < NCELLS && floor_mask[c] && (seen[c] & OB_SEEN);
}

static int blocked(const AmLevel *lv, int c, int face, const uint8_t *seen, const uint8_t *floor_mask)
{
    int kind = lv->c[c].face[face];
    return (seen[c] & OB_SEEN) && (seen[c] & (OB_FACE_N << face)) &&
           kind != AM_F_OPEN && kind != AM_F_DOOR && !(kind == AM_F_ILLUSION && floor_mask[c]);
}

static int wall_compare(const void *aa, const void *bb)
{
    const Wall *a = (const Wall *)aa, *b = (const Wall *)bb;
    if (a->depth < b->depth) return -1;
    if (a->depth > b->depth) return 1;
    return a->edge - b->edge;
}

/* Each candidate is owned by the cell beyond an explored floor. Only that owner's known face is used;
   no geometry is inferred from unseen neighbors. Shared floor/floor partitions occur in EOB3. */
static int walls(const AmOblique *p, const AmLevel *lv, const uint8_t *seen, const uint8_t *floor_mask,
                 int forest, Wall *out)
{
    int used[NEDGES], n = 0, c, d;
    for (c = 0; c < NEDGES; ++c) used[c] = -1;
    for (c = 0; c < NCELLS; ++c) {
        int x = c % AM_W, y = c / AM_W;
        if (!visible_floor(c, seen, floor_mask)) continue;
        for (d = 0; d < 4; ++d) {
            int nx = x + dx[d], ny = y + dy[d], owner, face = (d + 2) & 3, edge, at, rd;
            double rx, ry;
            Wall w;
            if (nx < 0 || ny < 0 || nx >= AM_W || ny >= AM_H) continue;
            owner = ny * AM_W + nx;
            if (!blocked(lv, owner, face, seen, floor_mask)) continue;
            edge = d == 0 ? y * AM_W + x : d == 2 ? (y + 1) * AM_W + x :
                   AM_W * (AM_H + 1) + y * (AM_W + 1) + x + (d == 1);
            at = used[edge];
            /* Two known faces can describe one partition. Prefer its camera-facing side, deterministically. */
            if (at >= 0) {
                int oldf = (out[at].face + p->rotation) & 3, newf = (face + p->rotation) & 3;
                int oldfront = oldf == 2 || oldf == 3, newfront = newf == 2 || newf == 3;
                if (oldfront > newfront || (oldfront == newfront && out[at].cell < owner)) continue;
            } else {
                at = n++;
                used[edge] = at;
            }
            if (d == 0 || d == 2) {
                w.ax = x; w.ay = y + (d == 2); w.bx = x + 1; w.by = w.ay;
            } else {
                w.ax = x + (d == 1); w.ay = y; w.bx = w.ax; w.by = y + 1;
            }
            rd = (d + p->rotation) & 3;
            /* Keep the central .20..80 of every known floor clear in all rotations. A raised point
               projects back onto the floor by (+.35*z/.72, -z/.72) in rotated coordinates. Rear
               walls extend into their solid owner; their sideways reach, including a .055 cap,
               remains below .20. Floor-owned partitions need a lower height on both sides. */
            w.height = floor_mask[owner] ? .10 : rd == 2 || rd == 3 ? .12 : forest ? .32 : .28;
            rotate(p, (w.ax + w.bx) * .5, (w.ay + w.by) * .5, &rx, &ry);
            w.depth = ry;
            w.cell = owner; w.face = face; w.edge = edge;
            out[at] = w;
        }
    }
    qsort(out, (size_t)n, sizeof *out, wall_compare);
    return n;
}

static void quad(Quad *q, const AmOblique *p, double ax, double ay, double az,
                 double bx, double by, double bz, double dx_, double dy_, double dz)
{
    double bx_, by_, cx, cy;
    am_oblique_project(p, ax, ay, az, &q->x, &q->y);
    am_oblique_project(p, bx, by, bz, &bx_, &by_);
    am_oblique_project(p, dx_, dy_, dz, &cx, &cy);
    q->ux = bx_ - q->x; q->uy = by_ - q->y;
    q->vx = cx - q->x; q->vy = cy - q->y;
    q->det = q->ux * q->vy - q->uy * q->vx;
}

static int coordinates(const Quad *q, double x, double y, double *u, double *v)
{
    if (fabs(q->det) < 1e-10) return 0;
    x -= q->x; y -= q->y;
    *u = (x * q->vy - y * q->vx) / q->det;
    *v = (q->ux * y - q->uy * x) / q->det;
    return *u >= 0 && *v >= 0 && *u < 1 && *v < 1;
}

static int mirrored(int a, int n)
{
    int k = a % (n * 2);
    if (k < 0) k += n * 2;
    return k < n ? k : n * 2 - 1 - k;
}

static uint32_t shade(uint32_t color, int factor)
{
    unsigned r = ((color >> 16) & 255) * factor / 256;
    unsigned g = ((color >> 8) & 255) * factor / 256;
    unsigned b = (color & 255) * factor / 256;
    return (color & 0xFF000000u) | r << 16 | g << 8 | b;
}

static uint32_t sample(const Quad *q, double u, double v)
{
    uint32_t color = q->color;
    if (q->texture && q->texture->px && q->texture->w > 0 && q->texture->h > 0 &&
        q->texture->pitch >= q->texture->w) {
        const AmTexture *t = q->texture;
        int tx, ty;
        if (q->floor) {
            /* World-anchored mirrored material: no per-cell restarts, tint, grout or invented speckles. */
            tx = mirrored((int)floor((q->wx + u) * 64), t->w);
            ty = mirrored((int)floor((q->wy + v) * 64), t->h);
        } else {
            tx = (int)(u * t->w);
            ty = t->h - q->source_height + (int)(v * q->source_height);
        }
        color = t->px[(size_t)ty * t->pitch + tx];
    }
    return shade(color, q->shade);
}

static uint32_t blend(uint32_t background, uint32_t foreground)
{
    unsigned a = foreground >> 24, b = 255 - a;
    unsigned r = (((foreground >> 16) & 255) * a + ((background >> 16) & 255) * b) / 255;
    unsigned g = (((foreground >> 8) & 255) * a + ((background >> 8) & 255) * b) / 255;
    unsigned bl = ((foreground & 255) * a + (background & 255) * b) / 255;
    return 0xFF000000u | r << 16 | g << 8 | bl;
}

static void paint(AmFrame *f, const Quad *q)
{
    double xs[4] = {q->x, q->x + q->ux, q->x + q->vx, q->x + q->ux + q->vx};
    double ys[4] = {q->y, q->y + q->uy, q->y + q->vy, q->y + q->uy + q->vy};
    double left = xs[0], right = xs[0], top = ys[0], bottom = ys[0];
    int i, x, y, x0, x1, y0, y1;
    if (fabs(q->det) < 1e-10) return;
    for (i = 1; i < 4; ++i) {
        if (xs[i] < left) left = xs[i]; if (xs[i] > right) right = xs[i];
        if (ys[i] < top) top = ys[i]; if (ys[i] > bottom) bottom = ys[i];
    }
    if (right <= 0 || bottom <= 0 || left >= f->w || top >= f->h) return;
    x0 = left > 0 ? (int)floor(left) : 0;
    y0 = top > 0 ? (int)floor(top) : 0;
    x1 = right < f->w ? (int)ceil(right) : f->w;
    y1 = bottom < f->h ? (int)ceil(bottom) : f->h;
    for (y = y0; y < y1; ++y)
        for (x = x0; x < x1; ++x) {
            double u, v;
            uint32_t color;
            if (!coordinates(q, x + .5, y + .5, &u, &v)) continue;
            color = sample(q, u, v);
            if (!(color >> 24)) continue;
            if ((color >> 24) != 255) color = blend(f->px[(size_t)y * f->pitch + x], color);
            f->px[(size_t)y * f->pitch + x] = color;
        }
}

static void floor_quad(Quad *q, const AmOblique *p, int c, const uint8_t *seen,
                       const AmMaterials *materials, int high_contrast)
{
    int x = c % AM_W, y = c / AM_W;
    memset(q, 0, sizeof *q);
    quad(q, p, x, y, 0, x + 1, y, 0, x, y + 1, 0);
    q->floor = 1; q->wx = x; q->wy = y; q->shade = 256;
    q->texture = high_contrast ? NULL : am_materials_floor(materials);
    q->color = high_contrast ? (seen[c] & OB_VISITED ? 0xFF8899AAu : 0xFF556677u) : 0xFF38352Eu;
}

static void wall_quad(Quad *q, const AmOblique *p, const AmLevel *lv, const Wall *w,
                      const AmMaterials *materials, int high_contrast)
{
    int rotated_face = (w->face + p->rotation) & 3;
    memset(q, 0, sizeof *q);
    quad(q, p, w->ax, w->ay, w->height, w->bx, w->by, w->height, w->ax, w->ay, 0);
    q->shade = high_contrast ? 256 : (rotated_face & 1 ? 225 : 256);
    q->color = high_contrast ? 0xFFDDE6EEu : 0xFF69635Au;
    q->texture = high_contrast ? NULL : am_materials_wall(materials, lv, lv->c[w->cell].wall[w->face]);
    if (q->texture) {
        q->source_height = (int)floor(q->texture->w * w->height + .5);
        if (q->source_height < 1) q->source_height = 1;
        if (q->source_height > q->texture->h) q->source_height = q->texture->h;
    }
}

static void cap_quad(Quad *q, const AmOblique *p, const Wall *w, const AmMaterials *materials,
                     int high_contrast)
{
    /* Fixed narrow cap on the known face only. Never infer the width/outline of an unseen solid block. */
    memset(q, 0, sizeof *q);
    quad(q, p, w->ax, w->ay, w->height, w->bx, w->by, w->height,
         w->ax - dx[w->face] * .055, w->ay - dy[w->face] * .055, w->height);
    q->color = high_contrast ? 0xFFFFFFFFu : am_materials_cap(materials);
    q->shade = 256;
}

static void base_quad(Quad *q, const AmOblique *p, const Wall *w, const AmMaterials *materials,
                      int high_contrast)
{
    /* Only a true, known blocking face gets a contact edge. This is a narrow upright band at its
       ground position, capped at one output pixel; it neither grids floors nor fills solid cells. */
    double height = p->s > 1.0 / .03 ? 1.0 / p->s : .03;
    memset(q, 0, sizeof *q);
    quad(q, p, w->ax, w->ay, height, w->bx, w->by, height, w->ax, w->ay, 0);
    q->color = high_contrast ? 0xFF000000u : (am_materials_cap(materials) | 0xFF000000u);
    q->shade = high_contrast ? 256 : 96;
}

void am_oblique_draw_ground(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                            const uint8_t seen[NCELLS], const uint8_t floor_mask[NCELLS],
                            const AmMaterials *materials, int high_contrast)
{
    Quad q;
    int c;
    if (!f || !f->px || f->w <= 0 || f->h <= 0 || f->pitch < f->w || !p || !(p->s > 0) ||
        !lv || !seen || !floor_mask) return;
    for (c = 0; c < NCELLS; ++c)
        if (visible_floor(c, seen, floor_mask)) {
            floor_quad(&q, p, c, seen, materials, high_contrast);
            paint(f, &q);
        }
}

void am_oblique_draw_walls(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                           const uint8_t seen[NCELLS], const uint8_t floor_mask[NCELLS],
                           const AmMaterials *materials, int high_contrast)
{
    Wall ws[NEDGES];
    Quad q;
    int n, i, forest;
    if (!f || !f->px || f->w <= 0 || f->h <= 0 || f->pitch < f->w || !p || !(p->s > 0) ||
        !lv || !seen || !floor_mask) return;
    forest = am_materials_forest(materials);
    n = walls(p, lv, seen, floor_mask, forest, ws);
    for (i = 0; i < n; ++i) {
        wall_quad(&q, p, lv, ws + i, materials, high_contrast);
        paint(f, &q);
        if (!forest) {
            cap_quad(&q, p, ws + i, materials, high_contrast);
            paint(f, &q);
        }
        base_quad(&q, p, ws + i, materials, high_contrast);
        paint(f, &q);
    }
}

void am_oblique_draw(AmFrame *f, const AmOblique *p, const AmLevel *lv,
                     const uint8_t seen[NCELLS], const uint8_t floor_mask[NCELLS],
                     const AmMaterials *materials, int high_contrast)
{
    am_oblique_draw_ground(f, p, lv, seen, floor_mask, materials, high_contrast);
    am_oblique_draw_walls(f, p, lv, seen, floor_mask, materials, high_contrast);
}

int am_oblique_pick(const AmOblique *p, const AmLevel *lv, const uint8_t seen[NCELLS],
                    const uint8_t floor_mask[NCELLS], const AmMaterials *materials, int high_contrast,
                    int px, int py, int *face)
{
    Wall ws[NEDGES];
    Quad q;
    double x, y, u, v;
    int result = -1, n, i, forest, c;
    if (face) *face = -1;
    if (!p || !(p->s > 0) || !lv || !seen || !floor_mask) return -1;
    am_oblique_unproject(p, px + .5, py + .5, &x, &y);
    if (x >= 0 && y >= 0 && x < AM_W && y < AM_H) {
        c = (int)floor(y) * AM_W + (int)floor(x);
        if (visible_floor(c, seen, floor_mask)) {
            floor_quad(&q, p, c, seen, materials, high_contrast);
            if (coordinates(&q, px + .5, py + .5, &u, &v) && (sample(&q, u, v) >> 24)) result = c;
        }
    }
    forest = am_materials_forest(materials);
    n = walls(p, lv, seen, floor_mask, forest, ws);
    for (i = 0; i < n; ++i) {
        int hit;
        wall_quad(&q, p, lv, ws + i, materials, high_contrast);
        hit = coordinates(&q, px + .5, py + .5, &u, &v) && (sample(&q, u, v) >> 24);
        if (!hit && !forest) {
            cap_quad(&q, p, ws + i, materials, high_contrast);
            hit = coordinates(&q, px + .5, py + .5, &u, &v) && (sample(&q, u, v) >> 24);
        }
        if (!hit) {
            base_quad(&q, p, ws + i, materials, high_contrast);
            hit = coordinates(&q, px + .5, py + .5, &u, &v) && (sample(&q, u, v) >> 24);
        }
        if (hit) {
            result = ws[i].cell;
            if (face) *face = ws[i].face;
        }
    }
    return result;
}
