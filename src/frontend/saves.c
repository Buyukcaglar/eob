/* SPDX-License-Identifier: GPL-3.0-or-later */
/* saves.c: the games' save slots and the party transfer (docs/9b-phase7.md section 4.5). Every operation copies
   files as they are: the saves stay those of the DOS games. The automap's sidecars (save/<game>/automap/
   slot_NN.map, docs/9a-phase6.md A3) go with their slots.

   The slots: EOB1 EOBDATA.SAV (one slot, 0): the six characters (F3h bytes each, the name at +2) and from 5B2h the
   game's state, currentLevel first (derived/dec/eob1/eob/ovl04.c). EOB2 EOBDATA0.SAV-EOBDATA5.SAV: the slot's name
   (14h bytes), the six characters (159h bytes each, the name at +2), currentLevel at 82Ah (derived/dec/eob2/start/
   ovl08.c). EOB3 SAVEGAME\: SAVEGAME.DIR holds twelve titles, one a line; slot n (1-11; 0 is the new game's state)
   is ITEMS_nn.BIN and LVLxx_nn.BIN with their .TXT, the AESOP context files (derived/port/eob3/natives/eye.c). The
   names of EOB3's party live inside the objects' context files and are not read here. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <ctype.h>
#include <time.h>
#include <sys/stat.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <direct.h>
#else
#include <dirent.h>
#include <unistd.h>
#endif
#include "frontend.h"

#define EOB1_SIZE 33101L
#define EOB2_SIZE 46891L

/* ---- files ---------------------------------------------------------------------------------------------------- */
static int is_file(const char *p)
{
    struct stat st;
    return stat(p, &st) == 0 && !(st.st_mode & S_IFDIR);
}

static long size_of(const char *p)
{
    struct stat st;
    return stat(p, &st) == 0 ? (long)st.st_size : -1;
}

static void make_dirs(const char *dir)
{
    char p[SET_PATH];
    size_t i;
    snprintf(p, sizeof p, "%s", dir);
    for (i = 1; p[i]; i++)
        if ((p[i] == '/' || p[i] == '\\') && p[i - 1] != ':') {
            char c = p[i];
            p[i] = 0;
#ifdef _WIN32
            _mkdir(p);
#else
            mkdir(p, 0777);
#endif
            p[i] = c;
        }
#ifdef _WIN32
    _mkdir(p);
#else
    mkdir(p, 0777);
#endif
}

static int copy_file(const char *src, const char *dst)
{
    char buf[65536];
    size_t n;
    int ok = 1;
    FILE *in = fopen(src, "rb"), *out;
    if (!in)
        return 0;
    if ((out = fopen(dst, "wb")) == NULL) {
        fclose(in);
        return 0;
    }
    while ((n = fread(buf, 1, sizeof buf, in)) > 0)
        ok &= fwrite(buf, 1, n, out) == n;
    fclose(in);
    ok &= fclose(out) == 0;
    return ok;
}

