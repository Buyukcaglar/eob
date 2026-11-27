/* SPDX-License-Identifier: GPL-3.0-or-later */
/* video.c: the PC's picture in every graphics mode the games use (docs/9c-phase8.md section 4.3, E2): mode 13h
   (MCGA/VGA, the bytes at A000h through the DAC), CGA mode 4 (two interleaved banks at B800h, two bits a pixel,
   the colour select register), Tandy mode 9 (four banks at B800h, four bits a pixel, the palette registers) and the
   EGA's modes 0Dh and 0Eh (four planes, the attribute controller's palette).

   The EGA's planes are the display's only: memory at A000h stays the plain bytes the CPU wrote, as in the oracle
   (tools/oracle/hw.py: its EGA modes keep RAM, the game's state and the frame hashes see those bytes), and the
   drivers' C tells the PC of each access (dt_vmem_load, dt_vmem_store: PcApi.vmem_load/vmem_store), which plays
   it on the planes as the card would: the map mask (sequencer 2), the latches, write modes 0-3 with set/reset,
   the data rotate and function, the bit mask (graphics controller 0, 1, 3, 5, 8); the model is hw.py's Vga.
   The colours are the 200-line EGA's and the CGA's: four bits, IRGB, the 16 colours of the RGBI monitor. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pc.h"

PcVideo pc_video;

static const uint8_t rgbi[16][3] = {
    {0x00, 0x00, 0x00}, {0x00, 0x00, 0xAA}, {0x00, 0xAA, 0x00}, {0x00, 0xAA, 0xAA},
    {0xAA, 0x00, 0x00}, {0xAA, 0x00, 0xAA}, {0xAA, 0x55, 0x00}, {0xAA, 0xAA, 0xAA},
    {0x55, 0x55, 0x55}, {0x55, 0x55, 0xFF}, {0x55, 0xFF, 0x55}, {0x55, 0xFF, 0xFF},
    {0xFF, 0x55, 0x55}, {0xFF, 0x55, 0xFF}, {0xFF, 0xFF, 0x55}, {0xFF, 0xFF, 0xFF}};

static int ega_mode(void) { return pc_vga.mode == 0x0D || pc_vga.mode == 0x0E; }

/* the BIOS set a mode: the display's registers as it leaves them (bios.c set_mode) */
void video_mode_set(uint8_t mode, int clear)
{
    int i;
    for (i = 0; i < 16; i++)            /* the EGA's 200-line palette: the CGA's colours */
        pc_video.attr[i] = (uint8_t)(i < 8 ? i : i + 8);
    for (i = 0; i < 16; i++)
        pc_video.tandy_pal[i] = (uint8_t)i;
    pc_video.cga_select = mode == 4 || mode == 5 ? 0x30 : 0x00;
    pc_video.tandy_page = 0x3F;
    if (mode == 0x0D || mode == 0x0E) { /* the registers as the BIOS leaves them (the oracle keeps the old: in a
                                           replay the program's reads of them come from its schedule) */
        pc_vga.seq[2] = 0x0F;
        pc_vga.seq[4] = 0x06;
        memset(pc_vga.gc, 0, sizeof pc_vga.gc);
        pc_vga.gc[7] = 0x0F;
        pc_vga.gc[8] = 0xFF;
        pc_vga.crtc[0x0C] = pc_vga.crtc[0x0D] = 0;
        if (clear)
            memset(pc_video.planes, 0, sizeof pc_video.planes);
    }
}

/* ---- the EGA's planes (hw.py Vga.mem_read, mem_write) --------------------------------------------------------- */
uint8_t video_vmem_load(uint16_t seg, uint16_t off, uint8_t plain)
{
    uint32_t a = ((uint32_t)seg << 4) + off;
    const uint8_t *gc = pc_vga.gc;
    int i;
    uint8_t r;
    if (!ega_mode() || a < 0xA0000 || a >= 0xB0000)
        return plain;
    a -= 0xA0000;
    for (i = 0; i < 4; i++)
        pc_video.latch[i] = pc_video.planes[i][a];
    if (!pc_video.card_reads)
        return plain;
    if (!(gc[5] & 0x08))                 /* read mode 0: the read map's plane */
        return pc_video.latch[gc[4] & 3];
    r = 0xFF;                            /* read mode 1: the colour compare */
    for (i = 0; i < 4; i++)
        if (gc[7] >> i & 1)
            r &= (uint8_t)~(pc_video.latch[i] ^ (gc[2] >> i & 1 ? 0xFF : 0));
    return r;
}

