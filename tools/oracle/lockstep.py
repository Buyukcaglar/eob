# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it runs inside the harness, which imports Unicorn (GPL-2.0).
"""Lockstep divergence finder (docs/96-phase2.md WP6).

Usage: python -I tools/oracle/lockstep.py <replay.txt> <build B> [--a <build A>] [--until TICK] [--max-blocks N]
                                          [--context N] [--access TICK] [--values] [--resync N] [--from TICK]
                                          [--tail]

Plays the replay twice: A with the original programs (or with the build --a names), B with the programs that
tools/build/build.py built under <build B> in place of the originals (oracle.py run --rebuilt). Every basic block
executed is reduced to a key that is the same in both builds when the code is the same:

  * a block inside a program image the build has a layout for (layout.json beside built.json): the program, the
    module, the segment and the offset in the module's piece, less the padding a shiftable build put at the
    start of that piece (the difference between the two builds' piece lengths);
  * a block inside the buffer an FBOV overlay of such a program is loaded in: the same, with the overlay's
    segment. The overlay's stub tells where: the first word of its work area (offset 10h) is the segment the
    overlay manager loaded it at, 0 when it is not loaded, and the word at 08h its code size. The buffers are
    read again after every block of the overlay manager (a module whose name has 'ovr') or of a stub;
  * any other block (the BIOS and DOS stubs, code copied at run time, a program without a layout): its size
    and bytes.

--from TICK plays both runs to that tick without watching them and compares from there: a divergence that comes late
in a long replay, when the records up to it are equal (the runs are then in step at that tick, or a few blocks
apart, which --resync bridges). The hooks go in at that tick, and the translation cache is flushed then: Unicorn
instruments a block for the hooks there are when it translates it, so blocks translated before would run unseen.

--tail plays only B and shows how it ends: the last blocks, the call chain and the fatal error, if any (the first
divergence can be harmless: the heap's size in 1K units, rounded, changes with the image's size).

--resync N goes on after a divergence up to N times: it looks for B's key in the next 2,000 keys of A and carries
on from there (a harmless difference, such as the heap rounding above, then does not hide the one that matters);
the report lists each divergence and the place where the two runs were in step again.

--access TICK also keys every memory write from that tick on (much slower): the piece it falls in, as above, the
stack outside the image (relative to SP: STACK_SHIFT moves it), the heap above the base program (relative to the end
of its image, which moves with the padding) or the linear address. A wrong literal then shows at its first store,
even when the code path stays the same (WP8). Reads are not watched: with a read hook over conventional memory
Unicorn 2.1.4 runs EOB2's START.EXE wrongly (a far return after farmalloc lands in zeros, 35,748 blocks in, even
when the hook does nothing; EOB1's EOB.EXE meets an invalid instruction in a combat), so the run would no longer be
the replay's; write hooks leave it alone. --values adds
the value written to the key of each write to video memory (A0000h-BFFFFh) and of each byte written anywhere (a
byte holds no offset or segment, which differ legitimately), and AX to DX to the key of each block of the harness's
BIOS and DOS (which write video memory without the CPU: INT 10h): a frame drawn from a wrong table then shows at its
first pixel or character, and a byte copied from the wrong place at its first store, even when no block and no
address differs.

The first block where the two key sequences differ is reported with the blocks before it, both sides
disassembled, the tick it ran in and the call chain (the blocks that made the calls still open, best effort). A
build directory without a layout for a program (the identical build of the originals: build/asm) still gives the key
for A when its files are the originals.

Only the layout files are read from the build: this module imports nothing from the GPL-3.0 tools.
"""
import bisect, collections, hashlib, json, os, shutil, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE]
WORK = os.path.join(ROOT, 'build', 'lockstep', str(os.getpid()))   # the runs' game files: one per process

