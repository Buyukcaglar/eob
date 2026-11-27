# SPDX-License-Identifier: GPL-2.0-or-later
"""DOS HLE (INT 20h/21h): memory (real MCB chain), files on a read-only game directory plus a writable overlay,
EXEC and load-overlay of MZ programs, process exit and parent resume (docs/93-hle.md §5)."""
import datetime, fnmatch, hashlib, os, struct

from machine import BIOS_SEG, PLAIN_IRET, Fatal

FIRST_MCB = 0x0700          # environment MCB of the first program; its PSP is then at 0800h
MEM_TOP = 0xA000
DOS_SEG = 0x0060            # InDOS flag and other DOS-internal bytes
FILE_TIME = (0x6000, 0x1621)  # 12:00:00, 1991-01-01 for every file (directory listings must not leak host times)

E_FUNC, E_NOFILE, E_NOPATH, E_HANDLES, E_ACCESS, E_HANDLE, E_MCB, E_MEM, E_BLOCK = 1, 2, 3, 4, 5, 6, 7, 8, 9
E_NOMORE = 0x12


class VFile:
    def __init__(self, name, data, writable):
        self.name, self.data, self.writable = name, bytearray(data), writable
        self.pos = 0
        self.dirty = False
        self.refs = 1


class Process:
    def __init__(self, psp, name, env_seg, parent=None, resume=None):
        self.psp, self.name, self.env_seg, self.parent, self.resume = psp, name, env_seg, parent, resume
        self.dta = (psp, 0x80)
        self.load_seg = psp + 0x10