void video_vmem_store(uint16_t seg, uint16_t off, uint8_t v)
{
    uint32_t a = ((uint32_t)seg << 4) + off;
    const uint8_t *gc = pc_vga.gc;
    int mode = gc[5] & 3, mask = pc_vga.seq[2] & 0x0F, rot = gc[3] & 7, func = gc[3] >> 3 & 3, i;
    static long watch = -2;
    if (watch == -2)                    /* debugging: EOB_VWATCH=linear hex, the stores there to stderr */
        watch = getenv("EOB_VWATCH") ? strtol(getenv("EOB_VWATCH"), NULL, 16) : -1;
    if ((long)a == watch)
        fprintf(stderr, "vwatch %llu %05x = %x tick %u\n", (unsigned long long)pc_sync_count(), (unsigned)a, v,
                pc_tick());
    if (!ega_mode() || a < 0xA0000 || a >= 0xB0000)
        return;
    a -= 0xA0000;
    if (mode == 1) {
        for (i = 0; i < 4; i++)
            if (mask >> i & 1)
                pc_video.planes[i][a] = pc_video.latch[i];
        return;
    }
    if (rot)
        v = (uint8_t)(v >> rot | v << (8 - rot));
    for (i = 0; i < 4; i++) {
        uint8_t d, bm = gc[8], lt = pc_video.latch[i];
        if (!(mask >> i & 1))
            continue;
        if (mode == 0)
            d = gc[1] >> i & 1 ? (gc[0] >> i & 1 ? 0xFF : 0) : v;
        else if (mode == 2)
            d = v >> i & 1 ? 0xFF : 0;
        else {
            d = gc[0] >> i & 1 ? 0xFF : 0;
            bm &= v;
        }
        if (func == 1)
            d &= lt;
        else if (func == 2)
            d |= lt;
        else if (func == 3)
            d ^= lt;
        pc_video.planes[i][a] = (uint8_t)((d & bm) | (lt & ~bm));
    }
}

/* ---- ports the display keeps (machine.c port_out) ------------------------------------------------------------- */
int video_out(uint16_t port, uint8_t v)
{
    switch (port) {
    case 0x3D8: pc_video.cga_mode = v; return 1;
    case 0x3D9: pc_video.cga_select = v; return 1;
    case 0x3DA: pc_video.tandy_idx = v & 0x1F; return 1;  /* the Tandy's video gate array: its register index */
    case 0x3DE:
        if (pc_video.tandy_idx >= 0x10)
            pc_video.tandy_pal[pc_video.tandy_idx & 15] = v & 15;
        return 1;
    case 0x3DF: pc_video.tandy_page = v; return 1;
    }
    return 0;
}

/* INT 10h AH=0Bh (the CGA's background and palette) and AH=10h AL=00h-02h (the EGA's palette registers) */
void video_int10(uint8_t ah, uint8_t al, uint16_t bx, const uint8_t *table)
{
    int i;
    if (ah == 0x0B) {
        if ((bx >> 8) == 0)
            pc_video.cga_select = (uint8_t)((pc_video.cga_select & 0xE0) | (bx & 0x1F));
        else
            pc_video.cga_select = (uint8_t)((pc_video.cga_select & ~0x20) | (bx & 1 ? 0x20 : 0));
        return;
    }
    if (ah != 0x10)
        return;
    if (al == 0x00 && (bx & 0xFF) < 16) {
        pc_video.attr[bx & 15] = (uint8_t)(bx >> 8);
        pc_video.tandy_pal[bx & 15] = (uint8_t)(bx >> 8 & 15);
    } else if (al == 0x02 && table)
        for (i = 0; i < 16; i++) {
            pc_video.attr[i] = table[i];
            pc_video.tandy_pal[i] = table[i] & 15;
        }
}

/* the screen as the oracle hashes it (tools/oracle/oracle.py screen): mode 13h's 64000 bytes and the DAC; the
   CGA's 16 KB ('C') and the Tandy's 32 KB ('J') at B800h; the EGA's 64 KB at A000h as the CPU wrote them ('E' mode
   0Dh, 'H' mode 0Eh); or 'T' and the text cells */
static FILE *raw_out;                   /* video_raw: the bytes video_hash hashes go there too */
static void hash_update(Sha1 *s, const void *p, size_t n)
{
    sha1_update(s, p, n);
    if (raw_out)
        fwrite(p, 1, n, raw_out);
}
#define sha1_update hash_update

/* debugging (EOB_MARK_RAW): the bytes of a mark's frame hash to path */
void video_raw(Sha1 *s, const char *path)
{
    raw_out = fopen(path, "wb");
    video_hash(s);
    if (raw_out)
        fclose(raw_out);
    raw_out = NULL;
}

