# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later because the oracle harness imports Unicorn (GPL-2.0); this module itself does not.
"""Replay files (EOBREPLAY 1) and their hash sidecars (EOBHASHES 1). Format: docs/92-replay-format.md."""
import hashlib, re, shlex

# US layout, set-1 make codes for the 'type' convenience event (shifted characters press LSHIFT 2A around them)
_KEYS = {}
for row, codes in (('1234567890-=', range(0x02, 0x0E)), ('qwertyuiop[]', range(0x10, 0x1C)),
                   ("asdfghjkl;'`", range(0x1E, 0x2A)), ('\\zxcvbnm,./', range(0x2B, 0x36))):
    for ch, sc in zip(row, codes):
        _KEYS[ch] = (sc, False)
for ch, base in zip('!@#$%^&*()_+', '1234567890-='):
    _KEYS[ch] = (_KEYS[base][0], True)
for ch, base in zip('QWERTYUIOP{}ASDFGHJKL:"~|ZXCVBNM<>?', "qwertyuiop[]asdfghjkl;'`\\zxcvbnm,./"):
    _KEYS[ch] = (_KEYS[base][0], True)
_KEYS.update({' ': (0x39, False), '\n': (0x1C, False), '\t': (0x0F, False), '\x1b': (0x01, False),
              '\b': (0x0E, False)})
KEY_NAMES = {'esc': 0x01, 'enter': 0x1C, 'space': 0x39, 'tab': 0x0F, 'bksp': 0x0E, 'lshift': 0x2A, 'rshift': 0x36,
             'ctrl': 0x1D, 'alt': 0x38, 'up': 0x48, 'down': 0x50, 'left': 0x4B, 'right': 0x4D,
             'f1': 0x3B, 'f2': 0x3C, 'f3': 0x3D, 'f4': 0x3E, 'f5': 0x3F, 'f6': 0x40, 'f7': 0x41, 'f8': 0x42,
             'f9': 0x43, 'f10': 0x44, 'home': 0x47, 'end': 0x4F, 'pgup': 0x49, 'pgdn': 0x51, 'ins': 0x52,
             'del': 0x53, 'kp5': 0x4C}
PRESS_HOLD = 2      # ticks between make and break of 'press'
TYPE_GAP = 4        # ticks between characters of 'type'
CLICK_GAP = 10      # ticks between move, press and release of 'click'


class ReplayError(ValueError):
    pass


def scancode(tok):
    t = tok.lower()
    if t in KEY_NAMES:
        return KEY_NAMES[t]
    return int(tok, 16)


class Replay:
    """Parsed replay. events: list of (tick, seq, kind, args) sorted by tick then file order."""

    def __init__(self):
        self.game = None
        self.exe = []           # SHA-1s of every program file that may run
        self.config = {}
        self.clock = '1992-01-01T12:00:00'
        self.ips = 4_000_000
        self.pit_divisor = 65536
        self.run = 'START.EXE'
        self.args = ''
        self.seed = []          # (name, bytes) written into the writable overlay before power-on
        self.seed_ref = []      # (name, sha1): the same, copied from the user's installation (oracle.install_file)
        self.seed_patch = {}    # name -> [(offset, bytes)] written over a seed_ref file (a save prepared from one)
        self.events = []
        self.end = None
        self.text = ''

    @property
    def sha1(self):
        return hashlib.sha1(self.text.encode('utf-8')).hexdigest()

    def marks(self):
        return [(t, a[0]) for t, _s, k, a in self.events if k == 'mark']


