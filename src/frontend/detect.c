/* SPDX-License-Identifier: GPL-3.0-or-later */
/* detect.c: what a directory holds (docs/9b-phase7.md section 4.2). The known variants of the three games and
   their files' sizes and SHA-1 come from src/frontend/hashes.inc (tools/frontend/gen_hashes.py over
   docs/data/file_hashes.tsv). A file is looked for by its name in the directory (as written, in capitals, in small
   letters: DOS names have one case), compared by size, and only then hashed (each file once). The variant with the
   most equal files is the directory's; it is playable when the variant is supported and none of its required files
   (the data the native game reads) is missing or changed. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include "frontend.h"
#include "../platform/pc/pc.h"

typedef struct { const char *game, *label; int supported; const char *reason; } DetVariant;
typedef struct { int variant; const char *name; long size; const char *sha1; int required; } DetFile;
#include "hashes.inc"

#define NVAR ((int)(sizeof det_variants / sizeof det_variants[0]))
#define NFILE ((int)(sizeof det_files / sizeof det_files[0]))

/* the file's path in dir: name as written, in capitals or in small letters (per component) */
static int find_path(const char *dir, const char *name, char *out, size_t cap)
{
    int form;
    for (form = 0; form < 3; form++) {
        char rel[256];
        size_t i;
        FILE *f;
        snprintf(rel, sizeof rel, "%s", name);
        for (i = 0; rel[i]; i++)
            rel[i] = (char)(form == 1 ? toupper((unsigned char)rel[i]) : form == 2 ? tolower((unsigned char)rel[i])
                                                                                  : rel[i]);
        snprintf(out, cap, "%s/%s", dir, rel);
        if ((f = fopen(out, "rb")) != NULL) {
            fclose(f);
            return 1;
        }
    }
    return 0;
}

static long file_size(const char *path)
{
    FILE *f = fopen(path, "rb");
    long n;
    if (!f)
        return -1;
    fseek(f, 0, SEEK_END);
    n = ftell(f);
    fclose(f);
    return n;
}

static int file_sha1(const char *path, char hex[41])
{
    static uint8_t buf[65536];
    FILE *f = fopen(path, "rb");
    Sha1 s;
    uint8_t d[20];
    size_t n;
    if (!f)
        return 0;
    sha1_init(&s);
    while ((n = fread(buf, 1, sizeof buf, f)) > 0)
        sha1_update(&s, buf, n);
    fclose(f);
    sha1_final(&s, d);
    sha1_hex(d, hex);
    return 1;
}

/* one directory's look at every known file name: -1 missing, else its size; the SHA-1 on demand */
typedef struct { long size; int hashed; char sha1[41]; char path[1200]; } Seen;

static int file_equal(Seen *s, const DetFile *f)
{
    if (s->size != f->size)
        return 0;
    if (!s->hashed) {
        if (!file_sha1(s->path, s->sha1))
            return 0;
        s->hashed = 1;
    }
    return !strcmp(s->sha1, f->sha1);
}

int detect_dir(const char *dir, DetResult *r)
{
    Seen *seen = (Seen *)calloc(NFILE, sizeof(Seen));  /* by the first row of each name (rep) */
    int *rep = (int *)calloc(NFILE, sizeof(int));
    int score[64] = {0}, total[64] = {0}, v, i, best = -1;
    memset(r, 0, sizeof *r);
    if (!seen || !rep) {
        free(seen);
        free(rep);
        return 0;
    }
    for (i = 0; i < NFILE; i++) {
        int j;
        for (j = 0; j < i && strcmp(det_files[j].name, det_files[i].name); j++)
            ;
        rep[i] = j;
        if (j == i)
            seen[i].size = find_path(dir, det_files[i].name, seen[i].path, sizeof seen[i].path)
                               ? file_size(seen[i].path) : -1;
    }
    for (i = 0; i < NFILE; i++) {
        Seen *s = &seen[rep[i]];
        total[det_files[i].variant]++;
        if (s->size >= 0 && file_equal(s, &det_files[i]))
            score[det_files[i].variant]++;
    }
    for (v = 0; v < NVAR; v++)
        if (score[v] >= 3 && (best < 0 || score[v] > score[best] ||
                              (score[v] == score[best] && det_variants[v].supported && !det_variants[best].supported)))
            best = v;
    if (best < 0) {
        free(seen);
        free(rep);
        return 0;
    }
    snprintf(r->game, sizeof r->game, "%s", det_variants[best].game);
    snprintf(r->label, sizeof r->label, "%s", det_variants[best].label);
    r->matched = score[best];
    r->total = total[best];
    r->supported = det_variants[best].supported;
    for (i = 0; i < NFILE; i++) {
        const DetFile *f = &det_files[i];
        size_t k = strlen(r->problems);
        Seen *s = &seen[rep[i]];
        if (f->variant != best || !f->required || (s->size >= 0 && file_equal(s, f)))
            continue;
        r->nproblems++;
        if (k + strlen(f->name) + 16 < sizeof r->problems)
            snprintf(r->problems + k, sizeof r->problems - k, "%s%s %s", k ? ", " : "", f->name,
                     s->size < 0 ? "missing" : "changed");
    }
    if (!r->supported)
        snprintf(r->reason, sizeof r->reason, "%s", det_variants[best].reason);
    else if (r->nproblems) {
        r->supported = 0;
        snprintf(r->reason, sizeof r->reason, "%d of the game's files are missing or changed: %s", r->nproblems,
                 r->problems);
    }
    free(seen);
    free(rep);
    return 1;
}

void detect_describe(const DetResult *r, char *out, size_t cap)
{
    const char *title = r->game[0] == 'e' && r->game[3] == '1' ? "Eye of the Beholder"
                      : r->game[3] == '2' ? "Eye of the Beholder II" : "Eye of the Beholder III";
    if (r->supported)
        snprintf(out, cap, "%s %s: playable (%d of %d known files equal)", title, r->label, r->matched, r->total);
    else
        snprintf(out, cap, "%s %s: not supported: %s", title, r->label, r->reason);
}

int detect_main(int argc, char **argv)
{
    int i, rc = 0;
    if (argc < 1) {
        fprintf(stderr, "usage: eob --detect DIR...\n");
        return 2;
    }
    for (i = 0; i < argc; i++) {
        DetResult r;
        char text[1024];
        if (!detect_dir(argv[i], &r)) {
            printf("%s: no known game\n", argv[i]);
            rc = 1;
            continue;
        }
        detect_describe(&r, text, sizeof text);
        printf("%s: %s %s\n", argv[i], r.game, text);
    }
    return rc;
}