from capstone import Cs, CS_ARCH_X86, CS_MODE_16      # noqa: E402
from unicorn import UC_HOOK_BLOCK, UC_HOOK_MEM_WRITE, UC_MEM_WRITE  # noqa: E402
from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX,  # noqa: E402
                                UC_X86_REG_SP, UC_X86_REG_SS)
import oracle                                         # noqa: E402
import replay as rp                                   # noqa: E402

_md = Cs(CS_ARCH_X86, CS_MODE_16)
REGS4 = (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX)


def layouts(build_dir):
    """{sha1 of a built file: (program id, [(start, end, module, segment)] sorted, overlays, pads)} under build_dir,
    with overlays [(stub start in the image, overlay segment, [(start, end, module)] sorted)] and pads {(module,
    segment): (offset, bytes)} for padding inside a piece (a driver's, after its slot table); the same keyed by the
    original's SHA-1 too, as the identical build's layout describes the original as well."""
    out = {}
    for root, _dirs, files in os.walk(build_dir):
        if 'built.json' not in files or 'layout.json' not in files:
            continue
        with open(os.path.join(root, 'built.json'), encoding='utf-8') as fh:
            b = json.load(fh)
        with open(os.path.join(root, 'layout.json'), encoding='utf-8') as fh:
            lay = json.load(fh)
        pieces = sorted((st, st + n, mod, seg) for mod, seg, st, n in lay['image'])
        ovls = [(o[3], o[0], sorted((st, st + n, mod) for mod, st, n in o[1]))
                for o in lay.get('overlays', ()) if len(o) >= 4]
        pads = {(mod, seg): (at, n) for mod, seg, at, n in lay.get('pads', ())}
        out[b['sha1']] = (b['program'], pieces, ovls, pads)   # the id, not the file name: EOB1 and EOB2 have START
        if b['sha1'] == b['original_sha1']:
            out.setdefault(b['original_sha1'], out[b['sha1']])
    return out