class Dos:
    def __init__(self, m, bios, gamedir, overlay, clock, exe_hashes=None, on_exec=None, base_shift=0):
        self.m, self.bios = m, bios
        self.base_shift = base_shift         # paragraphs the first program is loaded below 0800h (rebuilt runs)
        self.gamedir, self.overlay = gamedir, overlay
        self.clock = clock                   # datetime of power-on
        self.exe_hashes = exe_hashes         # allowed SHA-1s of programs (None = any)
        self.on_exec = on_exec or (lambda name, psp, seg: None)
        self.on_load = lambda name, seg: None       # DOS 4B03h (load overlay): base name, load segment
        self.handles = {}
        self.deleted = set()
        self.last_error = 0
        self.return_code = 0
        self.proc = None
        self.finds = {}
        self.ctrl_break = 0
        self.date_offset = datetime.timedelta(0)
        self.programs = []                   # (name, psp, load segment, sha1) of every program loaded
        self._init_mcb()
        for n in (0x20, 0x21):
            m.handlers[n] = self.int21 if n == 0x21 else self.int20
        m.handlers[0x2F] = self.int2f
        m.handlers[0x28] = lambda m: None

    # ---- memory control blocks ---------------------------------------------------------------------------
    def _mcb(self, seg, kind, owner, size):
        self.m.write(seg, 0, struct.pack('<BHH', kind, owner, size) + bytes(11))

    def _init_mcb(self):
        self._mcb(FIRST_MCB, ord('Z'), 0, MEM_TOP - FIRST_MCB - 1)

    def blocks(self):
        seg = FIRST_MCB
        while True:
            kind, owner, size = struct.unpack('<BHH', self.m.read(seg, 0, 5))
            if kind not in (0x4D, 0x5A):
                raise Fatal('memory control block chain corrupt at %04x' % seg)
            yield seg, kind, owner, size
            if kind == 0x5A:
                return
            seg += size + 1

    def _merge(self):
        bl = list(self.blocks())
        i = 0
        while i < len(bl) - 1:
            seg, kind, owner, size = bl[i]
            nseg, nkind, nowner, nsize = bl[i + 1]
            if owner == 0 and nowner == 0:
                bl[i] = (seg, nkind, 0, size + nsize + 1)
                self._mcb(seg, nkind, 0, size + nsize + 1)
                del bl[i + 1]
            else:
                i += 1

    def alloc(self, paras, owner):
        """Segment of a new block, or (None, largest free)."""
        self._merge()
        largest = 0
        for seg, kind, own, size in self.blocks():
            if own == 0:
                if size >= paras:
                    if size > paras:
                        self._mcb(seg + paras + 1, kind, 0, size - paras - 1)
                        kind = 0x4D
                    self._mcb(seg, kind, owner, paras)
                    return seg + 1, None
                largest = max(largest, size)
        return None, largest

    def set_owner(self, seg, owner):
        self.m.ww(seg - 1, 1, owner)

    def free(self, seg):
        mcb = seg - 1
        for s, kind, own, size in self.blocks():
            if s == mcb:
                self._mcb(s, kind, 0, size)
                return True
        return False

    def resize(self, seg, paras):
        """(ok, largest possible size)."""
        mcb = seg - 1
        self._merge()
        bl = list(self.blocks())
        for i, (s, kind, own, size) in enumerate(bl):
            if s != mcb:
                continue
            avail = size
            nxt = bl[i + 1] if i + 1 < len(bl) else None
            if nxt and nxt[2] == 0:
                avail = size + nxt[3] + 1
            if paras > avail:
                return False, avail
            last_kind = nxt[1] if nxt and nxt[2] == 0 else kind
            if nxt and nxt[2] == 0:
                kind = last_kind
            if paras < avail:
                self._mcb(s + paras + 1, kind, 0, avail - paras - 1)
                kind = 0x4D
            self._mcb(s, kind, own, paras)
            return True, paras
        return False, 0

    def free_owner(self, psp):
        for s, kind, own, size in list(self.blocks()):
            if own == psp:
                self._mcb(s, kind, 0, size)
        self._merge()

    # ---- file system --------------------------------------------------------------------------------------
    def norm(self, path):
        p = path.replace('/', '\\').upper()
        if len(p) > 1 and p[1] == ':':
            p = p[2:]
        parts = [x for x in p.split('\\') if x and x != '.']
        return '\\'.join(parts)

    def _real(self, base, name):
        """Case-insensitive lookup of a relative DOS name below base."""
        cur = base
        for part in name.split('\\'):
            try:
                hit = next((f for f in os.listdir(cur) if f.upper() == part), None)
            except (FileNotFoundError, NotADirectoryError):
                return None
            if hit is None:
                return None
            cur = os.path.join(cur, hit)
        return cur

    def exists(self, name):
        if name in self.deleted:
            return None
        for base in (self.overlay, self.gamedir):
            r = self._real(base, name)
            if r and os.path.isfile(r):
                return r
        return None

    def listdir(self, dirname):
        names = set()
        for base in (self.overlay, self.gamedir):
            r = self._real(base, dirname) if dirname else base
            if r and os.path.isdir(r):
                for f in os.listdir(r):
                    full = os.path.join(r, f)
                    up = (dirname + '\\' if dirname else '') + f.upper()
                    if up not in self.deleted:
                        names.add((f.upper(), os.path.isdir(full)))
        return sorted(names)

    def read_file(self, name):
        r = self.exists(name)
        if r is None:
            return None
        with open(r, 'rb') as f:
            return f.read()

    def flush(self, vf):
        if vf.dirty:
            target = os.path.join(self.overlay, *vf.name.split('\\'))
            os.makedirs(os.path.dirname(target), exist_ok=True)
            with open(target, 'wb') as f:
                f.write(vf.data)
            vf.dirty = False
            self.deleted.discard(vf.name)

    def new_handle(self, vf):
        for h in range(5, 255):
            if h not in self.handles:
                self.handles[h] = vf
                return h
        return None

    # ---- processes ---------------------------------------------------------------------------------------
    def env_block(self, name, parent_env=None):
        if parent_env is None:
            strings = [b'COMSPEC=C:\\COMMAND.COM', b'PATH=C:\\', b'PROMPT=$P$G']
        else:
            strings = []
            data = self.m.read(parent_env, 0, 0x8000)
            p = 0
            while data[p] != 0:
                e = data.index(b'\0', p)
                strings.append(data[p:e])
                p = e + 1
        blob = b'\0'.join(strings) + b'\0\0' + b'\x01\x00' + b'C:\\' + name.encode('latin1') + b'\0'
        return blob

    def load_mz(self, name, data, load_seg, reloc):
        if data[:2] not in (b'MZ', b'ZM'):
            raise Fatal('%s is not an MZ executable' % name)
        cblp, cp, crlc, cparhdr, minalloc, maxalloc, ss, sp, _cs, ip, cs, lfarlc = struct.unpack_from('<12H', data, 2)
        hdr = cparhdr * 16
        end = cp * 512 - ((512 - cblp) if cblp else 0)
        image = data[hdr:end]
        self.m.write(load_seg, 0, image)
        for i in range(crlc):
            off, seg = struct.unpack_from('<HH', data, lfarlc + 4 * i)
            v = self.m.rw(load_seg + seg, off)
            self.m.ww(load_seg + seg, off, v + reloc)
        return dict(paras=(len(image) + 15) // 16, minalloc=minalloc, maxalloc=maxalloc,
                    ss=ss + reloc, sp=sp, cs=cs + reloc, ip=ip)

    def exec(self, name, tail, parent=None, env_seg=None, fcbs=None):
        """Create a process for program `name` (DOS path) and set the CPU to its entry point."""
        m = self.m
        dname = self.norm(name)
        data = self.read_file(dname)
        if data is None:
            return E_NOFILE
        digest = hashlib.sha1(data).hexdigest()
        if self.exe_hashes is not None and digest not in self.exe_hashes:
            raise Fatal('program %s (SHA-1 %s) is not listed in the replay header' % (dname, digest))
        env = self.env_block(dname, env_seg)
        env_paras = max(0x10, (len(env) + 15) // 16)
        if parent is None:
            env_paras = 0xFE - self.base_shift     # pins the first PSP at 0800h (less the shift of a rebuilt run)
            if env_paras < max(0x10, (len(env) + 15) // 16):
                raise Fatal('cannot load %s %d paragraphs low: no room for its environment' % (dname, self.base_shift))
        eseg, largest = self.alloc(env_paras, 0xFFFF)
        if eseg is None:
            return E_MEM
        m.write(eseg, 0, env.ljust(env_paras * 16, b'\0'))
        cblp, cp, _r, cparhdr, minalloc, maxalloc = struct.unpack_from('<6H', data, 2)
        img_paras = ((cp * 512 - ((512 - cblp) if cblp else 0)) - cparhdr * 16 + 15) // 16
        need = 0x10 + img_paras + minalloc
        _s, largest = self.alloc(0xFFFF, 0)          # query the largest block
        want = min(largest, 0x10 + img_paras + maxalloc) if maxalloc else need
        if largest < need:
            self.free(eseg)
            return E_MEM
        psp, _l = self.alloc(max(need, want), 0xFFFF)
        self.set_owner(psp, psp)
        self.set_owner(eseg, psp)
        size = struct.unpack('<H', m.read(psp - 1, 3, 2))[0]
        info = self.load_mz(dname, data, psp + 0x10, psp + 0x10)
        self.build_psp(psp, psp + size, eseg, parent.psp if parent else psp, tail, fcbs)
        base = os.path.basename(dname)
        proc = Process(psp, base, eseg, parent)
        self.programs.append((base, psp, psp + 0x10, digest))
        self.proc = proc
        m.w('ax', 0)
        m.w('bx', 0)
        m.w('cx', 0x00FF)
        m.w('dx', psp)
        m.w('ds', psp)
        m.w('es', psp)
        m.w('si', info['ip'])
        m.w('di', info['sp'])
        m.w('bp', 0x091C)
        m.w('ss', info['ss'])
        m.w('sp', info['sp'])
        m.w('flags', 0x7202)
        m.jump(info['cs'], info['ip'])
        m.log('exec %s psp=%04x load=%04x size=%d paras sha1=%s' % (base, psp, psp + 0x10, size, digest))
        self.on_exec(base, psp, psp + 0x10)
        return 0

    def build_psp(self, psp, top, env, parent_psp, tail, fcbs=None):
        m = self.m
        p = bytearray(256)
        p[0:2] = b'\xcd\x20'
        struct.pack_into('<H', p, 2, top)
        p[5] = 0x9A                                   # call far to the DOS dispatcher (CP/M entry)
        struct.pack_into('<HH', p, 6, 0x0100 + 4 * 0x21, BIOS_SEG)
        for i, n in enumerate((0x22, 0x23, 0x24)):
            seg, off = m.ivt(n)
            struct.pack_into('<HH', p, 0x0A + 4 * i, off, seg)
        struct.pack_into('<H', p, 0x16, parent_psp)
        p[0x18:0x2C] = bytes((1, 1, 1, 0, 2) + (0xFF,) * 15)
        struct.pack_into('<H', p, 0x2C, env)
        struct.pack_into('<HHI', p, 0x32, 20, 0x18, 0)
        struct.pack_into('<HH', p, 0x34, 0x18, psp)
        p[0x50:0x53] = b'\xcd\x21\xcb'
        for off in (0x5C, 0x6C):
            p[off] = 0
            p[off + 1:off + 12] = b' ' * 11
        if fcbs:
            for off, (seg, o) in zip((0x5C, 0x6C), fcbs):
                if seg or o:
                    p[off:off + 16] = m.read(seg, o, 16)
        t = tail[:126]
        p[0x80] = len(t)
        p[0x81:0x81 + len(t)] = t
        p[0x81 + len(t)] = 13
        m.write(psp, 0, bytes(p))

    def terminate(self, code):
        m = self.m
        proc = self.proc
        for i, n in enumerate((0x22, 0x23, 0x24)):
            off, seg = struct.unpack('<HH', m.read(proc.psp, 0x0A + 4 * i, 4))
            m.set_ivt(n, seg, off)
        self.free_owner(proc.psp)
        self.return_code = code
        m.log('exit %s code=%d' % (proc.name, code))
        if proc.parent is None:
            for vf in self.handles.values():
                self.flush(vf)
            m.halt()
            return
        self.proc = proc.parent
        regs = proc.resume
        m.set_regs(dict(regs, cs=BIOS_SEG, ip=PLAIN_IRET))
        ss, sp = regs['ss'], regs['sp']
        m.ww(ss, sp + 4, m.rw(ss, sp + 4) & ~1)       # CF=0 in the caller's FLAGS
        m.w('ax', 0)

    # ---- INT 21h -----------------------------------------------------------------------------------------
    def ok(self):
        self.m.cf(False)

    def err(self, code):
        self.last_error = code
        self.m.w('ax', code)
        self.m.cf(True)

    def int20(self, m):
        self.terminate(0)

    def int2f(self, m):
        m.counts['int2F/%04X' % m.r('ax')] += 1

    def console_in(self, remove=True):
        k = self.bios.get_key(remove)
        return None if k is None else k & 0xFF

    def int21(self, m):
        ah = m.r('ah')
        al = m.r('al')
        m.counts['int21/%02X' % ah] += 1
        fn = getattr(self, 'f%02X' % ah, None)
        if fn is None:
            m.unhandled['int21/%02X' % ah] += 1
            m.log('unhandled INT 21h AH=%02X AL=%02X at %04x:%04x' % ((ah, al) + m.caller()))
            self.err(E_FUNC)
            return
        fn(m, al)

    def f00(self, m, al):
        self.terminate(0)

    def f01(self, m, al):
        c = self.console_in()
        if c is None:
            m.retry_int()
            return
        self.bios.tty(c)
        m.w('al', c)

    def f02(self, m, al):
        self.bios.tty(m.r('dl'))

    def f06(self, m, al):
        dl = m.r('dl')
        if dl != 0xFF:
            self.bios.tty(dl)
            return
        c = self.console_in()
        m.zf(c is None)
        if c is None:
            m.request_skip()
        m.w('al', c or 0)

    def f07(self, m, al):
        c = self.console_in()
        if c is None:
            m.retry_int()
            return
        m.w('al', c)

    f08 = f07

    def f09(self, m, al):
        s = m.read(m.r('ds'), m.r('dx'), 4096)
        self.bios.write_text(s.split(b'$', 1)[0])

    def f0B(self, m, al):
        k = self.bios.get_key(False)
        m.w('al', 0xFF if k is not None else 0)
        if k is None:
            m.request_skip()

    def f0C(self, m, al):
        while self.bios.get_key(True) is not None:
            pass
        if al in (1, 6, 7, 8, 0x0A):
            m.w('ah', al)
            self.int21(m)

    def f0E(self, m, al):
        m.w('al', 26)

    def f19(self, m, al):
        m.w('al', 2)

    def f1A(self, m, al):
        self.proc.dta = (m.r('ds'), m.r('dx'))

    def f25(self, m, al):
        m.set_ivt(al, m.r('ds'), m.r('dx'))
        m.log('set vector %02X = %04x:%04x' % (al, m.r('ds'), m.r('dx')))

    def f29(self, m, al):
        ds, si, es, di = m.r('ds'), m.r('si'), m.r('es'), m.r('di')
        s = m.read(ds, si, 128)
        p = 0
        if al & 1:
            while p < len(s) and s[p] in b' \t;,=+':
                p += 1
        fcb = bytearray(m.read(es, di, 12))
        drive = 0
        if p + 1 < len(s) and s[p + 1:p + 2] == b':' and chr(s[p]).isalpha():
            drive = (s[p] & 0xDF) - 0x40
            p += 2
        if drive or not al & 2:
            fcb[0] = drive
        stop = b' \t;,=+/"[]|<>.:\r\0'
        wild = False

        def field(n, pos, keep):
            nonlocal wild
            out = b''
            while pos < len(s) and s[pos] not in stop and len(out) < n:
                c = s[pos]
                if c == ord('*'):
                    out = out.ljust(n, b'?')
                    wild = True
                elif c == ord('?'):
                    wild = True
                    out += b'?'
                else:
                    out += bytes((c,)).upper()
                pos += 1
            while pos < len(s) and s[pos] not in stop:
                pos += 1
            return out, pos

        name, p = field(8, p, al & 4)
        if name or not al & 4:
            fcb[1:9] = name.ljust(8, b' ')
        if p < len(s) and s[p] == ord('.'):
            ext, p = field(3, p + 1, al & 8)
            fcb[9:12] = ext.ljust(3, b' ')
        elif not al & 8:
            fcb[9:12] = b'   '
        m.write(es, di, bytes(fcb))
        m.w('si', si + p)
        m.w('al', 1 if wild else 0)

    def f2A(self, m, al):
        d = (self.clock + self.date_offset + datetime.timedelta(seconds=m.seconds())).date()
        m.w('cx', d.year)
        m.w('dx', (d.month << 8) | d.day)
        m.w('al', (d.weekday() + 1) % 7)

    def f2B(self, m, al):
        m.w('al', 0)

    def f2C(self, m, al):
        t = self.clock + self.date_offset + datetime.timedelta(seconds=m.seconds())
        m.w('cx', (t.hour << 8) | t.minute)
        m.w('dx', (t.second << 8) | (t.microsecond // 10000))

    def f2D(self, m, al):
        m.w('al', 0)

    def f2F(self, m, al):
        seg, off = self.proc.dta
        m.w('es', seg)
        m.w('bx', off)

    def f30(self, m, al):
        m.w('ax', 0x0005)
        m.w('bx', 0)
        m.w('cx', 0)

    def f33(self, m, al):
        if al == 0:
            m.w('dl', self.ctrl_break)
        elif al == 1:
            self.ctrl_break = m.r('dl') & 1
        elif al == 5:
            m.w('dl', 3)
        elif al == 6:
            m.w('bx', 0x0005)
            m.w('dx', 0)

    def f34(self, m, al):
        m.w('es', DOS_SEG)
        m.w('bx', 0)

    def f35(self, m, al):
        seg, off = m.ivt(al)
        m.w('es', seg)
        m.w('bx', off)

    def f36(self, m, al):
        m.w('ax', 64)
        m.w('bx', 0x7FFF)
        m.w('cx', 512)
        m.w('dx', 0xFFFF)

    def f37(self, m, al):
        if al == 0:
            m.w('dl', ord('/'))
        m.w('al', 0)

    def f39(self, m, al):
        os.makedirs(os.path.join(self.overlay, *self.norm(m.asciiz(m.r('ds'), m.r('dx'))).split('\\')), exist_ok=True)
        self.ok()

    def f3B(self, m, al):
        p = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        self.chdir_request = p            # only the root is modelled; EOB3's launch() changes to the helper's
        if p == '' or p in ('..',):
            self.ok()
        else:
            self.err(E_NOPATH)

    def f3C(self, m, al):
        name = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        h = self.new_handle(VFile(name, b'', True))
        if h is None:
            return self.err(E_HANDLES)
        self.handles[h].dirty = True
        self.deleted.discard(name)
        m.log('create %s -> %d' % (name, h))
        m.w('ax', h)
        self.ok()

    def f5B(self, m, al):
        name = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        if self.exists(name):
            return self.err(0x50)
        self.f3C(m, al)

    def f3D(self, m, al):
        name = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        data = self.read_file(name)
        if data is None:
            m.log('open %s: not found' % name)
            return self.err(E_NOFILE)
        h = self.new_handle(VFile(name, data, (al & 3) != 0))
        if h is None:
            return self.err(E_HANDLES)
        m.log('open %s mode=%02x -> %d (%d bytes)' % (name, al, h, len(data)))
        m.w('ax', h)
        self.ok()

    def _handle(self, m):
        h = m.r('bx')
        if h <= 4:
            return h
        vf = self.handles.get(h)
        if vf is None:
            self.err(E_HANDLE)
        return vf

    def f3E(self, m, al):
        h = m.r('bx')
        if h <= 4:
            return self.ok()
        vf = self.handles.pop(h, None)
        if vf is None:
            return self.err(E_HANDLE)
        vf.refs -= 1
        if vf.refs <= 0:
            self.flush(vf)
        self.ok()

    def f3F(self, m, al):
        vf = self._handle(m)
        if vf is None:
            return
        n = m.r('cx')
        if isinstance(vf, int):
            if vf == 0:
                c = self.console_in()
                if c is None:
                    m.retry_int()
                    return
                m.write(m.r('ds'), m.r('dx'), bytes((c,)))
                m.w('ax', 1)
            else:
                m.w('ax', 0)
            return self.ok()
        chunk = bytes(vf.data[vf.pos:vf.pos + n])
        m.write(m.r('ds'), m.r('dx'), chunk)
        vf.pos += len(chunk)
        m.w('ax', len(chunk))
        self.ok()

    def f40(self, m, al):
        vf = self._handle(m)
        if vf is None:
            return
        n = m.r('cx')
        data = m.read(m.r('ds'), m.r('dx'), n)
        if isinstance(vf, int):
            if vf in (1, 2):
                self.bios.write_text(data)
            m.w('ax', n)
            return self.ok()
        if n == 0:
            del vf.data[vf.pos:]
        else:
            if vf.pos > len(vf.data):
                vf.data.extend(bytes(vf.pos - len(vf.data)))
            vf.data[vf.pos:vf.pos + n] = data
            vf.pos += n
        vf.dirty = True
        m.w('ax', n)
        self.ok()

    def f41(self, m, al):
        name = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        if not self.exists(name):
            return self.err(E_NOFILE)
        r = self._real(self.overlay, name)
        if r and os.path.isfile(r):
            os.remove(r)
        if self._real(self.gamedir, name):
            self.deleted.add(name)
        self.ok()

    def f42(self, m, al):
        vf = self._handle(m)
        if vf is None:
            return
        off = (m.r('cx') << 16) | m.r('dx')
        if off & 0x80000000:
            off -= 1 << 32
        if isinstance(vf, int):
            m.w('ax', 0)
            m.w('dx', 0)
            return self.ok()
        base = {0: 0, 1: vf.pos, 2: len(vf.data)}.get(al)
        if base is None:
            return self.err(E_FUNC)
        vf.pos = max(0, base + off)
        m.w('ax', vf.pos & 0xFFFF)
        m.w('dx', vf.pos >> 16)
        self.ok()

    def f43(self, m, al):
        name = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        if not self.exists(name):
            return self.err(E_NOFILE)
        if al == 0:
            m.w('cx', 0x20)
        self.ok()

    def f44(self, m, al):
        h = m.r('bx')
        if al == 0x00:
            if h <= 4:
                m.w('dx', (0x80D3, 0x80D3, 0x80D3, 0x80C0, 0xA0C0)[h])
            elif h in self.handles:
                m.w('dx', 0x0002)
            else:
                return self.err(E_HANDLE)
            m.w('ax', m.r('dx'))
        elif al == 0x01:
            pass
        elif al == 0x06:
            m.w('al', 0xFF)
        elif al == 0x07:
            m.w('al', 0xFF)
        elif al == 0x08:
            m.w('ax', 1)
        elif al == 0x09:
            m.w('dx', 0)
        elif al == 0x0E:
            m.w('al', 0)
        else:
            return self.err(E_FUNC)
        self.ok()

    def f45(self, m, al):
        vf = self._handle(m)
        if vf is None:
            return
        if isinstance(vf, int):
            m.w('ax', vf)
            return self.ok()
        vf.refs += 1
        h = self.new_handle(vf)
        m.w('ax', h)
        self.ok()

    def f46(self, m, al):
        vf = self._handle(m)
        if vf is None:
            return
        if not isinstance(vf, int):
            vf.refs += 1
            self.handles[m.r('cx')] = vf
        self.ok()

    def f47(self, m, al):
        m.write(m.r('ds'), m.r('si'), b'\0')
        m.w('ax', 0x0100)
        self.ok()

    def f48(self, m, al):
        seg, largest = self.alloc(m.r('bx'), self.proc.psp)
        if seg is None:
            m.w('bx', largest)
            m.log('alloc %d paras failed (largest %d)' % (m.r('bx'), largest))
            return self.err(E_MEM)
        m.w('ax', seg)
        self.ok()

    def f49(self, m, al):
        if not self.free(m.r('es')):
            return self.err(E_BLOCK)
        self.ok()

    def f4A(self, m, al):
        ok, size = self.resize(m.r('es'), m.r('bx'))
        if not ok:
            m.w('bx', size)
            return self.err(E_MEM)
        self.ok()

    def f4B(self, m, al):
        name = m.asciiz(m.r('ds'), m.r('dx'))
        es, bx = m.r('es'), m.r('bx')
        if al == 0x03:                                 # load overlay
            load_seg, reloc = struct.unpack('<HH', m.read(es, bx, 4))
            data = self.read_file(self.norm(name))
            if data is None:
                return self.err(E_NOFILE)
            self.load_mz(name, data, load_seg, reloc)
            m.log('load overlay %s at %04x reloc %04x' % (self.norm(name), load_seg, reloc))
            self.programs.append((os.path.basename(self.norm(name)), 0, load_seg, hashlib.sha1(data).hexdigest()))
            self.on_load(os.path.basename(self.norm(name)), load_seg)
            return self.ok()
        if al != 0x00:
            return self.err(E_FUNC)
        env, toff, tseg, f1o, f1s, f2o, f2s = struct.unpack('<HHHHHHH', m.read(es, bx, 14))
        tail = m.read(tseg, toff + 1, m.read(tseg, toff, 1)[0])
        resume = m.regs()                              # SS:SP still points at the INT 21h frame
        parent = self.proc
        rc = self.exec(name, tail, parent=parent, env_seg=env or m.rw(parent.psp, 0x2C), fcbs=((f1s, f1o), (f2s, f2o)))
        if rc:
            m.log('exec %s failed: %d' % (name, rc))
            self.err(rc)
            return
        self.proc.resume = resume

    def f4C(self, m, al):
        self.terminate(al)

    def f4D(self, m, al):
        m.w('ax', self.return_code)
        self.ok()

    def _find(self, m, pattern, attr):
        name = self.norm(pattern)
        d, _, pat = name.rpartition('\\')
        hits = [(n, isdir) for n, isdir in self.listdir(d)
                if fnmatch.fnmatchcase(n, pat.replace('*.*', '*')) and (not isdir or attr & 0x10)]
        return d, hits

    def _put_find(self, m, d, hits, idx):
        seg, off = self.proc.dta
        if idx >= len(hits):
            return self.err(E_NOMORE)
        n, isdir = hits[idx]
        full = (d + '\\' if d else '') + n
        size = 0 if isdir else len(self.read_file(full) or b'')
        rec = bytearray(43)
        rec[0] = 3
        struct.pack_into('<HH', rec, 13, idx + 1, id(hits) & 0xFFFF)
        rec[0x15] = 0x10 if isdir else 0x20
        struct.pack_into('<HHI', rec, 0x16, FILE_TIME[0], FILE_TIME[1], size)
        rec[0x1E:0x1E + len(n)] = n.encode('latin1')
        m.write(seg, off, bytes(rec))
        self.ok()

    def f4E(self, m, al):
        d, hits = self._find(m, m.asciiz(m.r('ds'), m.r('dx')), m.r('cx'))
        seg, off = self.proc.dta
        key = (seg, off)
        self.finds[key] = (d, hits, 0)
        if not hits:
            return self.err(E_NOFILE)
        self._put_find(m, d, hits, 0)

    def f4F(self, m, al):
        key = self.proc.dta
        if key not in self.finds:
            return self.err(E_NOMORE)
        d, hits, i = self.finds[key]
        self.finds[key] = (d, hits, i + 1)
        self._put_find(m, d, hits, i + 1)

    def f50(self, m, al):
        pass

    def f51(self, m, al):
        m.w('bx', self.proc.psp)

    f62 = f51

    def f54(self, m, al):
        m.w('al', 0)

    def f56(self, m, al):
        old = self.norm(m.asciiz(m.r('ds'), m.r('dx')))
        new = self.norm(m.asciiz(m.r('es'), m.r('di')))
        data = self.read_file(old)
        if data is None:
            return self.err(E_NOFILE)
        vf = VFile(new, data, True)
        vf.dirty = True
        self.flush(vf)
        r = self._real(self.overlay, old)
        if r:
            os.remove(r)
        if self._real(self.gamedir, old):
            self.deleted.add(old)
        self.ok()

    def f57(self, m, al):
        if al == 0:
            m.w('cx', FILE_TIME[0])
            m.w('dx', FILE_TIME[1])
        self.ok()

    def f58(self, m, al):
        if al == 0:
            m.w('ax', 0)
        self.ok()

    def f59(self, m, al):
        m.w('ax', self.last_error)
        m.w('bx', 0x0101)
        m.w('ch', 1)

    def f67(self, m, al):
        self.ok()
