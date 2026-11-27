# SPDX-License-Identifier: GPL-2.0-or-later
"""EOB3 oracle session: Session (oracle.py) on the 32-bit machine (le32.py, dpmi.py), with the program chain of
the AESOP launcher (docs/99-phase5.md §4.1, §4.6).

`run AESOP.EXE eye start` is modelled at the launcher's level: AESOP.EXE (AESOP.C, 16-bit) only checks free DOS
memory, publishes the linear address of its {prg, arg1, arg2} block at 0000:04FA, runs `DOS4GW INTERP.EXE eye start`
and, when INTERP exits with code 127, executes the program INTERP named there. The helpers (CINE.EXE, CHARGEN\\CHGEN.EXE)
end by executing `aesop.exe eye start` again, so the chain is: INTERP → helper → INTERP → ...

Helper modes (replay `config helpers=`): `skip` (default) treats a helper as having run and returned at once (CINE
writes no game files, so the game's state is the same); `cine` runs CINE.EXE SCENE as the scene's replay
tests/replays/eob3-cine-{intro,lich,dark,finale}.txt (tools/oracle/cine.py; its arguments must be the launch's), as
below. `config chgen=NAME` runs CHGEN.EXE as the replay
tests/replays/NAME.txt on the 16-bit oracle (its own input, frames and hashes, in OUT/helpers/N/; the replay's hash
stream gets a `helper` record with its hashes' SHA-1): the files it wrote go into the launch directory of this
session's overlay (CHARGEN), and OUT/helpers.txt lists them (launch number, path, source) for the native VM's
check, which puts the same files in place at the same launch (tools/aesop/check.py, vmrun --helpers).
"""
import hashlib, os, shutil, struct, sys

import le32
import dpmi
from le32 import Machine32, RealView, Fatal
from oracle import Session
from bios import Bios
from dos import Dos

LAUNCH_PARAS = 0x18                      # {char prg[128], arg1[128], arg2[128]} of AESOP.C
INTERP_BASES = (0x00200000, 0x00220000)  # linear load addresses of INTERP.EXE's two objects
HEAP = (0x00400000, le32.MEM_SIZE)