class Recorder:
    """Block keys of one run; with ref (the other run's recorder), stops at the first key that differs, or with
    resync N looks for the key in the next WINDOW keys of ref and goes on, up to N times."""

    WINDOW = 2000

    def __init__(self, session, lay, ref=None, limit=5_000_000, resync=0, hook=True):
        self.s, self.lay, self.ref, self.limit, self.resync = session, lay, ref, limit, resync
        self.ai = 0                           # the next key of ref to match
        self.divs = []                        # [block, ref's block, block and ref's block in step again (or None)]
        self.fatal = None
        self.keys, self.ticks = [], []
        self.code = {}                        # key -> bytes when first run
        self.last = {}                        # key -> 'call', 'int', 'ret', 'iret' or None: its last instruction
        self.size = {}                        # key -> block size
        self.where = {}                       # key -> linear address when first run
        self.lens = {}                        # (program id, module, segment) -> piece length in this build
        self.pads = {}                        # (program id, module, segment) -> (offset, bytes) of inner padding
        for _sha, (name, pieces, ovls, pads) in lay.items():
            for (mod, seg), v in pads.items():
                self.pads[(name, mod, seg)] = v
            for st, en, mod, seg in pieces:
                self.lens[(name, mod, seg)] = en - st
            for _stub, seg, ops in ovls:
                for st, en, mod in ops:
                    self.lens[(name, mod, seg)] = en - st
        self.stopped = None
        self.values = False                             # --values: video memory writes keyed with their value
        self.cache = {}
        if hook:
            self.attach()

    def attach(self):
        self.cache = {}
        self.s.m.uc.hook_add(UC_HOOK_BLOCK, self._hook)
        self.s.m.uc.ctl_flush_tb()      # Unicorn instruments a block for the hooks there when it translates it

    def _images(self):
        """[(load linear, end, program, pieces, starts, overlays)] of the loaded programs, latest first. A program
        without a layout has pieces None: its blocks get content keys, and it still hides the earlier images it was
        loaded over (EOB1's START.EXE loads INTRO.EXE and EOB.EXE over itself with INT 21h 4B03h)."""
        out = []
        dos = self.s.dos
        for name, _psp, seg, sha in reversed(dos.programs):
            hit = self.lay.get(sha)
            if hit is not None:
                fname, pieces, ovls, _pads = hit
                out.append((seg * 16, seg * 16 + pieces[-1][1], fname, pieces, [p[0] for p in pieces], ovls))
                continue
            data = dos.read_file(dos.norm(name)) or b''
            if data[:2] == b'MZ':
                cblp, cp, _r, cparhdr = struct.unpack_from('<4H', data, 2)
                size = cp * 512 - ((512 - cblp) if cblp else 0) - cparhdr * 16
                out.append((seg * 16, seg * 16 + size, os.path.basename(name).upper(), None, None, ()))
        return out

    def _buffers(self):
        """[(linear, end, file, overlay segment, pieces, starts)] of the overlays loaded now."""
        out = []
        uc = self.s.m.uc
        for lo, _hi, fname, _pieces, _starts, ovls in self.cache['images']:
            for stub, seg, ops in ovls:
                hdr = bytes(uc.mem_read(lo + stub, 0x12))
                if hdr[:2] != bytes((0xCD, 0x3F)):
                    continue
                size, bufseg = struct.unpack_from('<H', hdr, 8)[0], struct.unpack_from('<H', hdr, 0x10)[0]
                if bufseg:
                    out.append((bufseg * 16, bufseg * 16 + size, fname, seg, ops, [p[0] for p in ops]))
        return out

    def _rel(self, fname, mod, seg, off, st, en):
        rel = off - st
        pad = self.pads.get((fname, mod, seg))
        if pad is not None:                               # padding inside the piece: the offsets after it move
            return (fname, mod, seg, rel - pad[1] if rel >= pad[0] + pad[1] else rel)
        if self.ref is not None:                          # padding at the start of the piece: the length difference
            other = self.ref.lens.get((fname, mod, seg))
            if other is not None:
                rel -= (en - st) - other
        return (fname, mod, seg, rel)

    def locate(self, addr, block=False):
        """(program, module, segment, offset) of a linear address inside a piece of a laid-out image or of a loaded
        overlay, or None. A block of the overlay manager or of a stub (block=True) makes the buffers be read again."""
        n = len(self.s.dos.programs)
        if self.cache.get('n') != n:
            self.cache = {'n': n, 'images': self._images()}
        for lo, hi, fname, pieces, starts, _ovls in self.cache['images']:
            if lo <= addr < hi:
                if pieces is None:
                    return None                           # the latest image here has no layout
                off = addr - lo
                i = bisect.bisect_right(starts, off) - 1
                if i >= 0 and pieces[i][0] <= off < pieces[i][1]:
                    st, en, mod, seg = pieces[i]
                    if block and ('ovr' in mod.lower() or mod == '@stub'):
                        self.cache.pop('bufs', None)      # the overlay manager may load or discard an overlay
                    return self._rel(fname, mod, seg, off, st, en)
                return None
        if 'bufs' not in self.cache:
            self.cache['bufs'] = self._buffers()
        for lo, hi, fname, seg, ops, starts in self.cache['bufs']:
            if lo <= addr < hi:
                off = addr - lo
                i = bisect.bisect_right(starts, off) - 1
                if i >= 0 and ops[i][0] <= off < ops[i][1]:
                    st, en, mod = ops[i]
                    return self._rel(fname, mod, seg, off, st, en)
        return None

    def key(self, addr, size):
        k = self.locate(addr, True)
        if k is not None:
            return k
        data = bytes(self.s.m.uc.mem_read(addr, size))
        return ('-', size, hashlib.sha1(data).hexdigest()[:12])

    def data_key(self, addr):
        """Where a memory access goes: a piece (locate), the heap above the base program (the earliest-loaded image
        with a layout, at the lowest address: its end, to the paragraph, moves with its size), or a linear address."""
        k = self.locate(addr)
        if k is not None:
            return k
        uc = self.s.m.uc
        ss, sp = uc.reg_read(UC_X86_REG_SS), uc.reg_read(UC_X86_REG_SP)
        if ss * 16 + sp - 0x100 <= addr < ss * 16 + 0x10000:
            return ('stack', addr - ss * 16 - sp)               # the stack outside the image: relative to SP
        imgs = [x for x in self.cache['images'] if x[3] is not None]
        if imgs:
            base = min(imgs, key=lambda x: x[0])
            top = (base[1] + 15) & ~15
            if top <= addr < 0xA0000:
                return ('heap', base[2], addr - top)
        return ('abs', addr)

    def watch_access(self):
        self.s.m.uc.hook_add(UC_HOOK_MEM_WRITE, self._mem)    # not reads: see --access above
        self.s.m.uc.ctl_flush_tb()

    def _mem(self, uc, access, addr, size, value, _ud):
        if self.stopped is not None:
            return
        w = access == UC_MEM_WRITE
        k = ('@', 'w' if w else 'r', size) + self.data_key(addr)
        if w and self.values and (0xA0000 <= addr < 0xC0000 or size == 1):  # a byte holds no offset or segment
            k += ('=%0*x' % (size * 2, value & ((1 << (size * 8)) - 1)),)
        self.where.setdefault(k, addr)
        self._append(uc, k)

    def _hook(self, uc, addr, size, _ud):
        if self.stopped is not None:
            return
        k = self.key(addr, size)
        if self.values and k[0] == '-':                 # a BIOS or DOS stub: its arguments too
            k += ('ax=%04x bx=%04x cx=%04x dx=%04x' % tuple(uc.reg_read(r) for r in REGS4),)
        if k not in self.code:
            whole = bytes(uc.mem_read(addr, size))
            self.code[k] = whole[:64]
            self.where[k] = addr
            self.last[k] = last_kind(whole)
            self.size[k] = size
        self._append(uc, k)

    def _append(self, uc, k):
        i = len(self.keys)
        self.keys.append(k)
        self.ticks.append(self.s.m.tick)
        if self.ref is not None:
            ref = self.ref.keys
            if self.divs and self.divs[-1][2] is None:       # out of step: look for k a little further on in ref
                da = self.divs[-1][1]
                try:
                    j = ref.index(k, da, min(len(ref), da + self.WINDOW))
                except ValueError:
                    if i - self.divs[-1][0] >= self.WINDOW:
                        return self._stop(uc, i)
                else:
                    self.divs[-1][2:] = [i, j]
                    self.ai = j + 1
            elif self.ai < len(ref) and ref[self.ai] == k:
                self.ai += 1
            else:
                self.divs.append([i, self.ai, None, None])
                if len(self.divs) > self.resync:
                    return self._stop(uc, i)
        if i + 1 >= self.limit:
            self._stop(uc, i)

    def _stop(self, uc, i):
        self.stopped = i
        uc.emu_stop()


