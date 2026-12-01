/* SPDX-License-Identifier: GPL-3.0-or-later */
/* win_chrome.c: the host window's Windows chrome (docs/98-phase4.md section 4.3), after the owner's Civ64 port
   (Civ1RE claude/port/platform/win32/host_win32.c), the owner's direction of 2026-11-13: "All games executables
   shall have Civ64 project style about dialog and their host window shall conform OS theme".

   The theme: the host window's title bar, its system menu and the About box are dark when the system's app mode is
   dark (HKCU ...\Themes\Personalize, AppsUseLightTheme 0) and light otherwise; a change of the preference
   (WM_SETTINGCHANGE "ImmersiveColorSet") applies at once. The title bar is DWM's documented
   DWMWA_USE_IMMERSIVE_DARK_MODE (20; 19 before Windows 10 build 18985); the menus use uxtheme's undocumented
   ordinals (135 SetPreferredAppMode, 133 AllowDarkModeForWindow, 104 RefreshImmersiveColorPolicyState,
   136 FlushMenuThemes), only from build 18362 (1903) on and only when all four are exported.

   The About box: the system menu's "About..." above Close. The executable's icon, the lines of Civ64's box, the
   repository link (opened in the default browser), and the licences: this port's own code under the GNU GPL 3 or
   later, the note that the original game and the code derived from it are not part of it, SDL3 (zlib licence),
   Nuked-OPL3 (GNU LGPL 2.1), the launcher's typeface Source Sans 3 (SIL Open Font License 1.1) and its rasteriser
   stb_truetype; the licences' texts from the executable's resources (RCDATA 2-5, written by tools/port/build.py).
   The game waits while the box is open (the window's thread runs the box). */
#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <dwmapi.h>
#include <shellapi.h>
#include <uxtheme.h>
#include <vssym32.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../../frontend/games.h"
#ifndef PORT_VERSION
#define PORT_VERSION "0.0.0"
#endif
#define WIDE_(s) L##s
#define WIDE(s) WIDE_(s)

#define IDM_ABOUT 0x0110                /* a system-menu command: a multiple of 16 below 0xF000 */
#define IDM_IMPORT 0x0120               /* eob3: "Import EOB II Party..." (eob3_main.c) */
void chrome_import(void);
static const char *g_game = "launcher"; /* the game the window shows (chrome_set_game) */
#define IDC_ABOUT_ICON 201
#define IDC_ABOUT_LINK 202
#define IDC_ABOUT_LICENSE 203
#define ABOUT_URL L"https://github.com/Buyukcaglar/eob"
#define RES_GPL 2
#define RES_LGPL 3
#define RES_SDL 4
#define RES_OFL 5

#define THEME_DARK_BG RGB(32, 32, 32)          /* the About box's background */
#define THEME_DARK_FIELD RGB(43, 43, 43)       /* its licence text's */
#define THEME_DARK_TEXT RGB(255, 255, 255)
#define THEME_DARK_LINK RGB(96, 205, 255)      /* a link's blue on dark */

typedef int(WINAPI *ThemeModeFn)(int);
typedef BOOL(WINAPI *ThemeWindowFn)(HWND, BOOL);
typedef void(WINAPI *ThemeVoidFn)(void);
static ThemeModeFn g_ux_mode;
static ThemeWindowFn g_ux_window;
static ThemeVoidFn g_ux_refresh;
static ThemeVoidFn g_ux_flush;
static int g_ux_tried;
static DWORD g_os_build;
static int g_dark;
static HWND g_hwnd;
static WNDPROC g_old_proc;
static int g_about_dark;
static HBRUSH g_about_bg, g_about_field;
static wchar_t *g_about_text;

/* ---- the theme -------------------------------------------------------------------------------------------- */
static DWORD os_build(void)
{
    typedef LONG(WINAPI * VersionFn)(OSVERSIONINFOW *);
    OSVERSIONINFOW v;
    HMODULE nt = GetModuleHandleW(L"ntdll.dll");
    VersionFn fn = nt != NULL ? (VersionFn)(void *)GetProcAddress(nt, "RtlGetVersion") : NULL;
    memset(&v, 0, sizeof v);
    v.dwOSVersionInfoSize = sizeof v;
    if (fn == NULL || fn(&v) != 0 || v.dwMajorVersion < 10u)
        return 0u;
    return v.dwBuildNumber;
}

