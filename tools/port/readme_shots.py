# SPDX-License-Identifier: GPL-3.0-or-later
"""The README's screenshots: the three games and the launcher's four pages, each in its real window with the system's
title bar (Windows only; the windows open on the desktop for the time of the capture).

Usage: python tools/port/readme_shots.py [--out DIR] [games] [launcher]
  (needs Pillow, so without -I; not part of the build or the checks)

games     each game plays a replay's input in a window (the host's free mode, tools/port/run.py's events without the
          end, so the window stays) and the window is captured at the replay's marks: DIR/<game>-<mark>.png.
          EOB1 and EOB2 count PIT ticks of about 874 Hz (AdLib), EOB3 70 Hz ticks.
launcher  the launcher on a settings directory as tools/frontend/launcher_ui.py builds it (its seeded saves), the pages
          chosen by their keys 1-4: DIR/launcher-<page>.png.
DIR defaults to build/readme_shots/; the chosen pictures are copied to docs/images/ by hand. The window's rounded
corners are made transparent. The README's pictures: eob1-dungeon, eob2-refused, eob3-ghosts (v1.0.0) and the
four launcher pages (v1.0.1).
"""
import ctypes, ctypes.wintypes as wt, os, shutil, subprocess, sys, time

from PIL import Image, ImageDraw, ImageGrab

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'aesop'), os.path.join(ROOT, 'tools', 'oracle'),
                os.path.join(ROOT, 'tests')]
EXE = os.path.join(ROOT, 'build', 'port', 'bin', 'eob.exe')
GAMES = (('eob1', 'eob1-combat', 874.0), ('eob2', 'eob2-combat', 874.0), ('eob3', 'eob3-combat', 70.0))

user32 = ctypes.windll.user32
dwm = ctypes.windll.dwmapi
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except OSError:
    user32.SetProcessDPIAware()


def window_of(pid, timeout=20.0):
    found = []
    proc = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)

    def cb(hwnd, _):
        p = wt.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and user32.IsWindowVisible(hwnd) and user32.GetWindowTextLengthW(hwnd):
            found.append(hwnd)
        return True
    end = time.time() + timeout
    while time.time() < end:
        found.clear()
        user32.EnumWindows(proc(cb), 0)
        if found:
            return found[0]
        time.sleep(0.2)
    raise SystemExit('readme_shots: no window of process %d' % pid)


def front(hwnd):
    user32.ShowWindow(hwnd, 9)
    # Windows lets a process take the foreground after a key of its own
    user32.keybd_event(0x12, 0, 0, 0)
    user32.keybd_event(0x12, 0, 2, 0)
    user32.SetForegroundWindow(hwnd)
    time.sleep(0.4)


def rounded(im, radius):
    """the window's rounded corners (Windows 11) transparent, not the desktop behind them; the frame's outer pixel,
    which lets the desktop through, cut off"""
    im = im.crop((1, 1, im.width - 1, im.height - 1))
    k = 4
    mask = Image.new('L', (im.width * k, im.height * k), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width * k - 1, im.height * k - 1), radius * k, fill=255)
    im = im.convert('RGBA')
    im.putalpha(mask.resize(im.size, Image.LANCZOS))
    return im


def grab(hwnd, path):
    front(hwnd)
    r = wt.RECT()
    dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(r), ctypes.sizeof(r))   # DWMWA_EXTENDED_FRAME_BOUNDS
    scale = user32.GetDpiForWindow(hwnd) / 96.0
    im = ImageGrab.grab((r.left, r.top, r.right, r.bottom), all_screens=True)
    rounded(im, round(8 * scale) - 1).save(path, optimize=True)
    print('  %s (%dx%d)' % (os.path.relpath(path, ROOT), r.right - r.left, r.bottom - r.top))


def key(vk):
    user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    user32.keybd_event(vk, 0, 2, 0)
    time.sleep(0.6)


def games(out):
    import replay as rp
    import run as portrun
    import hostrun
    for game, name, hz in GAMES:
        path = os.path.join(ROOT, 'tests', 'replays', name + '.txt')
        r = rp.load(path)
        work = os.path.join(out, 'run-' + name)
        shutil.rmtree(work, ignore_errors=True)
        if game == 'eob3':
            os.makedirs(work)
            ev = [l for l in hostrun.events(path) if not l.endswith(' end')]
            cmd = [EXE, '--play', 'eob3', '--save', os.path.join(work, 'save')]
        else:
            cmd = portrun.host_command(r, work)
            ev = [l for l in portrun.events_text(r).splitlines() if not l.endswith(' end')]
        evp = os.path.join(work, 'events.txt')
        with open(evp, 'w', newline='\n') as f:
            f.write('\n'.join(ev) + '\n')
        cmd += ['--events', evp]
        marks = [(t, a[0]) for t, _s, k, a in r.events if k == 'mark']
        print('%s: %s, marks %s' % (game, name, ' '.join(m for _, m in marks)))
        p = subprocess.Popen(cmd, cwd=work, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            hwnd = window_of(p.pid)
            t0 = time.time()
            for tick, mark in marks:
                wait = t0 + tick / hz + 1.5 - time.time()
                if wait > 0:
                    time.sleep(wait)
                grab(hwnd, os.path.join(out, '%s-%s.png' % (game, mark)))
        finally:
            p.kill()


def launcher(out):
    sys.path.insert(0, os.path.join(ROOT, 'tools', 'frontend'))
    import launcher_ui
    base = os.path.join(out, 'launcher')
    shutil.rmtree(base, ignore_errors=True)
    work = launcher_ui.setup(base)          # its settings: the three working copies, the seeded saves
    p = subprocess.Popen([EXE, '--settings-dir', work], cwd=work)
    try:
        hwnd = window_of(p.pid)
        time.sleep(1.5)
        for vk, page in ((0x31, 'games'), (0x32, 'settings'), (0x33, 'saves'), (0x34, 'transfer')):
            front(hwnd)
            key(vk)
            grab(hwnd, os.path.join(out, 'launcher-%s.png' % page))
    finally:
        p.kill()


def main(argv):
    out = os.path.join(ROOT, 'build', 'readme_shots')
    if '--out' in argv:
        i = argv.index('--out')
        out = os.path.abspath(argv[i + 1])
        del argv[i:i + 2]
    os.makedirs(out, exist_ok=True)
    what = argv or ['games', 'launcher']
    if 'launcher' in what:
        launcher(out)
    if 'games' in what:
        games(out)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