def last_kind(code):
    """How a block ends, for the call chain: 'call' (near or far), 'int', 'ret' (near or far), 'iret' or None."""
    ins = None
    for ins in _md.disasm(code, 0):
        pass
    if ins is None:
        return None
    m = ins.mnemonic
    if m in ('call', 'lcall'):
        return 'call'
    if m in ('int', 'into'):
        return 'int'
    if m in ('ret', 'retf'):
        return 'ret'
    if m == 'iret':
        return 'iret'
    return None


def call_chain(rec, i):
    """The blocks that made the calls still open at block i, outermost first. Best effort: a hardware interrupt has
    no call, so an 'iret' only closes an 'int', and a return with nothing open is ignored."""
    stack = []
    keys = [k for k in rec.keys[:i] if k[0] != '@']   # blocks only
    for j in range(len(keys)):
        k = keys[j]
        kind = rec.last.get(k)
        if kind == 'int' and j + 1 < len(keys) and rec.where[keys[j + 1]] == rec.where[k] + rec.size[k]:
            continue                                   # served by the harness's DOS or BIOS: no handler ran
        if kind in ('call', 'int'):
            stack.append((kind, k))
        elif kind == 'ret':
            while stack and stack[-1][0] == 'int':      # an interrupt handler left by a far jump: drop it
                stack.pop()
            if stack:
                stack.pop()
        elif kind == 'iret' and stack and stack[-1][0] == 'int':
            stack.pop()
    return [k for _kind, k in stack]


