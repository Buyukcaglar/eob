# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it runs inside the harness, which imports Unicorn (GPL-2.0).
"""Operand trace for the X6 words the rules leave unsure (docs/96-phase2.md WP8).

Usage: python -I tools/oracle/optrace.py <targets.tsv> <out.tsv> <replay>...

Plays each replay with the original programs and records, every time a target instruction runs, the segment its
memory operand uses (relative to the program's load segment) and the register part of its address, R = base +
index. The targets come from 'tools/re/unsure.py targets' (one row per instruction: SHA-1, program id, space,
instruction offset, word address, value, segment register, base, index, ...); 'unsure.py decide' classes the words
from the output. This module reads only that file, so the harness stays GPL-2.0.

Two passes per replay (the harness is deterministic). The first notes where each target program is loaded and, at
every tick, the buffer segment of each loaded FBOV overlay (word 10h of its stub, while the stub starts with
INT 3Fh). The second hooks the target instructions at those addresses and checks, when one runs, that the program
or the overlay there is the target's. A site stops being hooked after LIMIT samples.

Output (TSV, one row per target executed): program id, space, instruction offset, word address, value, segment
register, executions, segments seen (at most 8), min R, max R, samples of R (at most 12). Each session writes its
hashes to build/optrace/<replay SHA-1 prefix>/p1 and p2.
"""
import collections, os, struct, sys
from unicorn import UC_HOOK_CODE
from unicorn.x86_const import (UC_X86_REG_AX, UC_X86_REG_BX, UC_X86_REG_CX, UC_X86_REG_DX, UC_X86_REG_SI,
                               UC_X86_REG_DI, UC_X86_REG_BP, UC_X86_REG_SP, UC_X86_REG_CS, UC_X86_REG_DS,
                               UC_X86_REG_ES, UC_X86_REG_SS)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import oracle  # noqa: E402
import replay as rp  # noqa: E402

REGS = {'ax': UC_X86_REG_AX, 'bx': UC_X86_REG_BX, 'cx': UC_X86_REG_CX, 'dx': UC_X86_REG_DX, 'si': UC_X86_REG_SI,
        'di': UC_X86_REG_DI, 'bp': UC_X86_REG_BP, 'sp': UC_X86_REG_SP}
SREGS = {'cs': UC_X86_REG_CS, 'ds': UC_X86_REG_DS, 'es': UC_X86_REG_ES, 'ss': UC_X86_REG_SS}
OUT = os.path.join(ROOT, 'build', 'optrace')
LIMIT = 2000                                            # executions sampled per site


def load_targets(path):
    t = collections.defaultdict(list)                  # sha1 -> [(space, insn off, at, value, seg, base, index, pid)]
    for line in open(path, encoding='utf-8'):
        f = line.rstrip('\n').split('\t')
        t[f[0]].append((f[2], int(f[3], 16), int(f[4], 16), int(f[5], 16), f[6], f[7], f[8], f[1]))
    return t


def image_info(data):
    """(load image size, {overlay space 'oXXXX': stub image offset}) of an MZ program."""
    if data[:2] != b'MZ':
        return 0, {}
    cblp, cp, _crlc, cparhdr = struct.unpack_from('<4H', data, 2)
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    size = end - cparhdr * 16
    out = {}
    if data[end:end + 4] == b'FBOV':
        _sig, _size, tab, n = struct.unpack_from('<4sIII', data, end)
        for i in range(n):
            seg, _e, flags, _st = struct.unpack_from('<4H', data, tab + 8 * i)
            if flags == 3:                              # an overlaid segment: its stub is at seg * 16
                out['o%04x' % seg] = seg * 16
    return size, out


class Info:
    def __init__(self):
        self.progs = {}                                 # (sha, load seg) -> (image size, stubs)
        self.bufs = collections.defaultdict(set)        # (sha, load seg, space) -> buffer segments seen


def pass1(r, targets, info):
    s = oracle.Session(r, oracle.game_dir_for(r.game), os.path.join(OUT, r.sha1[:12], 'p1'), quiet=True)

    def tick(_t):
        for name, _psp, seg, sha in s.dos.programs:
            if sha not in targets:
                continue
            pi = info.progs.get((sha, seg))
            if pi is None:
                pi = info.progs[(sha, seg)] = image_info(s.dos.read_file(s.dos.norm(name)) or b'')
            for space, off in pi[1].items():
                hdr = bytes(s.m.uc.mem_read(seg * 16 + off, 0x12))
                if hdr[:2] == b'\xcd\x3f':
                    b = struct.unpack_from('<H', hdr, 0x10)[0]
                    if b:
                        info.bufs[(sha, seg, space)].add(b)
    s.m.on_tick.append(tick)
    s.run()
    s.close()


