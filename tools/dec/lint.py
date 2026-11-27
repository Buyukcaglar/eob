# SPDX-License-Identifier: GPL-3.0-or-later
"""Readability and dual-target checks of the game's C (docs/97-phase3.md Z4, Z5, WP15).

Usage: python -I tools/dec/lint.py [--host] [<file.c>...]
       (default: every derived/dec/**/*.c)

Per file:
  names     (Z4) no identifier in the code (comments and strings aside) is an address-generated name: f_0cf7_0007,
            d_5a4d, l_..., c_..., Ghidra's FUN_/DAT_/LAB_/PTR_ and sub_/loc_, nor longer than 31 characters (Turbo
            C++ keeps the first 32 of a symbol, the underscore counted: a longer name links as another); field and
            local names of the form unk0E / unk_0E are best effort and only counted;
  borland   no Borland-only keyword outside src/dualtarget/dt.h: far, near, huge (and their _ forms), asm, __emit__,
            interrupt, _seg, _cs/_ds/_es/_ss, pascal, cdecl, the pseudo-registers _AX ... _FLAGS; dt.h's FAR, NEAR,
            HUGE and DT_ macros stand for them;
  platform  every function that calls a PLATFORM function or macro (interrupts, ports, BIOS calls, the speaker,
            the critical-error handler, far pointers built from numbers: DT_FP, MK_FP, peek ...) is marked
            DT_PLATFORM, and every marked one calls one (a mark without a reason fails too);
  match     the 'match:' comments, counted (constructs written only to match);
  host      (--host, Z5) clang -std=c11 -Wall -fsyntax-only in dt.h's host mode, against src/dualtarget/host/ (Borland's
            run-time library declared) and src/dualtarget/check/ (a minimal ISO C, so that no C library is
            needed): errors fail, warnings are counted for Phase 4. clang from tools/toolchain.lock's LLVM, else
            the PATH.
Exit status 0 when no file fails.
"""
import bisect, glob, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
DEC = os.path.join(ROOT, 'derived', 'dec')
DT = os.path.join(ROOT, 'src', 'dualtarget')
CLANG = [r'C:\Program Files\LLVM\bin\clang.exe', '/usr/bin/clang', 'clang']
TARGET = 'x86_64-unknown-linux-gnu'          # fixed, so that the check gives the same answer on every machine

ADDR_NAME = re.compile(r'^(?:[fdlc]_[0-9a-f]{4}(?:_[0-9a-f]{4})?(?:_\w+)?|(?:FUN|DAT|LAB|PTR|sub|loc)_[0-9A-Fa-f]+)$')
UNK_NAME = re.compile(r'^unk_?[0-9A-Fa-f]+$')
BORLAND = {'far', 'near', 'huge', '_far', '_near', '_huge', '__far', '__near', '__huge', 'asm', '_asm', '__asm',
           '__emit__', 'interrupt', '_interrupt', '__interrupt', '_seg', '__seg', '_cs', '_ds', '_es', '_ss',
           '__cs', '__ds', '__es', '__ss', 'pascal', '_pascal', '__pascal', 'cdecl', '_cdecl', '__cdecl',
           '_AX', '_BX', '_CX', '_DX', '_SI', '_DI', '_BP', '_SP', '_CS', '_DS', '_ES', '_SS', '_AL', '_AH', '_BL',
           '_BH', '_CL', '_CH', '_DL', '_DH', '_FLAGS'}
PLATFORM = {'int86', 'int86x', 'intdos', 'intdosx', 'intr', 'geninterrupt', 'segread', 'disable', 'enable',
            'getvect', 'setvect', 'harderr', 'hardresume', 'hardretn', 'inport', 'inportb', 'outport', 'outportb',
            'inp', 'outp', 'inpw', 'outpw', 'peek', 'peekb', 'poke', 'pokeb', 'MK_FP', 'FP_SEG', 'FP_OFF', 'DT_FP',
            'bioscom', 'biosdisk', 'biosequip', 'bioskey', 'biosmemory', 'biosprint', 'biostime', 'sound',
            'nosound', 'keep', 'absread', 'abswrite', 'DT_BIOS_SET_CURSOR'}
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|/\*.*?\*/|//[^\n]*|\d[\w.]*|[A-Za-z_]\w*|\S', re.S)
FUNC_HEAD = re.compile(r'^(DT_PLATFORM\s+)?[A-Za-z_][\w \t\*]*?\b([A-Za-z_]\w*)\s*\([^;]*$')


def tokens(text):
    """(line, token) of the code: comments, literals and numbers are one token each, which the checks skip."""
    starts = [0] + [m.end() for m in re.finditer(r'\n', text)]
    for m in TOKEN.finditer(text):
        yield bisect.bisect_right(starts, m.start()), m.group(0)


def functions(text):
    """[(name, marked, first line, last line)] of the function definitions: a head at column 0 with no ';', the
    body from the next '{' at column 0 to the next '}' at column 0 (the layout of derived/dec/)."""
    lines = text.split('\n')
    out, i = [], 0
    while i < len(lines):
        m = FUNC_HEAD.match(lines[i])
        if m and not lines[i].startswith(('typedef', 'struct', 'extern', 'static struct')):
            j = i + 1
            while j < len(lines) and not lines[j].startswith('{') and lines[j].strip() and not lines[j].endswith(';'):
                j += 1
            if j < len(lines) and lines[j].startswith('{'):
                k = j + 1
                while k < len(lines) and not lines[k].startswith('}'):
                    k += 1
                out.append((m.group(2), bool(m.group(1)), i + 1, k + 1))
                i = k + 1
                continue
        i += 1
    return out