def disasm(code, addr, limit=12):
    lines = []
    for ins in _md.disasm(code, 0):
        lines.append('      +%02x %-16s %s %s' % (ins.address, ins.bytes.hex(), ins.mnemonic, ins.op_str))
        if len(lines) >= limit:
            break
    return lines


def fmt_loc(k):
    if k[0] == 'heap':
        return 'the heap above %s +%x' % (k[1], k[2])
    if k[0] == 'abs':
        return 'linear %05x%s' % (k[1], ' ' + k[2] if len(k) > 2 else '')
    if k[0] == 'stack':
        return 'the stack at SP%+d' % k[1]
    return '%s %s %s+%04x' % k


def fmt_key(k):
    if k[0] == '-':
        return 'outside the programs: %d bytes, %s%s' % (k[1], k[2], ' ' + k[3] if len(k) > 3 else '')
    if k[0] == '@':
        loc, val = (k[3:-1], ' ' + k[-1]) if isinstance(k[-1], str) and k[-1].startswith('=') else (k[3:], '')
        return '%s %d byte%s at %s%s' % ('write' if k[1] == 'w' else 'read', k[2], 's' if k[2] > 1 else '',
                                         fmt_loc(loc), val)
    return fmt_loc(k)


def play(replay, build, until, ref=None, limit=5_000_000, lay=None, access=None, resync=0, values=False, start=0):
    gd = oracle.game_dir_for(replay.game)
    use = oracle.rebuilt_files(gd, build) if build else []
    out = os.path.join(WORK, 'b' if ref is not None else 'a')
    s = oracle.Session(replay, gd, out, quiet=True, use=use)
    rec = Recorder(s, lay if lay is not None else {}, ref, limit, resync, hook=not start)
    rec.values = values
    end = min(until, replay.end) if until else replay.end
    if start:
        s.run(stop=lambda: s.m.tick >= start)
        rec.attach()
    if access is not None and access < end:
        s.run(stop=lambda: rec.stopped is not None or s.m.tick >= access)
        if rec.stopped is None:
            rec.watch_access()
    rec.fatal = s.run(stop=lambda: rec.stopped is not None or s.m.tick >= end)
    s.close()
    return rec, use