class Session32(Session):
    def __init__(self, *a, vm_trace=False, **kw):
        self.vm_trace = vm_trace
        super().__init__(*a, **kw)

    def _make_machine(self, replay):
        import datetime
        m = self.m = Machine32(ips=replay.ips, pit_divisor=replay.pit_divisor, log=self.log)
        self.rv = RealView(m, dict(eax=0, ebx=0, ecx=0, edx=0, esi=0, edi=0, ebp=0, flags=0, ds=0, es=0, fs=0,
                                   gs=0, ss=0, sp=0))
        clock = datetime.datetime.fromisoformat(replay.clock)
        secs = clock.hour * 3600 + clock.minute * 60 + clock.second
        self.bios = Bios(self.rv, secs * 1193182 // 65536,
                         mouse_present=replay.config.get('mouse', 'yes') != 'no')
        self.bios.mouse.sx = self.bios.mouse.sy = 8      # MOUSE.C: ranges and positions in 1/8 pixels
        self.dos = Dos(self.rv, self.bios, self.game_dir, self.overlay, clock)
        self.x = dpmi.Dos4gw(m, self.dos, self.bios, *HEAP)
        self.x.on_exit = self.on_exit
        self.helpers = replay.config.get('helpers', 'skip')
        self.chgen = replay.config.get('chgen')
        self.launches = []
        self.helper_files = []            # (launch number, path, source file)
        import aesop_trace
        self.trace_vm = aesop_trace.AesopTrace(m, INTERP_BASES, record=self.vm_trace)
        self.trace_vm.screen = lambda: self.screen()[1]
        if os.environ.get('EOB_INSPECT'):       # the inspector's views at each mark (tools/inspect/check.py)
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'inspect'))
            import eyeres, views
            self.trace_vm.inspect = (views.views3, eyeres.Res(os.path.join(self.game_dir, 'EYE.RES')))
        return m

    def inject(self, kind, args):
        super().inject(kind, args)
        if kind == 'mark':
            self.trace_vm.mark()          # its frame at the next sync point (Q3)

    def _start(self, replay):
        args = replay.args.split()
        if replay.run == 'AESOP.EXE':
            self.launch_seg, _ = self.dos.alloc(LAUNCH_PARAS, 0x0008)
            self.rv.write(0, 0x4FA, struct.pack('<I', self.launch_seg * 16))
        self.interp_args = ' '.join(args)
        self._run_interp()

    def _run_interp(self):
        data = self.dos.read_file('INTERP.EXE')
        if data is None:
            raise SystemExit('no INTERP.EXE in %s' % self.game_dir)
        le = le32.LE(data, 'INTERP.EXE')
        self.x.start('C:\\INTERP.EXE', (' ' + self.interp_args).encode('latin1'), le, list(INTERP_BASES))
        self.log('run INTERP.EXE %s' % self.interp_args)

    def on_exit(self, code):
        if code != 127 or not hasattr(self, 'launch_seg'):
            return False
        block = self.rv.read(self.launch_seg, 0, LAUNCH_PARAS * 16)
        prg, a1, a2 = (block[i * 128:(i + 1) * 128].split(b'\0', 1)[0].decode('latin1') for i in range(3))
        self.launches.append((self.m.tick, prg, a1, a2))
        self.record('launch', ' '.join(x for x in (prg, a1, a2) if x))
        if not self.quiet:
            print('  launch %s %s %s at tick %d' % (prg, a1, a2, self.m.tick))
        name = os.path.basename(self.dos.norm(prg))
        if name == 'CHGEN.EXE' and self.chgen:
            self._run_helper(prg, self.chgen)
        elif name == 'CINE.EXE' and self.helpers == 'cine':
            scenes = {'1': 'intro', '2': 'lich', '3': 'dark', '4': 'finale'}
            if a1 not in scenes:
                raise Fatal('launch of %s %s %s: no such scene' % (prg, a1, a2))
            self._run_helper(prg, 'eob3-cine-' + scenes[a1], ' '.join(x for x in (a1, a2) if x))
        elif self.helpers != 'skip' or name != 'CINE.EXE':
            raise Fatal('launch of %s (helpers=%s) is not supported yet' % (prg, self.helpers))
        else:
            self.log('helper %s %s %s skipped' % (prg, a1, a2))
        self.interp_args = 'eye start'
        self._run_interp()
        return True

    def _run_helper(self, prg, name, args=None):
        """the helper as replay NAME on the 16-bit oracle (its arguments must be args when given); its written files
        into the launch directory"""
        import replay as rp
        from oracle import session_class, game_dir_for
        n = len(self.launches)
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'tests',
                            'replays', name + '.txt')
        r = rp.load(path)
        if args is not None and r.args != args:
            raise Fatal('helper %s %s: replay %s runs %s %s' % (prg, args, name, r.run, r.args))
        out = os.path.join(self.out, 'helpers', str(n))
        s = session_class(r)(r, game_dir_for(r.game), out, quiet=True)
        fatal = s.run()
        s.close()
        if fatal:
            raise Fatal('helper %s (replay %s): %s' % (prg, name, fatal))
        text = s.hashes()
        with open(os.path.join(out, name + '.hashes'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(text)
        self.record('helper', '%s %s' % (name, hashlib.sha1(text.encode()).hexdigest()))
        # launch() changes to the helper's directory before INTERP exits (the DOS model keeps the root): the request
        d = (self.dos.norm(prg).replace('\\', '/').rpartition('/')[0] or
             getattr(self.dos, 'chdir_request', '').replace('\\', '/')).strip('/')
        for root, _, files in os.walk(s.overlay):
            for f in sorted(files):
                src = os.path.join(root, f)
                rel = '/'.join(x for x in (d, os.path.relpath(src, s.overlay).replace(os.sep, '/')) if x and x != '.')
                dst = os.path.join(self.overlay, *rel.split('/'))
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copyfile(src, dst)
                self.helper_files.append((n, rel, os.path.abspath(src)))
        self.log('helper %s ran as replay %s at tick %d' % (prg, name, self.m.tick))
        if not self.quiet:
            print('  helper %s: replay %s, %d files' % (prg, name, sum(1 for x in self.helper_files if x[0] == n)))

    def close(self):
        super().close()
        seeds = os.path.join(self.out, 'seeds')           # the replay's seed files, for the native VM's check
        shutil.rmtree(seeds, ignore_errors=True)
        os.makedirs(seeds)
        __import__('oracle').write_seeds(self.r, seeds)
        with open(os.path.join(self.out, 'helpers.txt'), 'w', encoding='utf-8', newline='\n') as f:
            for n, rel, src in self.helper_files:
                f.write('%d\t%s\t%s\n' % (n, rel, src))
        if self.trace_vm.inspect:
            with open(os.path.join(self.out, 'inspect.txt'), 'w', encoding='utf-8', newline='\n') as f:
                f.write('\n'.join(self.trace_vm.inspect_lines) + '\n')
        if self.vm_trace:
            with open(os.path.join(self.out, 'vmtrace.txt'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(self.trace_vm.text())
            with open(os.path.join(self.out, 'vmsched.txt'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(self.trace_vm.sched_text())

    def report(self, fatal):
        rep = super().report(fatal)
        rep['launches'] = [dict(tick=t, prg=p, arg1=a, arg2=b) for t, p, a, b in self.launches]
        rep['sb'] = [list(x) for x in self.m.sb.log[:200]]
        return rep