/* the names in dir (not directories), at most max */
static int list_dir(const char *dir, char names[][64], int max)
{
    int n = 0;
#ifdef _WIN32
    char pat[SET_PATH + 8];
    WIN32_FIND_DATAA fd;
    HANDLE h;
    snprintf(pat, sizeof pat, "%s\\*", dir);
    if ((h = FindFirstFileA(pat, &fd)) == INVALID_HANDLE_VALUE)
        return 0;
    do
        if (!(fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && n < max && strlen(fd.cFileName) < 64)
            snprintf(names[n++], 64, "%s", fd.cFileName);
    while (FindNextFileA(h, &fd));
    FindClose(h);
#else
    DIR *d = opendir(dir);
    struct dirent *e;
    char p[SET_PATH + 72];
    if (!d)
        return 0;
    while ((e = readdir(d)) != NULL)
        if (n < max && strlen(e->d_name) < 64) {
            snprintf(p, sizeof p, "%s/%s", dir, e->d_name);
            if (is_file(p))
                snprintf(names[n++], 64, "%s", e->d_name);
        }
    closedir(d);
#endif
    return n;
}

static void upper(char *s)
{
    for (; *s; s++)
        *s = (char)toupper((unsigned char)*s);
}

/* a save file of the game (by its name in capitals); *slot its slot (-1 none: FINAL.SAV, the state files) */
static int save_file(const char *game, const char *name, int *slot)
{
    char u[64];
    snprintf(u, sizeof u, "%s", name);
    upper(u);
    *slot = -1;
    if (!strcmp(game, "eob1")) {
        if (!strcmp(u, "EOBDATA.SAV")) {
            *slot = 0;
            return 1;
        }
        return 0;
    }
    if (!strcmp(game, "eob2")) {
        if (strlen(u) == 12 && !strncmp(u, "EOBDATA", 7) && u[7] >= '0' && u[7] <= '5' && !strcmp(u + 8, ".SAV")) {
            *slot = u[7] - '0';
            return 1;
        }
        return !strcmp(u, "FINAL.SAV");
    }
    /* eob3, in SAVEGAME\: the titles and slot n's context files */
    if (!strcmp(u, "SAVEGAME.DIR"))
        return 1;
    {
        const char *us = strchr(u, '_');
        size_t n = strlen(u);
        if (us && n >= 10 && (!strncmp(u, "ITEMS_", 6) || !strncmp(u, "LVL", 3)) &&
            (!strcmp(u + n - 4, ".BIN") || !strcmp(u + n - 4, ".TXT")) && isdigit((unsigned char)us[1]) &&
            isdigit((unsigned char)us[2]) && us + 3 == u + n - 4) {
            *slot = (us[1] - '0') * 10 + (us[2] - '0');
            return 1;
        }
    }
    return 0;
}

/* the directory a game keeps its saves in, under its save folder */
static void slot_dir(const char *game, const char *save_dir, char *out, size_t cap)
{
    if (!strcmp(game, "eob3"))
        snprintf(out, cap, "%s/SAVEGAME", save_dir);
    else
        snprintf(out, cap, "%s", save_dir);
}

static void stamp(char *out, size_t cap)
{
    time_t t = time(NULL);
    struct tm *tm = localtime(&t);
    strftime(out, cap, "%Y%m%d-%H%M%S", tm);
}

/* ---- the slots ------------------------------------------------------------------------------------------------ */
static void name_at(const unsigned char *b, long n, long off, char *out, size_t cap)
{
    size_t i;
    out[0] = 0;
    if (off + 11 > n)
        return;
    for (i = 0; i < 11 && i + 1 < cap && b[off + i]; i++)
        out[i] = isprint(b[off + i]) ? (char)b[off + i] : '?';
    out[i] = 0;
}

static void file_time(const char *path, char *out, size_t cap)
{
    struct stat st;
    out[0] = 0;
    if (stat(path, &st) == 0) {
        struct tm *tm = localtime(&st.st_mtime);
        if (tm)
            strftime(out, cap, "%Y-%m-%d %H:%M", tm);
    }
}

static int read_slot(const char *game, const char *path, int slot, SaveSlot *s)
{
    unsigned char *b;
    long n = size_of(path), i;
    FILE *f;
    memset(s, 0, sizeof *s);
    s->slot = slot;
    s->level = -1;
    s->size = n;
    snprintf(s->file, sizeof s->file, "%s", path);
    file_time(path, s->time, sizeof s->time);
    if (n <= 0 || (b = (unsigned char *)malloc((size_t)n)) == NULL)
        return 0;
    if ((f = fopen(path, "rb")) == NULL) {
        free(b);
        return 0;
    }
    n = (long)fread(b, 1, (size_t)n, f);
    fclose(f);
    if (!strcmp(game, "eob1")) {
        for (i = 0; i < 6; i++)
            name_at(b, n, i * 0xF3 + 2, s->party[i], sizeof s->party[i]);
        if (n > 0x5B3)
            s->level = b[0x5B2] | b[0x5B3] << 8;
    } else {
        size_t k;
        for (k = 0; k < 0x14 && (long)k < n && b[k] && k + 1 < sizeof s->name; k++)
            s->name[k] = isprint(b[k]) ? (char)b[k] : '?';
        s->name[k] = 0;
        for (i = 0; i < 6; i++)
            name_at(b, n, 0x14 + i * 0x159 + 2, s->party[i], sizeof s->party[i]);
        if (n > 0x82B)
            s->level = b[0x82A] | b[0x82B] << 8;
    }
    free(b);
    return 1;
}

int saves_list(const char *game, const char *save_dir, SaveSlot *out, int max)
{
    char dir[SET_PATH], path[SET_PATH + 72];
    int n = 0, slot;
    if (!strcmp(game, "eob1")) {
        snprintf(path, sizeof path, "%s/EOBDATA.SAV", save_dir);
        if (is_file(path) && n < max)
            n += read_slot(game, path, 0, &out[n]);
        return n;
    }
    if (!strcmp(game, "eob2")) {
        for (slot = 0; slot < 6 && n < max; slot++) {
            snprintf(path, sizeof path, "%s/EOBDATA%d.SAV", save_dir, slot);
            if (is_file(path))
                n += read_slot(game, path, slot, &out[n]);
        }
        return n;
    }
    /* eob3: a slot whose ITEMS_nn.BIN is there, its title from SAVEGAME.DIR */
    {
        char titles[12][32];
        FILE *f;
        int i;
        memset(titles, 0, sizeof titles);
        slot_dir(game, save_dir, dir, sizeof dir);
        snprintf(path, sizeof path, "%s/SAVEGAME.DIR", dir);
        if ((f = fopen(path, "rb")) != NULL) {
            char line[128];
            for (i = 0; i < 12 && fgets(line, sizeof line, f); i++) {
                line[strcspn(line, "\r\n")] = 0;
                snprintf(titles[i], sizeof titles[i], "%.27s", line);
            }
            fclose(f);
        }
        for (slot = 1; slot < 12 && n < max; slot++) {
            snprintf(path, sizeof path, "%s/ITEMS_%02d.BIN", dir, slot);
            if (!is_file(path))
                continue;
            memset(&out[n], 0, sizeof out[n]);
            out[n].slot = slot;
            out[n].level = -1;
            out[n].size = size_of(path);
            snprintf(out[n].file, sizeof out[n].file, "%s", path);
            snprintf(out[n].name, sizeof out[n].name, "%s", titles[slot]);
            file_time(path, out[n].time, sizeof out[n].time);
            n++;
        }
    }
    return n;
}

/* every save file of the game in from (and its sidecars) copied to to; slot -2 every slot; returns the count */
static int copy_saves(const char *game, const char *from, const char *to, int only_slot, int *failed)
{
    static char names[1024][64];
    char fd[SET_PATH], td[SET_PATH], src[SET_PATH + 72], dst[SET_PATH + 72];
    int n, i, slot, count = 0;
    slot_dir(game, from, fd, sizeof fd);
    slot_dir(game, to, td, sizeof td);
    n = list_dir(fd, names, 1024);
    for (i = 0; i < n; i++) {
        if (!save_file(game, names[i], &slot) || (only_slot != -2 && slot != only_slot))
            continue;
        if (!count)
            make_dirs(td);
        snprintf(src, sizeof src, "%s/%s", fd, names[i]);
        snprintf(dst, sizeof dst, "%s/%s", td, names[i]);
        if (copy_file(src, dst))
            count++;
        else
            (*failed)++;
    }
    /* the automap's sidecars */
    snprintf(fd, sizeof fd, "%s/automap", from);
    snprintf(td, sizeof td, "%s/automap", to);
    n = list_dir(fd, names, 1024);
    for (i = 0; i < n; i++) {
        int s;
        if (sscanf(names[i], "slot_%d.map", &s) != 1 || (only_slot != -2 && s != only_slot))
            continue;
        make_dirs(td);
        snprintf(src, sizeof src, "%s/%s", fd, names[i]);
        snprintf(dst, sizeof dst, "%s/%s", td, names[i]);
        if (!copy_file(src, dst))
            (*failed)++;
    }
    return count;
}

int saves_backup(const char *game, const char *save_dir, const char *backup_root, char *msg, size_t cap)
{
    char dir[SET_PATH], t[32];
    int failed = 0, n;
    stamp(t, sizeof t);
    snprintf(dir, sizeof dir, "%s/%s-%s", backup_root, game, t);
    n = copy_saves(game, save_dir, dir, -2, &failed);
    if (failed) {
        snprintf(msg, cap, "The backup failed: %d files could not be copied to %s.", failed, dir);
        return -1;
    }
    if (!n) {
        snprintf(msg, cap, "There are no saves to back up.");
        return 1;
    }
    snprintf(msg, cap, "%d files backed up to %s.", n, dir);
    return 0;
}

int saves_import(const char *game, const char *from_dir, const char *save_dir, char *msg, size_t cap)
{
    char backup[SET_PATH], note[512];
    int failed = 0, n;
    SaveSlot probe[SAVE_MAX];
    if (!saves_list(game, from_dir, probe, SAVE_MAX)) {
        snprintf(msg, cap, "%s holds no saved games of this game.", from_dir);
        return 1;
    }
    snprintf(backup, sizeof backup, "%s/backup", save_dir);
    note[0] = 0;
    if (saves_backup(game, save_dir, backup, note, sizeof note) < 0) {
        snprintf(msg, cap, "Nothing was imported: %s", note);
        return -1;
    }
    n = copy_saves(game, from_dir, save_dir, -2, &failed);
    if (failed) {
        snprintf(msg, cap, "%d files could not be imported (the saves before are in %s).", failed, backup);
        return -1;
    }
    snprintf(msg, cap, "%d files imported from %s.%s%s", n, from_dir, note[0] && strncmp(note, "There", 5) ? " " : "",
             note[0] && strncmp(note, "There", 5) ? "The saves before were backed up." : "");
    return 0;
}

int saves_export(const char *game, const char *save_dir, const char *to_dir, char *msg, size_t cap)
{
    char keep[SET_PATH], t[32];
    int failed = 0, n;
    SaveSlot probe[SAVE_MAX];
    stamp(t, sizeof t);
    /* what the DOS installation holds goes aside first */
    snprintf(keep, sizeof keep, "%s/eob64-backup-%s", to_dir, t);
    if (saves_list(game, to_dir, probe, SAVE_MAX)) {
        copy_saves(game, to_dir, keep, -2, &failed);
        if (failed) {
            snprintf(msg, cap, "Nothing was exported: the saves in %s could not be put aside.", to_dir);
            return -1;
        }
    }
    n = copy_saves(game, save_dir, to_dir, -2, &failed);
    if (failed) {
        snprintf(msg, cap, "%d files could not be exported to %s.", failed, to_dir);
        return -1;
    }
    if (!n) {
        snprintf(msg, cap, "There are no saves to export.");
        return 1;
    }
    snprintf(msg, cap, "%d files exported to %s.", n, to_dir);
    return 0;
}

int saves_delete(const char *game, const char *save_dir, int slot, char *msg, size_t cap)
{
    static char names[1024][64];
    char dir[SET_PATH], backup[SET_PATH], t[32], path[SET_PATH + 72];
    int failed = 0, n, i, s, removed = 0;
    stamp(t, sizeof t);
    snprintf(backup, sizeof backup, "%s/backup/%s-%s-slot%d", save_dir, game, t, slot);
    if (!copy_saves(game, save_dir, backup, slot, &failed) || failed) {
        snprintf(msg, cap, "Slot %d was not deleted (%s).", slot, failed ? "its backup failed" : "it is empty");
        return -1;
    }
    slot_dir(game, save_dir, dir, sizeof dir);
    n = list_dir(dir, names, 1024);
    for (i = 0; i < n; i++)
        if (save_file(game, names[i], &s) && s == slot) {
            snprintf(path, sizeof path, "%s/%s", dir, names[i]);
            removed += remove(path) == 0;
        }
    snprintf(path, sizeof path, "%s/automap/slot_%02d.map", save_dir, slot);
    remove(path);
    if (!strcmp(game, "eob3")) {        /* its title line in SAVEGAME.DIR emptied */
        char titles[12][64], file[SET_PATH + 16];
        FILE *f;
        int k = 0;
        memset(titles, 0, sizeof titles);
        snprintf(file, sizeof file, "%s/SAVEGAME.DIR", dir);
        if ((f = fopen(file, "rb")) != NULL) {
            while (k < 12 && fgets(titles[k], sizeof titles[k], f)) {
                titles[k][strcspn(titles[k], "\r\n")] = 0;
                k++;
            }
            fclose(f);
            if (slot < 12)
                titles[slot][0] = 0;
            if ((f = fopen(file, "wb")) != NULL) {
                for (k = 0; k < 12; k++)
                    fprintf(f, "%s\r\n", titles[k]);
                fclose(f);
            }
        }
    }
    snprintf(msg, cap, "Slot %d deleted (%d files; a copy is in %s).", slot, removed, backup);
    return 0;
}

int saves_transfer(const char *from_game, const char *from_file, const char *to_save_dir, char *msg, size_t cap)
{
    char dst[SET_PATH + 32], backup[SET_PATH + 64], t[32];
    const char *name;
    long want, n = size_of(from_file);
    if (!strcmp(from_game, "eob1")) {
        name = "EOBDATA.SAV";           /* EOB2's TRANSFER EOB I PARTY reads it (ovl11 transferParty) */
        want = EOB1_SIZE;
    } else if (!strcmp(from_game, "eob2")) {
        name = "TRANSFER.SAV";          /* EOB3's "Summon the Heroes of Darkmoon" reads it (CHARCOPY's copy) */
        want = EOB2_SIZE;
    } else {
        snprintf(msg, cap, "A party moves on from EOB1 or EOB2 only.");
        return -1;
    }
    if (n != want) {
        snprintf(msg, cap, "%s is not a saved game of %s (%ld bytes; a save has %ld).", from_file,
                 !strcmp(from_game, "eob1") ? "Eye of the Beholder" : "Eye of the Beholder II", n, want);
        return -1;
    }
    make_dirs(to_save_dir);
    snprintf(dst, sizeof dst, "%s/%s", to_save_dir, name);
    if (is_file(dst)) {                 /* the file it replaces is kept */
        stamp(t, sizeof t);
        snprintf(backup, sizeof backup, "%s/backup/%s-%s", to_save_dir, t, name);
        snprintf(msg, cap, "%s/backup", to_save_dir);
        make_dirs(msg);
        if (!copy_file(dst, backup)) {
            snprintf(msg, cap, "The transfer was not made: %s could not be kept.", dst);
            return -1;
        }
    }
    if (!copy_file(from_file, dst)) {
        snprintf(msg, cap, "The transfer was not made: %s could not be written.", dst);
        return -1;
    }
    if (!strcmp(from_game, "eob1"))
        snprintf(msg, cap, "The party is ready for Eye of the Beholder II: start a new game there and choose "
                           "TRANSFER EOB I PARTY.");
    else
        snprintf(msg, cap, "The party is ready for Eye of the Beholder III: start a new game there and choose "
                           "Summon the Heroes of Darkmoon.");
    return 0;
}