def parse(text):
    r = Replay()
    r.text = text
    lines = text.splitlines()
    if not lines or lines[0].split('#')[0].split() != ['EOBREPLAY', '1']:
        raise ReplayError('line 1: expected "EOBREPLAY 1"')
    seq = 0
    for no, raw in enumerate(lines[1:], 2):
        line = raw.split('#', 1)[0].strip() if '"' not in raw else _strip_comment(raw)
        if not line:
            continue
        try:
            words = shlex.split(line, posix=True)
        except ValueError as e:
            raise ReplayError('line %d: %s' % (no, e))
        head = words[0]
        if head.startswith('@'):
            tick = int(head[1:])
            kind, args = words[1], words[2:]
            for ev in _expand(tick, kind, args, no):
                r.events.append((ev[0], seq, ev[1], ev[2]))
                seq += 1
            continue
        if head == 'game':
            r.game = words[1]
        elif head == 'exe':
            r.exe.append(words[1].lower())
        elif head == 'config':
            for w in words[1:]:
                k, _, v = w.partition('=')
                r.config[k] = v
        elif head == 'clock':
            if not re.fullmatch(r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d', words[1]):
                raise ReplayError('line %d: clock must be YYYY-MM-DDThh:mm:ss' % no)
            r.clock = words[1]
        elif head == 'cpu':
            r.ips = int(dict(w.split('=') for w in words[1:])['ips'])
        elif head == 'pit0':
            r.pit_divisor = int(dict(w.split('=') for w in words[1:])['divisor-at-start'])
        elif head == 'run':
            r.run = words[1].upper()
            r.args = ' '.join(words[2:])
        elif head == 'seed':
            if words[2].lower().startswith('sha1='):
                sha = words[2][5:].lower()
                if not re.fullmatch(r'[0-9a-f]{40}', sha):
                    raise ReplayError('line %d: seed sha1= needs 40 hex digits' % no)
                name = words[1].upper().replace('/', '\\')    # SAVEGAME/ITEMS_01.BIN (shlex drops backslashes)
                r.seed_ref.append((name, sha))
                for w in words[3:]:
                    if not w.lower().startswith('patch='):
                        raise ReplayError('line %d: seed: unknown %s' % (no, w))
                    try:
                        r.seed_patch.setdefault(name, []).extend(
                            (int(o, 16), bytes.fromhex(h)) for o, h in (x.split(':') for x in w[6:].split(',')))
                    except ValueError:
                        raise ReplayError('line %d: seed patch= needs OFFSET:HEX[,OFFSET:HEX...]' % no)
            else:
                r.seed.append((words[1].upper().replace('/', '\\'), bytes.fromhex(words[2])))
        elif head == 'start':
            if words[1:] != ['tick=0']:
                raise ReplayError('line %d: only "start tick=0" is defined in version 1' % no)
        elif head == 'end':
            r.end = int(words[1].lstrip('@'))
        else:
            raise ReplayError('line %d: unknown keyword %r' % (no, head))
    if r.game is None or r.end is None:
        raise ReplayError('replay needs "game" and "end" lines')
    r.events.sort(key=lambda e: (e[0], e[1]))
    return r


def _strip_comment(raw):
    out, q = [], False
    for ch in raw:
        if ch == '"':
            q = not q
        if ch == '#' and not q:
            break
        out.append(ch)
    return ''.join(out).strip()


def _expand(tick, kind, args, no):
    if kind == 'key':
        if len(args) < 2 or args[0] not in ('down', 'up'):
            raise ReplayError('line %d: key down|up <scancode>' % no)
        codes = [scancode(a) for a in args[1:]]
        yield tick, 'key', (args[0], codes)
    elif kind == 'press':
        n = 2 if args and scancode(args[0]) == 0xE0 else 1      # E0-prefixed (extended) key: two codes
        codes = [scancode(a) for a in args[:n]]
        hold = int(args[n]) if len(args) > n else PRESS_HOLD
        yield tick, 'key', ('down', codes)
        yield tick + hold, 'key', ('up', codes)
    elif kind == 'type':
        t = tick
        for ch in args[0].encode('latin1').decode('unicode_escape'):
            if ch not in _KEYS:
                raise ReplayError('line %d: no scan code for %r' % (no, ch))
            sc, shift = _KEYS[ch]
            if shift:
                yield t, 'key', ('down', [0x2A])
            yield t, 'key', ('down', [sc])
            yield t + PRESS_HOLD, 'key', ('up', [sc])
            if shift:
                yield t + PRESS_HOLD, 'key', ('up', [0x2A])
            t += TYPE_GAP
    elif kind == 'mouse':
        x, y = int(args[0]), int(args[1])
        buttons = args[2] if len(args) > 2 else ''
        if not re.fullmatch(r'[LR]*|-', buttons):
            raise ReplayError('line %d: mouse buttons are L, R, LR or -' % no)
        yield tick, 'mouse', (x, y, ('L' in buttons) | (('R' in buttons) << 1))
    elif kind == 'click':
        x, y = int(args[0]), int(args[1])
        b = 2 if len(args) > 2 and args[2] == 'R' else 1
        gap = int(args[3]) if len(args) > 3 else CLICK_GAP
        yield tick, 'mouse', (x, y, 0)
        yield tick + gap, 'mouse', (x, y, b)
        yield tick + 2 * gap, 'mouse', (x, y, 0)
    elif kind == 'mark':
        yield tick, 'mark', (args[0],)
    else:
        raise ReplayError('line %d: unknown event %r' % (no, kind))


def load(path):
    with open(path, encoding='utf-8') as f:
        return parse(f.read())


def fmt_key(ev):
    return ' '.join('%02X' % c for c in ev)


class Writer:
    """Builds replay text, e.g. from the recorder."""

    def __init__(self, header):
        self.lines = ['EOBREPLAY 1'] + header

    def key(self, tick, down, codes):
        """codes: one scan code, or a list for an E0-prefixed key."""
        codes = codes if isinstance(codes, (list, tuple)) else [codes]
        self.lines.append('@%d key   %s %s' % (tick, 'down' if down else 'up', fmt_key(codes)))

    def mouse(self, tick, x, y, buttons):
        b = ('L' if buttons & 1 else '') + ('R' if buttons & 2 else '') or '-'
        self.lines.append('@%d mouse %d %d %s' % (tick, x, y, b))

    def mark(self, tick, name):
        self.lines.append('@%d mark  %s' % (tick, name))

    def text(self, end):
        return '\n'.join(self.lines + ['end   @%d' % end]) + '\n'


# ---- hash sidecar ---------------------------------------------------------------------------------------------

def hashes_text(replay_sha1, records, end_tick, insns):
    """records: list of (tick, kind, payload) in emission order."""
    out = ['EOBHASHES 1', 'replay %s' % replay_sha1]
    for tick, kind, payload in records:
        out.append('@%d %s %s' % (tick, kind, payload))
    out.append('end @%d insns=%d' % (end_tick, insns))
    return '\n'.join(out) + '\n'


def parse_hashes(text):
    recs = []
    for line in text.splitlines()[2:]:
        if line.startswith('@'):
            t, kind, payload = line.split(' ', 2)
            recs.append((int(t[1:]), kind, payload))
    return recs
