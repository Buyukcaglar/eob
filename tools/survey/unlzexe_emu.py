# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because it imports Unicorn, which is GPL-2.0.
"""Unpack an LZEXE-packed DOS EXE by emulating its decompressor stub with Unicorn (no DOS services needed).

Usage: python -I unlzexe_emu.py <packed.exe> <out.bin>
Writes the decompressed, relocated memory image (from the load segment up) and prints the original CS:IP / SS:SP.
The result is an identification aid (strings, code) — not a re-packed MZ file.
"""
import sys, struct
from unicorn import Uc, UC_ARCH_X86, UC_MODE_16, UC_HOOK_CODE
from unicorn.x86_const import (UC_X86_REG_CS, UC_X86_REG_IP, UC_X86_REG_DS, UC_X86_REG_ES, UC_X86_REG_SS,
                               UC_X86_REG_SP)

LOAD = 0x1000  # load segment; PSP at LOAD-0x10


def main(src, dst):
    d = open(src, 'rb').read()
    cblp, cp, crlc, cparhdr, minalloc, maxalloc, ss, sp, _cs, ip, cs = struct.unpack_from('<11H', d, 2)
    hdr = cparhdr * 16
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    mu = Uc(UC_ARCH_X86, UC_MODE_16)
    mu.mem_map(0, 0x100000)
    mu.mem_write(LOAD * 16, d[hdr:end])
    mu.reg_write(UC_X86_REG_DS, LOAD - 0x10)
    mu.reg_write(UC_X86_REG_ES, LOAD - 0x10)
    mu.reg_write(UC_X86_REG_SS, LOAD + ss)
    mu.reg_write(UC_X86_REG_SP, sp)
    mu.reg_write(UC_X86_REG_CS, LOAD + cs)
    mu.reg_write(UC_X86_REG_IP, ip)
    stub_seg = LOAD + cs
    state = {}

    def hook(uc, addr, size, _):
        cur_cs = uc.reg_read(UC_X86_REG_CS)
        if 'moved' not in state and cur_cs != stub_seg:
            state['moved'] = cur_cs          # stub relocates itself upward first
        elif 'moved' in state and cur_cs not in (stub_seg, state['moved']):
            state['oep'] = (cur_cs, uc.reg_read(UC_X86_REG_IP))
            uc.emu_stop()

    mu.hook_add(UC_HOOK_CODE, hook)
    mu.emu_start((LOAD + cs) * 16 + ip, 0x100000, count=50_000_000)
    oep = state.get('oep')
    img = bytes(mu.mem_read(LOAD * 16, 0xA0000 - LOAD * 16))
    open(dst, 'wb').write(img.rstrip(b'\0'))
    print('original entry CS:IP = %04x:%04x (relative %04x), SS:SP = %04x:%04x' % (
        oep[0], oep[1], oep[0] - LOAD, mu.reg_read(UC_X86_REG_SS) - LOAD, mu.reg_read(UC_X86_REG_SP)) if oep else 'OEP not reached')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
