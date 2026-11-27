# SPDX-License-Identifier: GPL-3.0-or-later
"""Name seeds from ScummVM's kyra engine (docs/94-phase1.md WP8).

Reads the ScummVM sources pinned in tools/toolchain.lock (tools/external/scummvm-<version>/, engines/kyra and
devtools/create_kyradat only; GPL-3.0-or-later):

* tables(game): the static tables create_kyradat extracts from the DOS executables into kyra.dat, from
  devtools/create_kyradat/resources/<game>_dos.h and <game>_dos_english.h. Each is (name, kind, value): kind 'bytes'
  (byte, uint16 and uint32 arrays as their little-endian image) or 'strings' (a list of C strings, as bytes). Names
  drop ScummVM's 'k' prefix and the platform/language suffix: kEoB1ChargenStartLevelsDOS -> EoB1ChargenStartLevels.
  Structure arrays (EoBCharacter, DarkMoon animation commands) are skipped.
* inf_opcodes(game): the INF script interpreter's opcode handlers in table order (EoBInfProcessor's constructor in
  engines/kyra/script/script_eob.cpp): opcode -1 is entry 0. OpcodeAlt picks the _v1 or _v2 variant.

These files are read as data (C source is parsed, never compiled or run).
"""
import glob, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(os.path.dirname(HERE), 'external')
SIZES = {'byte': 1, 'uint8': 1, 'int8': 1, 'uint16': 2, 'int16': 2, 'uint32': 4, 'int32': 4}


def root():
    dirs = sorted(glob.glob(os.path.join(EXT, 'scummvm-*')))
    dirs = [d for d in dirs if os.path.isdir(os.path.join(d, 'devtools', 'create_kyradat'))]
    return dirs[-1] if dirs else None


def c_strings(text):
    """Parse a C initialiser list of string literals ("a" "b" concatenated, NULL/0 allowed) into bytes values."""
    out, cur, k, n = [], None, 0, len(text)
    while k < n:
        ch = text[k]
        if ch == '"':
            k += 1
            buf = bytearray() if cur is None else cur
            while text[k] != '"':
                c = text[k]
                if c == '\\':
                    k += 1
                    e = text[k]
                    if e == 'x':
                        j = k + 1
                        while j < n and text[j] in '0123456789abcdefABCDEF':
                            j += 1
                        buf.append(int(text[k + 1:j], 16) & 0xFF)
                        k = j
                        continue
                    if e in '01234567':
                        j = k
                        while j < n and j < k + 3 and text[j] in '01234567':
                            j += 1
                        buf.append(int(text[k:j], 8) & 0xFF)
                        k = j
                        continue
                    buf.append({'n': 10, 'r': 13, 't': 9, '0': 0, 'a': 7, 'b': 8, 'f': 12, 'v': 11}.get(e, ord(e)))
                    k += 1
                    continue
                buf.extend(c.encode('latin-1', 'replace'))
                k += 1
            cur = buf
            k += 1
        elif ch == ',':
            out.append(bytes(cur) if cur is not None else None)
            cur = None
            k += 1
        elif text.startswith('/*', k):
            k = text.index('*/', k) + 2
        elif text.startswith('//', k):
            k = text.find('\n', k) + 1 or n
        else:
            k += 1
    if cur is not None:
        out.append(bytes(cur))
    return out


DECL = re.compile(r'^static const (\w+) (\*const )?k(\w+?)\[(\d*)\] = \{(.*?)\n\};', re.S | re.M)


def _short(name):
    return re.sub(r'(DOS|PC98|Amiga|FMTowns|SegaCD)(English|German|Italian|Spanish|French|Japanese|Chinese)?$', '',
                  name)


def tables(game):
    r = root()
    if not r:
        return []
    out = []
    for f in ('%s_dos.h' % game, '%s_dos_english.h' % game):
        path = os.path.join(r, 'devtools', 'create_kyradat', 'resources', f)
        if not os.path.exists(path):
            continue
        with open(path, encoding='utf-8', errors='replace') as fh:
            text = fh.read()
        for typ, ptr, name, _n, body in DECL.findall(text):
            if ptr and typ == 'char':
                out.append((_short(name), 'strings', c_strings(body)))
            elif not ptr and typ in SIZES:
                body = re.sub(r'/\*.*?\*/|//[^\n]*', '', body, flags=re.S)
                vals = [int(v, 0) for v in re.findall(r'-?(?:0x[0-9A-Fa-f]+|\d+)', body)]
                w = SIZES[typ]
                out.append((_short(name), 'bytes', b''.join((v & ((1 << 8 * w) - 1)).to_bytes(w, 'little')
                                                            for v in vals)))
    return out


def inf_opcodes(game):
    r = root()
    if not r:
        return []
    with open(os.path.join(r, 'engines', 'kyra', 'script', 'script_eob.cpp'), encoding='utf-8') as fh:
        text = fh.read()
    ctor = text[text.index('EoBInfProcessor::EoBInfProcessor'):]
    ctor = ctor[:ctor.index('#undef Opcode')]
    out = []
    for kind, name in re.findall(r'^\s*(Opcode|OpcodeAlt)\((\w+)\);', ctor, re.M):
        out.append(name if kind == 'Opcode' else name + ('_v1' if game == 'eob1' else '_v2'))
    return out


if __name__ == '__main__':
    import sys
    for g in sys.argv[1:] or ['eob1', 'eob2']:
        t = tables(g)
        print('%s: %d tables (%d byte, %d string lists), %d INF opcodes' % (
            g, len(t), sum(1 for x in t if x[1] == 'bytes'), sum(1 for x in t if x[1] == 'strings'),
            len(inf_opcodes(g))))
