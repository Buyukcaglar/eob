# SPDX-License-Identifier: GPL-2.0-or-later
# GPL-2.0-or-later (not 3.0) because the harness imports Unicorn, which is GPL-2.0.
"""EOB3's cut-scene player CINE.EXE in the 16-bit oracle, as the reference of the native player (docs/99-phase5.md
WP10, Q6; the analysis: docs/50-eob3.md, CINE addendum).

CINE paces everything by a counter that the music advances: its XMIDI callback-trigger handler (controller 77h)
counts every trigger of value 7Fh (the word at its data segment 155Dh, offset 31h), and each wait of the player
(the next animation frame, a pause, a fade step) waits for that counter to move. So the pacing is the music's, and
a frame is what the screen shows when a trigger arrives.

CineSession (oracle.py picks it for 'run CINE.EXE'):
  * idles in CINE's wait loops (machine.idle_until_irq): each loop body below is entered only while the counter has
    not moved, and nothing but an interrupt can move it, so virtual time runs to the next interrupt without
    executing the loop. With a high 'cpu ips' in the replay this is the original on a very fast CPU: its work
    between two triggers takes no visible time, which is how the native player behaves, and the run costs only the
    instructions of the work itself;
  * writes OUT/cine.txt: 'T n sha1' for every trigger, n the counter value before it and sha1 the screen at that
    moment (the oracle's 'G' screen: the CRTC's view of the planes, 64000 indices, then the DAC), and 'E n sha1' at
    the end (CINE about to set mode 13h and exec AESOP.EXE, or return when started without the second argument);
    there the session stops.

The addresses are CINE.EXE's (SHA-1 below), paragraph:offset relative to its load segment.
"""
import hashlib, os

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_WRITE

from oracle import Session

CINE_SHA1 = '2fadc969d0a1caa710e4ef77d4fa05ef6aa48bc9'
COUNTER = (0x155D, 0x31)            # the trigger counter (MEL's data segment)
END = (0x0397, 0x0533)              # main: 'mov ax, 13h / int 10h' before the exec of aesop.exe
RETURN = (0x0397, 0x0553)           # main: the return when the second argument is 0
# The first instruction of every wait loop's body: reached only by the loop's back edge, when the counter has not
# moved since the wait began (the loops compare it with the value at the start, ES:[8] of segment 14EDh).
WAITS = [(0x03F4, 0x0D69), (0x03F4, 0x0E68), (0x03F4, 0x0F55),
         (0x0507, 0x012D), (0x0507, 0x022D), (0x0507, 0x0372), (0x0507, 0x04CD),
         (0x0560, 0x013D), (0x0560, 0x047E), (0x0560, 0x07B0), (0x0397, 0x2758),
         (0x063C, 0x0484), (0x063C, 0x0941), (0x063C, 0x0E06), (0x063C, 0x12C3), (0x063C, 0x1966), (0x063C, 0x2013),
         (0x084D, 0x01FF), (0x084D, 0x0446), (0x084D, 0x06E4), (0x084D, 0x0986), (0x084D, 0x0BFE), (0x084D, 0x0E74),
         (0x084D, 0x115B), (0x084D, 0x1418), (0x084D, 0x16D6), (0x084D, 0x1A14), (0x084D, 0x1C27), (0x084D, 0x1E3A),
         (0x084D, 0x204B), (0x084D, 0x2258)]


class CineSession(Session):
    def __init__(self, replay, game_dir, out_dir, **kw):
        self.cine_out = []
        self.cine_done = False
        self.resumed = None
        kw.pop('vm_trace', None)
        super().__init__(replay, game_dir, out_dir, **kw)

    def _start(self, replay):
        super()._start(replay)
        base, _psp, load, digest = self.dos.programs[-1]
        if digest != CINE_SHA1:
            raise SystemExit('%s is not the CINE.EXE this session knows (SHA-1 %s)' % (base, digest))
        m, uc = self.m, self.m.uc
        m.slice = max(m.slice, m.ips // 20000)       # slices of 50 us: a fast CPU's polls skip as far
        m.POLL_MASK = {0x3DA: 0x08}         # the retrace waits poll bit 3; bit 0 (display enable) toggles each read
        lin = lambda sp: ((load + sp[0]) << 4) + sp[1]
        for w in WAITS:
            a = lin(w)
            uc.hook_add(UC_HOOK_CODE, self._wait, None, a, a)
        a = lin(COUNTER)
        uc.hook_add(UC_HOOK_MEM_WRITE, self._trigger, None, a, a + 1)
        for p in (END, RETURN):
            a = lin(p)
            uc.hook_add(UC_HOOK_CODE, self._end, None, a, a)
        self.counter = a = lin(COUNTER)

    def _wait(self, uc, addr, _size, _ud):
        # the hook runs before the instruction, and the CPU comes back to it after the interrupt: run the loop body
        # once then (the counter may have moved), idle at the next arrival
        if self.resumed == addr:
            self.resumed = None
            return
        self.m.idle_until_irq()
        if self.m.idle:
            self.resumed = addr

    def _hash(self):
        kind, data = self.screen()
        return hashlib.sha1(data).hexdigest() if kind == 'G' else kind

    def _trigger(self, uc, access, addr, size, value, _ud):
        n = int.from_bytes(uc.mem_read(self.counter, 2), 'little')
        if addr == self.counter and size >= 1 and (value & 0xFFFF) == (n + 1) & 0xFFFF:
            self.cine_out.append('T %d %s' % (n, self._hash()))

    def _end(self, uc, _addr, _size, _ud):
        if not self.cine_done:
            n = int.from_bytes(uc.mem_read(self.counter, 2), 'little')
            self.cine_out.append('E %d %s' % (n, self._hash()))
            self.cine_done = True
            self.r.end = self.m.tick + 1             # the replay ends here, not early
            self.m.halt()

    def close(self):
        super().close()
        with open(os.path.join(self.out, 'cine.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('CINETRACE 1\n')
            f.writelines(line + '\n' for line in self.cine_out)
