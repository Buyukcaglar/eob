/* SPDX-License-Identifier: GPL-3.0-or-later */
/* eob.c: the one executable's entry (docs/9b-phase7.md section 4.1).

   Usage: eob                               the launcher (src/frontend/launcher.c)
          eob --play eob1|eob2 [options]    the Westwood host (src/platform/host/main.c, ww_main)
          eob --play eob3 [options]         the AESOP host (src/platform/host/eob3_main.c, aesop_main)
          eob --play eob3pc [options]       CHGEN.EXE alone on the Westwood host (the check against the oracle)
          eob --detect DIR...               what each directory holds (src/frontend/detect.c)
   The options after the game are the host's own (main.c and eob3_main.c list them); an option with its value may
   also be one argument, --game=DIR (game launchers such as RecompLauncher drop an argument whose folder the player
   did not choose, so that the game's folder comes from eob.ini).

   On Windows the executable is a program of the Windows subsystem (tools/port/build.py, native.link_exe gui): a
   double click, a shortcut or the launcher starting a game opens no console window. What it prints still arrives:
   output that is redirected (a pipe or a file, as the tools and the tests do) is written there as before, and
   started from a console without redirection it writes to that console (a shell does not wait for a program of
   this kind: `start /wait eob --detect DIR` in cmd, `eob --detect DIR | Out-Host` in PowerShell). */
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <io.h>
#endif
#include "games.h"
#include "frontend.h"

int ww_main(const char *game, int argc, char **argv);
int aesop_main(int argc, char **argv);

static int usage(void)
{
    fprintf(stderr, "usage: eob [--play eob1|eob2|eob3|eob3pc [host options...]] [--detect DIR...]\n");
    return 2;
}

#ifdef _WIN32
/* stdout and stderr that lead nowhere (no pipe, no file) go to the console of the process that started us, when it
   has one */
static void use_parent_console(void)
{
    int out = _fileno(stdout) < 0 || _get_osfhandle(_fileno(stdout)) == -1;
    int err = _fileno(stderr) < 0 || _get_osfhandle(_fileno(stderr)) == -1;
    if ((!out && !err) || !AttachConsole(ATTACH_PARENT_PROCESS))
        return;
    if (out && freopen("CONOUT$", "w", stdout))
        setvbuf(stdout, NULL, _IONBF, 0);
    if (err && freopen("CONOUT$", "w", stderr))
        setvbuf(stderr, NULL, _IONBF, 0);
}
#endif

/* --name=value as the two arguments --name value */
static char **split_options(int *argc, char **argv)
{
    static char *out[256];
    int i, n = 0;
    for (i = 0; i < *argc && n < 254; i++) {
        char *eq = argv[i][0] == '-' && argv[i][1] == '-' ? strchr(argv[i], '=') : NULL;
        if (eq) {
            *eq = 0;
            out[n++] = argv[i];
            out[n++] = eq + 1;
        } else
            out[n++] = argv[i];
    }
    if (i < *argc)
        return argv;                    /* too many to split: as given */
    out[n] = NULL;
    *argc = n;
    return out;
}

int main(int argc, char **argv)
{
#ifdef _WIN32
    use_parent_console();
#endif
    if (argc >= 3 && !strcmp(argv[1], "--play")) {
        argv = split_options(&argc, argv);
        const char *g = argv[2];
        argv[2] = argv[0];              /* the host sees its options after its own name */
        if (!strcmp(g, "eob1") || !strcmp(g, "eob2"))
            return ww_main(g, argc - 2, argv + 2);
        if (!strcmp(g, "eob3pc"))
            return ww_main("eob3", argc - 2, argv + 2);
        if (!strcmp(g, "eob3"))
            return aesop_main(argc - 2, argv + 2);
        fprintf(stderr, "eob: unknown game %s\n", g);
        return usage();
    }
    if (argc >= 2 && !strcmp(argv[1], "--detect"))
        return detect_main(argc - 2, argv + 2);
    if (argc >= 2 && strncmp(argv[1], "--launcher", 10) && strcmp(argv[1], "--settings-dir"))
        return usage();
    return launcher_main(argc - 1, argv + 1);
}