def main(argv):
    pos, o = oracle.opts(argv, ('--tail', '--values'),
                         ('--a', '--until', '--max-blocks', '--context', '--access', '--resync', '--from'))
    if len(pos) != 2:
        print(__doc__)
        return 2
    r = rp.load(pos[0])
    build_b = pos[1]
    build_a = o.get('--a', [None])[0]
    until = int(o.get('--until', ['0'])[0])
    limit = int(o.get('--max-blocks', ['5000000'])[0])
    ctx = int(o.get('--context', ['12'])[0])
    access = int(o['--access'][0]) if '--access' in o else None
    resync = int(o.get('--resync', ['0'])[0])
    values = '--values' in o
    start = int(o.get('--from', ['0'])[0])
    # the identical build's layouts (build/asm) describe the originals, keyed by their SHA-1: a program a build
    # does not replace runs as the original on both sides and gets the same keys
    ident = layouts(os.path.join(ROOT, 'build', 'asm'))
    lay_b = dict(ident, **layouts(build_b))
    lay_a = dict(ident, **layouts(build_a)) if build_a else ident
    if '--tail' in o:                                   # B alone: how it ends
        b, use_b = play(r, build_b, until, None, limit, lay_b, access, 0, values, start)
        print('B: %d blocks to tick %d%s, %s' % (len(b.keys), b.ticks[-1] if b.ticks else 0,
                                                ''.join(' (%s)' % n for n, _p in use_b), b.fatal or 'no fatal error'))
        print('  the last blocks:')
        for k in b.keys[-ctx:]:
            print('    %s' % fmt_key(k))
        chain = call_chain(b, len(b.keys))
        print('  call chain (outermost first%s):' % (', last 12 of %d' % len(chain) if len(chain) > 12 else ''))
        for k in chain[-12:]:
            print('    %s' % fmt_key(k))
        last = next((x for x in reversed(b.keys) if x[0] != '@'), None)
        if last is not None:
            print('  the last block (at linear %05x):' % b.where[last])
            print('\n'.join(disasm(b.code[last], b.where[last], 40)))
        return 1 if b.fatal else 0
    a, use_a = play(r, build_a, until, None, limit, lay_a, access, 0, values, start)
    print('A: %d blocks to tick %d%s' % (len(a.keys), a.ticks[-1] if a.ticks else 0,
                                         ''.join(' (%s)' % n for n, _p in use_a)))
    b, use_b = play(r, build_b, until, a, limit, lay_b, access, resync, values, start)
    print('B: %d blocks%s%s' % (len(b.keys), ''.join(' (%s)' % n for n, _p in use_b),
                                ', ' + b.fatal if b.fatal else ''))
    for ib, ia, rb, ra in b.divs:
        if rb is not None:
            print('divergence at block %d (A %d), tick %d: A %s, B %s; in step again after %d blocks of A, %d of B'
                  % (ib, ia, b.ticks[ib], fmt_key(a.keys[ia]) if ia < len(a.keys) else 'the end',
                     fmt_key(b.keys[ib]), ra - ia, rb - ib))
    if b.stopped is None and (not b.divs or b.divs[-1][2] is not None):
        if not b.divs:
            print('no divergence in %d blocks' % len(b.keys))
            return 0
        print('%d divergences, all back in step' % len(b.divs))
        return 1
    if not b.divs:
        print('B stopped at block %d (--max-blocks)' % len(b.keys))
        return 1
    ib, ia = b.divs[-1][:2]
    if ia >= len(a.keys):
        print('B runs on past the end of A at block %d' % ib)
        return 1
    print('%s divergence at block %d (A %d), tick %d (A) / %d (B)%s'
          % ('first' if len(b.divs) == 1 else 'last', ib, ia, a.ticks[ia], b.ticks[ib],
             '' if b.stopped is not None and len(b.divs) <= resync else ''))
    print('  before it (A):')
    for k in a.keys[max(0, ia - ctx):ia]:
        print('    %s' % fmt_key(k))
    for name, rec, i in (('A', a, ia), ('B', b, ib)):
        k = rec.keys[i]
        print('  %s: %s at linear %05x' % (name, fmt_key(k), rec.where[k]))
        if k[0] == '@':                                 # an access: show the block it is in
            k = next((x for x in reversed(rec.keys[:i]) if x[0] != '@'), None)
            if k is None:
                continue
            print('    in the block %s:' % fmt_key(k))
        print('\n'.join(disasm(rec.code[k], rec.where[k])))
    i = ia
    chain = call_chain(a, i)
    if chain:
        print('  call chain (A, outermost first%s):' % (', last 12 of %d' % len(chain) if len(chain) > 12 else ''))
        for k in chain[-12:]:
            print('    %s' % fmt_key(k))
    prev = next((x for x in reversed(a.keys[:i]) if x[0] != '@'), None)
    if prev is not None:
        print('  the block before, as A ran it (at linear %05x):' % a.where[prev])
        print('\n'.join(disasm(a.code[prev], a.where[prev], 40)))
    return 1


if __name__ == '__main__':
    try:
        rc = main(sys.argv[1:])
    finally:
        shutil.rmtree(WORK, ignore_errors=True)
    sys.exit(rc)