def pass2(r, targets, info):
    s = oracle.Session(r, oracle.game_dir_for(r.game), os.path.join(OUT, r.sha1[:12], 'p2'), quiet=True)
    stats = {}
    sites = collections.defaultdict(list)               # linear -> [(sha, load seg, (stub linear, buffer seg), tg)]
    for (sha, seg), (_size, stubs) in info.progs.items():
        for tg in targets[sha]:
            space, off = tg[0], tg[1]
            if space == 'r':
                sites[seg * 16 + off].append((sha, seg, None, tg))
            elif space in stubs:
                for b in info.bufs.get((sha, seg, space), ()):
                    sites[b * 16 + off].append((sha, seg, (seg * 16 + stubs[space], b), tg))

    def current(addr):
        for _name, _psp, seg, sha in reversed(s.dos.programs):
            pi = info.progs.get((sha, seg))
            size = pi[0] if pi else 0
            if seg * 16 <= addr < seg * 16 + size:
                return sha, seg
        return None

    hits, handles = collections.Counter(), {}

    def hook(uc, addr, _size, _ud):
        hits[addr] += 1
        if hits[addr] >= LIMIT and addr in handles:
            done = all(stats.get((t[0], t[3][0], t[3][1]), [0])[0] >= LIMIT for t in sites[addr])
            if done or hits[addr] >= 10 * LIMIT:
                uc.hook_del(handles.pop(addr))        # enough samples: no more callbacks here
                return
        for sha, seg, ovl, tg in sites.get(addr, ()):
            if ovl is None:
                if current(addr) != (sha, seg):
                    continue
            else:
                stub, bseg = ovl
                hdr = bytes(uc.mem_read(stub, 0x12))
                if hdr[:2] != b'\xcd\x3f' or struct.unpack_from('<H', hdr, 0x10)[0] != bseg:
                    continue
            space, off, at, v, sreg, base, index, pid = tg
            rv = 0
            if base != '-':
                rv += uc.reg_read(REGS[base])
            if index != '-':
                rv += uc.reg_read(REGS[index])
            rv &= 0xFFFF
            sv = (uc.reg_read(SREGS[sreg]) - seg) & 0xFFFF
            k = (sha, space, off)
            e = stats.get(k)
            if e is None:
                e = stats[k] = [0, set(), rv, rv, set(), pid, at, v, sreg]
            e[0] += 1
            if len(e[1]) < 8:
                e[1].add(sv)
            e[2], e[3] = min(e[2], rv), max(e[3], rv)
            if len(e[4]) < 12:
                e[4].add(rv)
    for a in sorted(sites):
        handles[a] = s.m.uc.hook_add(UC_HOOK_CODE, hook, None, a, a)
    s.run()
    s.close()
    return stats, len(sites)


def main(argv):
    if len(argv) < 3:
        print(__doc__)
        return 2
    targets = load_targets(argv[0])
    total = {}
    for rpath in argv[2:]:
        r = rp.load(rpath)
        info = Info()
        pass1(r, targets, info)
        st, nsites = pass2(r, targets, info)
        print('%s: %d programs, %d overlay buffers, %d sites hooked, %d targets executed'
              % (os.path.basename(rpath), len(info.progs), sum(len(x) for x in info.bufs.values()), nsites,
                 len(st)), file=sys.stderr, flush=True)
        for k, e in st.items():
            t = total.get(k)
            if t is None:
                total[k] = e
            else:
                t[0] += e[0]
                t[1] |= e[1]
                t[2], t[3] = min(t[2], e[2]), max(t[3], e[3])
                t[4] |= e[4]
    with open(argv[1], 'w', encoding='utf-8', newline='\n') as fh:
        for (sha, space, off), e in sorted(total.items(), key=lambda x: (x[1][5], x[0][1], x[0][2])):
            fh.write('\t'.join([e[5], space, '%05x' % off, '%05x' % e[6], '%04x' % e[7], e[8], str(e[0]),
                                ','.join('%04x' % x for x in sorted(e[1])), '%04x' % e[2], '%04x' % e[3],
                                ','.join('%04x' % x for x in sorted(e[4]))]) + '\n')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
