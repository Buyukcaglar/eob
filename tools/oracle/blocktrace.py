# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it runs inside the harness, which imports Unicorn (GPL-2.0).
"""Block trace for runtime coverage (docs/94-phase1.md WP6).

Records every distinct basic block the CPU executes, as raw machine facts; tools/re/runcov.py maps them to the
analysis database. This module does not import the GPL-3.0 analysis tools, so the harness stays GPL-2.0.

Output (TSV, one row per line):
  load   <name> <load segment> <image bytes> <sha1>        a program image was loaded (EXEC, or INT 21h 4B03h
                                                           "load overlay": EOB1 loads EOB.EXE and its drivers so)
  block  <name> <cs> <ip> <size> <bytes>                   a block executed; <name> = the running process;
                                                           bytes as they were in memory when it first ran
  edge   <block> <delta> <to block>                       an indirect call or jump (FF /2../5) at <delta> in
                                                           block row <block> went to the block of row <to block>
                                                           (rows counted from 0 over all rows); once per pair.
                                                           Interrupts and callbacks the harness injects, and the
                                                           start of each CPU slice, break the chain, so neither a
                                                           handler nor a resumed block is taken for a target
A block is listed once per (address, size, bytes) between two loads, so an overlay swapped into the same place, or
code changed at run time, is listed again. A load may reuse memory of an earlier image (EOB1's START.EXE loads
INTRO.EXE and EOB.EXE low), so runcov.py maps a block to the latest load covering it.
"""
import os, struct
from capstone import Cs, CS_ARCH_X86, CS_MODE_16
from unicorn import UC_HOOK_BLOCK
from unicorn import x86_const as X

_md = Cs(CS_ARCH_X86, CS_MODE_16)


def indirect_at(data):
    """Offset of the block's last instruction when it is an indirect call or jump (FF /2../5), else None."""
    last = None
    for i in _md.disasm(data, 0):
        last = i
    if last is None or last.address + last.size != len(data):
        return None
    b = last.bytes
    k = 0
    while k < len(b) - 1 and b[k] in (0x26, 0x2E, 0x36, 0x3E, 0xF2, 0xF3):
        k += 1
    if b[k] == 0xFF and k + 1 < len(b) and 2 <= (b[k + 1] >> 3) & 7 <= 5:
        return last.address
    return None


class BlockTrace:
    def __init__(self, m, dos):
        self.m, self.dos = m, dos
        self.nprog = 0
        self.rows = []
        self.seen = set()
        self.ind = {}                         # block key -> offset of an indirect call/jump ending it, or None
        self.row_of = {}                      # block key -> index of its block row
        self.prev = None                      # (row, delta) of the last block when it ended in one
        self.edges = set()
        m.uc.hook_add(UC_HOOK_BLOCK, self._hook)
        for name in ('interrupt', '_enter_trampoline'):        # flow injected by the harness, not by the code
            orig = getattr(m, name)
            setattr(m, name, self._breaking(orig))
        # the harness runs the CPU in slices of N instructions: a block cut short is resumed in the middle, which is
        # not the target of the indirect call that ends it
        m.uc.emu_start = self._breaking(m.uc.emu_start)

    def _breaking(self, fn):
        def wrapper(*args, **kw):
            self.prev = None
            return fn(*args, **kw)
        return wrapper

    def _sync(self):
        """Pick up images the DOS layer loaded since the last block."""
        while self.nprog < len(self.dos.programs):
            name, _psp, load_seg, sha1 = self.dos.programs[self.nprog]
            self.nprog += 1
            data = self.dos.read_file(self.dos.norm(name)) or b''
            size = 0
            if data[:2] == b'MZ':
                cblp, cp, _r, cparhdr = struct.unpack_from('<4H', data, 2)
                size = cp * 512 - ((512 - cblp) if cblp else 0) - cparhdr * 16
            self.rows.append('load\t%s\t%04x\t%d\t%s' % (os.path.basename(name), load_seg, size, sha1))
            self.seen.clear()                 # a new image may cover memory that held other code
            self.edges.clear()
            self.row_of.clear()
            self.prev = None

    def _hook(self, uc, addr, size, _ud):
        if self.nprog != len(self.dos.programs):
            self._sync()
        data = bytes(uc.mem_read(addr, size))
        key = (addr, size, data)
        if key not in self.seen:
            self.seen.add(key)
            cs = uc.reg_read(X.UC_X86_REG_CS)
            proc = getattr(self.dos, 'proc', None)
            self.row_of[key] = len(self.rows)
            self.rows.append('block\t%s\t%04x\t%04x\t%d\t%s' % (
                proc.name if proc else '-', cs, (addr - cs * 16) & 0xFFFF, size, data.hex()))
        row = self.row_of[key]
        if self.prev is not None:
            e = self.prev + (row,)
            if e not in self.edges:
                self.edges.add(e)
                self.rows.append('edge\t%d\t%d\t%d' % e)
        if key not in self.ind:
            self.ind[key] = indirect_at(data)
        d = self.ind[key]
        self.prev = (row, d) if d is not None else None

    def write(self, path):
        with open(path, 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(self.rows) + '\n')