static void theme_load(void)
{
    HMODULE ux;
    if (g_ux_tried)
        return;
    g_ux_tried = 1;
    g_os_build = os_build();
    if (g_os_build < 18362u || (ux = LoadLibraryExW(L"uxtheme.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32)) == NULL)
        return;
    g_ux_mode = (ThemeModeFn)(void *)GetProcAddress(ux, MAKEINTRESOURCEA(135));
    g_ux_window = (ThemeWindowFn)(void *)GetProcAddress(ux, MAKEINTRESOURCEA(133));
    g_ux_refresh = (ThemeVoidFn)(void *)GetProcAddress(ux, MAKEINTRESOURCEA(104));
    g_ux_flush = (ThemeVoidFn)(void *)GetProcAddress(ux, MAKEINTRESOURCEA(136));
    if (g_ux_mode == NULL || g_ux_window == NULL || g_ux_refresh == NULL || g_ux_flush == NULL) {
        g_ux_mode = NULL;
        g_ux_window = NULL;
        g_ux_refresh = NULL;
        g_ux_flush = NULL;
    }
}

/* 1 when the windows shall be dark: the system's app mode (light when it records none) */
static int theme_wanted(void)
{
    DWORD v = 1u, n = sizeof v;
    if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                     L"AppsUseLightTheme", RRF_RT_REG_DWORD, NULL, &v, &n) != ERROR_SUCCESS)
        return 0;
    return v == 0u;
}

/* 1 for the WM_SETTINGCHANGE that reports a change of the colour preference */
static int theme_setting(LPARAM l)
{
    return l != 0 && CompareStringOrdinal((LPCWCH)l, -1, L"ImmersiveColorSet", -1, TRUE) == CSTR_EQUAL;
}

/* one window's title bar (and its controls' dark themes, AllowDarkModeForWindow) */
static void theme_window(HWND h, int dark)
{
    BOOL on = dark ? TRUE : FALSE;
    theme_load();
    if (g_ux_window != NULL)
        (void)g_ux_window(h, on);
    if (g_os_build >= 17763u)
        (void)DwmSetWindowAttribute(h, g_os_build >= 18985u ? 20u : 19u, &on, sizeof on);
}

/* the preference again: the menus' mode, the host window's title bar (redraw: its frame at once) */
static void theme_apply(int redraw)
{
    theme_load();
    g_dark = theme_wanted();
    if (g_ux_mode != NULL) {
        (void)g_ux_mode(g_dark ? 2 : 3);       /* ForceDark, ForceLight: the menus as the title */
        g_ux_refresh();
        g_ux_flush();
    }
    if (g_hwnd != NULL) {
        theme_window(g_hwnd, g_dark);
        if (redraw)
            (void)SetWindowPos(g_hwnd, NULL, 0, 0, 0, 0,
                               SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }
}

/* ---- the About box ---------------------------------------------------------------------------------------- */
static const wchar_t g_license[] =
    L"GNU General Public License, version 3 or later\r\n\r\n"
    L"Copyright (c) 2026 Onur BUYUKCAGLAR\r\n\r\n"
    L"This program is free software: you can redistribute it and/or modify it under the terms of the GNU General "
    L"Public License as published by the Free Software Foundation, either version 3 of the License, or (at your "
    L"option) any later version.\r\n\r\n"
    L"This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without even the "
    L"implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General Public License "
    L"(below) for more details.\r\n\r\n"
    L"The licence covers this port's own code (Eye of the Beholder Trilogy 64bit: the platform layer, the front end and the "
    L"tools). Eye of the Beholder, Eye of the Beholder II: The Legend of Darkmoon and Eye of the Beholder III: Assault "
    L"on Myth Drannor, their data and the code derived from their programs are the work of their rights holders and "
    L"not part of it; the game's files come from your own copy of the game.\r\n\r\n"
    L"Third-party components:\r\n\r\n"
    L"SDL 3 (https://libsdl.org), under the zlib licence (below).\r\n\r\n"
    L"Nuked-OPL3, Copyright (C) 2013-2020 Nuke.YKT (https://github.com/nukeykt/Nuked-OPL3), under the GNU Lesser "
    L"General Public License 2.1 or later (below).\r\n\r\n"
    L"Source Sans 3, Copyright 2010-2022 Adobe (https://github.com/adobe-fonts/source-sans), the launcher's typeface, "
    L"under the SIL Open Font License 1.1 (below).\r\n\r\n"
    L"stb_truetype by Sean Barrett (https://github.com/nothings/stb), which draws it, public domain or MIT "
    L"licence.\r\n\r\n";

/* text resource n of the executable as wide text: CRLF line ends, the page breaks (form feeds) left out */
static size_t res_text(int n, wchar_t *out, size_t cap)
{
    HMODULE m = GetModuleHandleW(NULL);
    HRSRC r = FindResourceW(m, MAKEINTRESOURCEW(n), MAKEINTRESOURCEW(10));   /* RT_RCDATA */
    HGLOBAL g = r != NULL ? LoadResource(m, r) : NULL;
    const unsigned char *t = g != NULL ? (const unsigned char *)LockResource(g) : NULL;
    DWORD len = r != NULL ? SizeofResource(m, r) : 0u, i;
    size_t k = 0;
    if (t == NULL)
        return 0;
    for (i = 0; i < len && k + 2 < cap; i++) {
        if (t[i] == '\f' || t[i] == '\r')
            continue;
        if (t[i] == '\n')
            out[k++] = L'\r';
        out[k++] = (wchar_t)t[i];
    }
    return k;
}

static const wchar_t *about_text(void)
{
    static const wchar_t sep[] = L"\r\n\r\n------------------------------------------------------------\r\n\r\n";
    size_t cap = 200000, k;
    if (g_about_text != NULL)
        return g_about_text;
    g_about_text = (wchar_t *)malloc(cap * sizeof(wchar_t));
    if (g_about_text == NULL)
        return g_license;
    k = wcslen(g_license);
    memcpy(g_about_text, g_license, k * sizeof(wchar_t));
    k += res_text(RES_GPL, g_about_text + k, cap - k);
    memcpy(g_about_text + k, sep, sizeof sep - sizeof(wchar_t));
    k += wcslen(sep);
    k += res_text(RES_SDL, g_about_text + k, cap - k);
    memcpy(g_about_text + k, sep, sizeof sep - sizeof(wchar_t));
    k += wcslen(sep);
    k += res_text(RES_LGPL, g_about_text + k, cap - k);
    memcpy(g_about_text + k, sep, sizeof sep - sizeof(wchar_t));
    k += wcslen(sep);
    k += res_text(RES_OFL, g_about_text + k, cap - k);
    g_about_text[k] = L'\0';
    return g_about_text;
}

/* the About box in the preference's mode: its title bar, the licence's scroll bar and the button */
static void about_theme(HWND dlg)
{
    HWND c = GetDlgItem(dlg, IDC_ABOUT_LICENSE);
    g_about_dark = theme_wanted();
    theme_window(dlg, g_about_dark);
    if (c != NULL) {
        if (g_ux_window != NULL)
            (void)g_ux_window(c, g_about_dark ? TRUE : FALSE);
        (void)SetWindowTheme(c, g_about_dark ? L"DarkMode_Explorer" : NULL, NULL);
        (void)SendMessageW(c, WM_THEMECHANGED, 0u, 0);
    }
    if ((c = GetDlgItem(dlg, IDOK)) != NULL)
        (void)InvalidateRect(c, NULL, TRUE);
}

/* The OK button, owner-drawn: no theme of this Windows draws a dark push button. Light: the system's themed push
   button, else the classic one; dark: a flat face with a lighter border, the accent's blue when it has the focus. */
static void about_button(const DRAWITEMSTRUCT *di)
{
    RECT r = di->rcItem;
    wchar_t text[32];
    int pressed = (di->itemState & ODS_SELECTED) != 0u;
    int focus = (di->itemState & ODS_FOCUS) != 0u;
    HFONT font = (HFONT)SendMessageW(di->hwndItem, WM_GETFONT, 0u, 0);
    HGDIOBJ old = font != NULL ? SelectObject(di->hDC, font) : NULL;
    text[0] = L'\0';
    (void)GetWindowTextW(di->hwndItem, text, (int)(sizeof text / sizeof text[0]));
    if (g_about_dark) {
        HBRUSH face = CreateSolidBrush(pressed ? RGB(45, 45, 45) : RGB(60, 60, 60));
        HBRUSH edge = CreateSolidBrush(focus ? THEME_DARK_LINK : RGB(100, 100, 100));
        if (g_about_bg != NULL)
            (void)FillRect(di->hDC, &r, g_about_bg);
        if (face != NULL) {
            (void)FillRect(di->hDC, &r, face);
            (void)DeleteObject(face);
        }
        if (edge != NULL) {
            (void)FrameRect(di->hDC, &r, edge);
            (void)DeleteObject(edge);
        }
        (void)SetTextColor(di->hDC, THEME_DARK_TEXT);
    } else {
        HTHEME th = OpenThemeData(di->hwndItem, L"BUTTON");
        if (th != NULL) {
            (void)FillRect(di->hDC, &r, GetSysColorBrush(COLOR_BTNFACE));
            (void)DrawThemeBackground(th, di->hDC, BP_PUSHBUTTON, pressed ? PBS_PRESSED : PBS_DEFAULTED, &r, NULL);
            (void)CloseThemeData(th);
        } else {
            (void)DrawFrameControl(di->hDC, &r, DFC_BUTTON, DFCS_BUTTONPUSH | (pressed ? DFCS_PUSHED : 0u));
        }
        (void)SetTextColor(di->hDC, GetSysColor(COLOR_BTNTEXT));
        if (focus && (di->itemState & ODS_NOFOCUSRECT) == 0u) {
            RECT f = r;
            (void)InflateRect(&f, -3, -3);
            (void)DrawFocusRect(di->hDC, &f);
        }
    }
    (void)SetBkMode(di->hDC, TRANSPARENT);
    if (pressed)
        (void)OffsetRect(&r, 1, 1);
    (void)DrawTextW(di->hDC, text, -1, &r, DT_CENTER | DT_VCENTER | DT_SINGLELINE |
                                               ((di->itemState & ODS_NOACCEL) != 0u ? DT_HIDEPREFIX : 0u));
    if (old != NULL)
        (void)SelectObject(di->hDC, old);
}

static INT_PTR CALLBACK about_proc(HWND dlg, UINT msg, WPARAM w, LPARAM l)
{
    switch (msg) {
    case WM_INITDIALOG: {
        /* the game's icon as high as the three lines beside it (31 dialog units, whatever the display's scale) */
        RECT r = {0, 0, 0, 31};
        HWND ic = GetDlgItem(dlg, IDC_ABOUT_ICON);
        HICON icon;
        int side;
        (void)MapDialogRect(dlg, &r);
        side = r.bottom < 32 ? 32 : (int)r.bottom;
        icon = (HICON)LoadImageW(GetModuleHandleW(NULL), MAKEINTRESOURCEW(game_icon(g_game)), IMAGE_ICON, side, side,
                                 0);
        if (icon != NULL) {
            (void)SendMessageW(ic, STM_SETICON, (WPARAM)icon, 0);
            (void)SetWindowPos(ic, NULL, 0, 0, side, side, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
        }
        (void)SendDlgItemMessageW(dlg, IDC_ABOUT_LICENSE, EM_SETLIMITTEXT, 0u, 0);
        (void)SetDlgItemTextW(dlg, IDC_ABOUT_LICENSE, about_text());
        g_about_bg = CreateSolidBrush(THEME_DARK_BG);
        g_about_field = CreateSolidBrush(THEME_DARK_FIELD);
        about_theme(dlg);
        (void)SetFocus(GetDlgItem(dlg, IDOK));
        return FALSE;                          /* the focus was set */
    }
    case WM_DESTROY:
        if (g_about_bg != NULL) {
            (void)DeleteObject(g_about_bg);
            g_about_bg = NULL;
        }
        if (g_about_field != NULL) {
            (void)DeleteObject(g_about_field);
            g_about_field = NULL;
        }
        break;
    case WM_SETTINGCHANGE:
        if (theme_setting(l)) {
            about_theme(dlg);
            (void)RedrawWindow(dlg, NULL, NULL, RDW_INVALIDATE | RDW_ERASE | RDW_FRAME | RDW_ALLCHILDREN);
        }
        break;
    case WM_DRAWITEM:
        if (w == IDOK) {
            about_button((const DRAWITEMSTRUCT *)l);
            return TRUE;
        }
        break;
    case WM_CTLCOLORDLG:
        if (g_about_dark && g_about_bg != NULL)
            return (INT_PTR)g_about_bg;
        break;
    case WM_CTLCOLORSTATIC: {
        int dark = g_about_dark && g_about_bg != NULL && g_about_field != NULL;
        if ((HWND)l == GetDlgItem(dlg, IDC_ABOUT_LINK)) {
            (void)SetTextColor((HDC)w, dark ? THEME_DARK_LINK : RGB(0, 0, 204));   /* a link's blue */
            (void)SetBkMode((HDC)w, TRANSPARENT);
            return (INT_PTR)(dark ? g_about_bg : GetSysColorBrush(COLOR_BTNFACE));
        }
        if (dark) {                            /* the labels, the icon and the read-only licence */
            int field = (HWND)l == GetDlgItem(dlg, IDC_ABOUT_LICENSE);
            (void)SetTextColor((HDC)w, THEME_DARK_TEXT);
            (void)SetBkColor((HDC)w, field ? THEME_DARK_FIELD : THEME_DARK_BG);
            return (INT_PTR)(field ? g_about_field : g_about_bg);
        }
        break;
    }
    case WM_SETCURSOR:
        if ((HWND)w == GetDlgItem(dlg, IDC_ABOUT_LINK)) {
            (void)SetCursor(LoadCursorW(NULL, MAKEINTRESOURCEW(32649)));   /* IDC_HAND */
            SetWindowLongPtrW(dlg, DWLP_MSGRESULT, TRUE);
            return TRUE;
        }
        break;
    case WM_COMMAND:
        if (LOWORD(w) == IDC_ABOUT_LINK && HIWORD(w) == STN_CLICKED) {
            (void)ShellExecuteW(dlg, L"open", ABOUT_URL, NULL, NULL, SW_SHOWNORMAL);
            return TRUE;
        }
        if (LOWORD(w) == IDOK || LOWORD(w) == IDCANCEL) {
            EndDialog(dlg, 1);
            return TRUE;
        }
        break;
    default:
        break;
    }
    return FALSE;
}

/* DLGTEMPLATE builder: WORD-aligned header, DWORD-aligned items */
typedef struct Tmpl {
    WORD buf[512];
    size_t n;
} Tmpl;

static void t_word(Tmpl *t, WORD w)
{
    if (t->n < 512u)
        t->buf[t->n++] = w;
}

static void t_str(Tmpl *t, const wchar_t *s)
{
    do
        t_word(t, (WORD)*s);
    while (*s++ != L'\0');
}

static void t_align(Tmpl *t)
{
    if ((t->n & 1u) != 0u)
        t_word(t, 0);
}

static void t_item(Tmpl *t, DWORD style, short x, short y, short cx, short cy, WORD id, WORD cls,
                   const wchar_t *text)
{
    t_align(t);
    t_word(t, LOWORD(style));
    t_word(t, HIWORD(style));
    t_word(t, 0);
    t_word(t, 0);                              /* dwExtendedStyle */
    t_word(t, (WORD)x);
    t_word(t, (WORD)y);
    t_word(t, (WORD)cx);
    t_word(t, (WORD)cy);
    t_word(t, id);
    t_word(t, 0xFFFF);
    t_word(t, cls);
    t_str(t, text);
    t_word(t, 0);                              /* no creation data */
}

/* the About box, modal over the host window */
static void about_box(void)
{
    wchar_t title[200];
    char text[200];
    Tmpl t;
    snprintf(text, sizeof text, "About %s v%s", game_caption(g_game), PORT_VERSION);
    if (!MultiByteToWideChar(CP_UTF8, 0, text, -1, title, 200))
        title[0] = 0;
    DWORD style = DS_MODALFRAME | DS_SETFONT | DS_CENTER | WS_POPUP | WS_CAPTION | WS_SYSMENU;
    memset(&t, 0, sizeof t);
    t_word(&t, LOWORD(style));
    t_word(&t, HIWORD(style));
    t_word(&t, 0);
    t_word(&t, 0);
    t_word(&t, 7);                             /* items */
    t_word(&t, 0);
    t_word(&t, 0);
    t_word(&t, 260);
    t_word(&t, 196);
    t_word(&t, 0);                             /* no menu */
    t_word(&t, 0);                             /* the dialog class */
    t_str(&t, title);
    t_word(&t, 9);
    t_str(&t, L"Segoe UI");
    /* the icon's size is set in pixels when the box opens (about_proc); the lines start right of it */
    t_item(&t, WS_CHILD | WS_VISIBLE | SS_ICON, 10, 10, 34, 31, IDC_ABOUT_ICON, 0x0082, L"");
    t_item(&t, WS_CHILD | WS_VISIBLE | SS_LEFT, 52, 10, 198, 9, 0xFFFF, 0x0082,
           L"64bit version by Onur BUYUKCAGLAR");
    t_item(&t, WS_CHILD | WS_VISIBLE | SS_LEFT, 52, 21, 198, 9, 0xFFFF, 0x0082,
           L"with Anthropic Claude AI assistance");
    t_item(&t, WS_CHILD | WS_VISIBLE | WS_TABSTOP | SS_LEFT | SS_NOTIFY, 52, 32, 198, 9, IDC_ABOUT_LINK, 0x0082,
           ABOUT_URL);
    t_item(&t, WS_CHILD | WS_VISIBLE | SS_LEFT, 10, 48, 240, 9, 0xFFFF, 0x0082, L"Licenses:");
    t_item(&t, WS_CHILD | WS_VISIBLE | WS_BORDER | WS_VSCROLL | ES_MULTILINE | ES_READONLY | ES_AUTOVSCROLL, 10, 59,
           240, 108, IDC_ABOUT_LICENSE, 0x0081, L"");
    /* owner-drawn (about_button); Enter still chooses it: without a default push button the dialog manager's
       default is IDOK */
    t_item(&t, WS_CHILD | WS_VISIBLE | WS_TABSTOP | BS_OWNERDRAW, 200, 174, 50, 15, IDOK, 0x0080, L"OK");
    (void)DialogBoxIndirectParamW(GetModuleHandleW(NULL), (LPCDLGTEMPLATEW)t.buf, g_hwnd, about_proc, 0);
}

/* ---- the host window ---------------------------------------------------------------------------------------- */
static LRESULT CALLBACK host_proc(HWND h, UINT msg, WPARAM w, LPARAM l)
{
    if (msg == WM_SYSCOMMAND && (w & 0xFFF0u) == IDM_ABOUT) {
        about_box();
        return 0;
    }
    if (msg == WM_SYSCOMMAND && (w & 0xFFF0u) == IDM_IMPORT && !strcmp(g_game, "eob3")) {
        chrome_import();
        return 0;
    }
    if (msg == WM_SETTINGCHANGE && theme_setting(l))
        theme_apply(1);
    return CallWindowProcW(g_old_proc, h, msg, w, l);
}

/* the game the next window shows: its About box's title and icon, eob3's import command */
void chrome_set_game(const char *id)
{
    g_game = id;
}

/* before the window exists: the menus' mode */
void chrome_preinit(void)
{
    theme_apply(0);
}

/* the SDL window's HWND: its theme, "About..." above Close in its system menu, the hook for both */
void chrome_init(void *hwnd)
{
    HMENU m;
    int i, n;
    g_hwnd = (HWND)hwnd;
    if (g_hwnd == NULL)
        return;
    theme_apply(1);
    {                                   /* the game's icon in the title bar and the task bar */
        HMODULE mod = GetModuleHandleW(NULL);
        HICON big = (HICON)LoadImageW(mod, MAKEINTRESOURCEW(game_icon(g_game)), IMAGE_ICON,
                                      GetSystemMetrics(SM_CXICON), GetSystemMetrics(SM_CYICON), 0);
        HICON little = (HICON)LoadImageW(mod, MAKEINTRESOURCEW(game_icon(g_game)), IMAGE_ICON,
                                        GetSystemMetrics(SM_CXSMICON), GetSystemMetrics(SM_CYSMICON), 0);
        if (big != NULL)
            (void)SendMessageW(g_hwnd, WM_SETICON, ICON_BIG, (LPARAM)big);
        if (little != NULL)
            (void)SendMessageW(g_hwnd, WM_SETICON, ICON_SMALL, (LPARAM)little);
    }
    m = GetSystemMenu(g_hwnd, FALSE);
    if (m != NULL) {
        n = GetMenuItemCount(m);
        for (i = 0; i < n && GetMenuItemID(m, i) != SC_CLOSE; i++)
            ;
        if (i < n) {
            if (!strcmp(g_game, "eob3"))
                (void)InsertMenuW(m, (UINT)i++, MF_BYPOSITION | MF_STRING, IDM_IMPORT,
                                  L"Import EOB II Party...\tCtrl+I");
            (void)InsertMenuW(m, (UINT)i, MF_BYPOSITION | MF_STRING, IDM_ABOUT, L"About...");
            (void)InsertMenuW(m, (UINT)i + 1u, MF_BYPOSITION | MF_SEPARATOR, 0u, NULL);
        } else {
            if (!strcmp(g_game, "eob3"))
                (void)AppendMenuW(m, MF_STRING, IDM_IMPORT, L"Import EOB II Party...\tCtrl+I");
            (void)AppendMenuW(m, MF_SEPARATOR, 0u, NULL);
            (void)AppendMenuW(m, MF_STRING, IDM_ABOUT, L"About...");
        }
    }
    g_old_proc = (WNDPROC)SetWindowLongPtrW(g_hwnd, GWLP_WNDPROC, (LONG_PTR)host_proc);
}
#endif
