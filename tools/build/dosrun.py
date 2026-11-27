# SPDX-License-Identifier: GPL-3.0-or-later
"""Run DOS commands with an original toolchain in headless DOSBox-X (docs/96-phase2.md WP3, Phase 3).

Usage: python -I tools/build/dosrun.py <work dir> <toolchain> <command>... [--timeout S]

The work dir is mounted as C: (the commands run there), the toolchain's directory as D: and put on the PATH:
  tcpp100  tools/external/tcpp-1.00/TC          (Turbo C++ 1.00: EOB1)
  bcpp20   tools/external/bcpp-2.0/BORLANDC      (Borland C++ 2.0: EOB2)
  bcpp31   tools/external/bcpp-3.1/BORLANDC      (Borland C++ 3.1: EOB3's CHGEN)
Each command's output is appended to C:\\DOSRUN.LOG after a line '#DOSRUN <n>' (split() takes it apart), and
the log is printed at the end. DOSBox-X runs without a window
(SDL's dummy drivers), fast (cycles=max) and exits after the last command. Only tools from tools/external run:
never a game executable.
"""
import os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
DOSBOX = os.path.join(ROOT, 'tools', 'external', 'dosbox-x-2026.10.01', 'bin', 'x64', 'Release', 'dosbox-x.exe')
TOOLCHAINS = {
    'tcpp100': os.path.join(ROOT, 'tools', 'external', 'tcpp-1.00', 'TC'),
    'bcpp20': os.path.join(ROOT, 'tools', 'external', 'bcpp-2.0', 'BORLANDC'),
    'bcpp31': os.path.join(ROOT, 'tools', 'external', 'bcpp-3.1', 'BORLANDC'),
}
CONF = """[sdl]
output=surface
[dosbox]
machine=svga_s3
memsize=16
[cpu]
core=normal
cycles=max
[dos]
ems=true
xms=true
[mixer]
nosound=true
[autoexec]
mount c "{work}"
mount d "{tools}"
c:
set PATH=D:\\BIN;Z:\\
{commands}
exit
"""


def run(work, toolchain, commands, timeout=120):
    work = os.path.abspath(work)
    tools = TOOLCHAINS[toolchain]
    log = os.path.join(work, 'DOSRUN.LOG')
    if os.path.exists(log):
        os.remove(log)
    lines = []
    for i, c in enumerate(commands):
        lines.append('echo %s %d >> C:\\DOSRUN.LOG' % (MARK, i))   # split() finds each command's output by it
        lines.append('%s >> C:\\DOSRUN.LOG' % c)
    conf = os.path.join(work, 'dosrun.conf')
    with open(conf, 'w', encoding='ascii', newline='\r\n') as fh:
        fh.write(CONF.format(work=work, tools=tools, commands='\n'.join(lines)))
    env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')
    subprocess.run([DOSBOX, '-conf', conf, '-fastlaunch', '-nomenu', '-nogui', '-exit', '-time-limit', str(timeout)],
                   env=env, capture_output=True, timeout=timeout + 30)
    if os.path.exists(log):
        with open(log, encoding='latin-1') as fh:
            return fh.read()
    return ''


MARK = '#DOSRUN'


def split(text, n):
    """The output of each of the n commands of a run() log: [str] (empty for a command that did not run)."""
    out = [[] for _ in range(n)]
    cur = None
    for line in text.splitlines():
        f = line.split()
        if len(f) == 2 and f[0] == MARK and f[1].isdigit():
            cur = int(f[1])
            continue
        if cur is not None and cur < n:
            out[cur].append(line)
    return ['\n'.join(x) for x in out]


def main(argv):
    timeout = 120
    if '--timeout' in argv:
        i = argv.index('--timeout')
        timeout = int(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) < 3 or argv[1] not in TOOLCHAINS:
        print(__doc__)
        return 2
    print(run(argv[0], argv[1], argv[2:], timeout), end='')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