def check_text(text):
    """{'names': [...], 'unk': n, 'borland': [...], 'platform': [...], 'match': n} for one file's text."""
    res = {'names': [], 'unk': 0, 'borland': [], 'platform': [], 'match': 0}
    toks = list(tokens(text))
    calls = []                                         # (line, name) of PLATFORM uses
    for k, (line, t) in enumerate(toks):
        if t.startswith(('/*', '//')):
            if t.lstrip('/* ').startswith('match:'):
                res['match'] += 1
            continue
        if t[0] in '"\'' or not (t[0].isalpha() or t[0] == '_'):
            continue
        if ADDR_NAME.match(t):
            res['names'].append('%d: %s' % (line, t))
        elif len(t) > 31:
            res['names'].append('%d: %s (over 31 characters: Turbo C++ keeps 32 of the symbol _%s)' % (line, t, t))
        elif UNK_NAME.match(t):
            res['unk'] += 1
        if t in BORLAND:
            res['borland'].append('%d: %s' % (line, t))
        member = k > 0 and (toks[k - 1][1] == '.' or (toks[k - 1][1] == '>' and k > 1 and toks[k - 2][1] == '-'))
        if t in PLATFORM and not member:               # a record's field (p->sound) is not the platform's call
            calls.append((line, t))
    funcs = functions(text)
    for name, marked, a, b in funcs:
        used = sorted({t for line, t in calls if a <= line <= b})
        if used and not marked:
            res['platform'].append('%s (line %d) uses %s and is not DT_PLATFORM' % (name, a, ', '.join(used)))
        if marked and not used:
            res['platform'].append('%s (line %d) is DT_PLATFORM and uses nothing of the platform' % (name, a))
    for line, t in calls:
        if not any(a <= line <= b for _n, _m, a, b in funcs):
            res['platform'].append('line %d: %s outside a function' % (line, t))
    res['functions'] = len(funcs)
    res['marked'] = sum(1 for f in funcs if f[1])
    return res


def clang():
    for c in CLANG:
        if os.path.isabs(c) and os.path.exists(c):
            return c
    for c in CLANG:
        if not os.path.isabs(c):
            try:
                subprocess.run([c, '--version'], capture_output=True, check=True)
                return c
            except (OSError, subprocess.CalledProcessError):
                pass
    return None


def host_check(path, cc):
    """(errors, warnings) of clang in host mode."""
    game = os.path.relpath(path, DEC).replace('\\', '/').split('/')[0]
    cmd = [cc, '--target=' + TARGET, '-std=c11', '-Wall', '-fsyntax-only', '-nostdlibinc', '-fno-color-diagnostics',
           '-I', os.path.join(DT, 'host'), '-I', os.path.join(DT, 'check'), '-I', DT,
           '-I', os.path.join(DEC, game, 'include'), path]
    r = subprocess.run(cmd, capture_output=True, text=True)
    diag = [l for l in r.stderr.splitlines() if ': error: ' in l or ': warning: ' in l or ': fatal error: ' in l]
    errors = [l for l in diag if 'error: ' in l]
    warnings = [l for l in diag if ': warning: ' in l]
    if r.returncode and not errors:
        errors = ['clang exit status %d' % r.returncode]
    return errors, warnings


def main(argv):
    host = '--host' in argv
    files = [a for a in argv if not a.startswith('--')]
    if not files:
        files = sorted(glob.glob(os.path.join(DEC, '**', '*.c'), recursive=True))
    cc = clang() if host else None
    if host and cc is None:
        print('lint: no clang (tools/toolchain.lock: LLVM)')
        return 1
    bad = 0
    tot = {'functions': 0, 'marked': 0, 'match': 0, 'unk': 0, 'warnings': 0}
    for f in files:
        with open(f, encoding='utf-8') as fh:
            res = check_text(fh.read())
        fails = ['name %s' % x for x in res['names']] + ['Borland keyword %s' % x for x in res['borland']] + \
                ['platform: %s' % x for x in res['platform']]
        warns = []
        if host:
            errors, warns = host_check(f, cc)
            fails += ['host: ' + e for e in errors]
        rel = os.path.relpath(f, ROOT).replace('\\', '/')
        print('%s: %s; %d functions, %d DT_PLATFORM, %d match: comments, %d unk names%s' % (
            rel, 'FAILS' if fails else 'ok', res['functions'], res['marked'], res['match'], res['unk'],
            ', %d host warnings' % len(warns) if host else ''))
        for x in fails:
            print('  ' + x)
        for x in warns:
            print('  warning: ' + x.split(': warning: ', 1)[1])
        bad += bool(fails)
        for k in ('functions', 'marked', 'match', 'unk'):
            tot[k] += res[k]
        tot['warnings'] += len(warns)
    print('%d files, %d fail; %d functions, %d DT_PLATFORM, %d match: comments, %d unk names%s' % (
        len(files), bad, tot['functions'], tot['marked'], tot['match'], tot['unk'],
        ', %d host warnings' % tot['warnings'] if host else ''))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