void video_hash(Sha1 *s)
{
    const uint8_t *m = pc_mem();
    if (pc_vga.mode == 0x13) {
        sha1_update(s, m + 0xA0000, 64000);
        sha1_update(s, pc_vga.dac, 768);
    } else if (pc_vga.mode == 4 || pc_vga.mode == 5) {
        sha1_update(s, "C", 1);
        sha1_update(s, m + 0xB8000, 0x4000);
    } else if (pc_vga.mode == 9) {
        sha1_update(s, "J", 1);
        sha1_update(s, m + 0xB8000, 0x8000);
    } else if (pc_vga.mode == 0x0D || pc_vga.mode == 0x0E) {
        sha1_update(s, pc_vga.mode == 0x0D ? "E" : "H", 1);
        sha1_update(s, m + 0xA0000, 0x10000);
    } else {
        sha1_update(s, "T", 1);
        sha1_update(s, m + 0xB8000, 4000);
    }
}

#undef sha1_update

/* ---- the picture ------------------------------------------------------------------------------------------------ */
static int irgb(uint8_t attr) { return (attr & 7) | (attr & 0x10 ? 8 : 0); }

/* the screen as 320x200 colour indices and their colours (8 bits a channel); 0 in a text mode */
int video_picture(uint8_t *idx, uint8_t pal[256][3])
{
    const uint8_t *m = pc_mem();
    int x, y, i;
    switch (pc_vga.mode) {
    case 0x13:
        memcpy(idx, m + 0xA0000, 64000);
        for (i = 0; i < 256; i++) {
            const uint8_t *c = pc_vga.dac + i * 3;
            pal[i][0] = (uint8_t)(c[0] << 2 | c[0] >> 4);
            pal[i][1] = (uint8_t)(c[1] << 2 | c[1] >> 4);
            pal[i][2] = (uint8_t)(c[2] << 2 | c[2] >> 4);
        }
        return 1;
    case 4:
    case 5: {
        /* the colour select register: bits 0-3 the background, bit 4 intensity, bit 5 the palette */
        static const uint8_t sets[2][3] = {{2, 4, 6}, {3, 5, 7}};
        int sel = pc_video.cga_select, set = sel >> 5 & 1, hi = sel & 0x10 ? 8 : 0;
        uint8_t cols[4];
        cols[0] = (uint8_t)(sel & 15);
        for (i = 0; i < 3; i++)
            cols[i + 1] = (uint8_t)(sets[pc_vga.mode == 5 ? 1 : set][i] | hi);
        for (y = 0; y < 200; y++) {
            const uint8_t *row = m + 0xB8000 + (y & 1) * 0x2000 + (y >> 1) * 80;
            for (x = 0; x < 320; x++)
                idx[y * 320 + x] = (uint8_t)(row[x >> 2] >> (6 - (x & 3) * 2) & 3);
        }
        for (i = 0; i < 4; i++)
            memcpy(pal[i], rgbi[cols[i]], 3);
        return 1;
    }
    case 9:
        for (y = 0; y < 200; y++) {
            const uint8_t *row = m + 0xB8000 + (y & 3) * 0x2000 + (y >> 2) * 160;
            for (x = 0; x < 320; x++)
                idx[y * 320 + x] = (uint8_t)(x & 1 ? row[x >> 1] & 15 : row[x >> 1] >> 4);
        }
        for (i = 0; i < 16; i++)
            memcpy(pal[i], rgbi[pc_video.tandy_pal[i] & 15], 3);
        return 1;
    case 0x0D:
    case 0x0E: {
        int wide = pc_vga.mode == 0x0E, pitch = wide ? 80 : 40;
        uint16_t start = (uint16_t)(pc_vga.crtc[0x0C] << 8 | pc_vga.crtc[0x0D]);
        /* 640 wide (EOB2's EGA: a game pixel is two of the screen's, dithered): a pair is one pixel of the window,
           index a * 16 + b, coloured as the two's mean */
        for (y = 0; y < 200; y++)
            for (x = 0; x < 320; x++) {
                int k, c2 = 0;
                for (k = 0; k <= wide; k++) {
                    int px = wide ? x * 2 + k : x, b = 7 - (px & 7), c = 0;
                    uint16_t o = (uint16_t)(start + y * pitch + (px >> 3));
                    for (i = 0; i < 4; i++)
                        c |= (pc_video.planes[i][o] >> b & 1) << i;
                    c2 = c2 * 16 + c;
                }
                idx[y * 320 + x] = (uint8_t)c2;
            }
        if (wide)
            for (i = 0; i < 256; i++) {
                const uint8_t *a = rgbi[irgb(pc_video.attr[i >> 4])], *b = rgbi[irgb(pc_video.attr[i & 15])];
                int k;
                for (k = 0; k < 3; k++)         /* debugging (EOB_EGA_LEFT): the left one's, as a capture
                                                   halved by tools/oracle/dosbox_ref.py */
                    pal[i][k] = getenv("EOB_EGA_LEFT") ? a[k] : (uint8_t)((a[k] + b[k] + 1) / 2);
            }
        else
            for (i = 0; i < 16; i++)
                memcpy(pal[i], rgbi[irgb(pc_video.attr[i])], 3);
        return 1;
    }
    }
    return 0;
}
