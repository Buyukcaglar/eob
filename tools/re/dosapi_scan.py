# SPDX-License-Identifier: GPL-3.0-or-later
"""Static DOS/BIOS/hardware API survey of real-mode programs and drivers (docs/91-phase0.md WP6).

Usage: python -I tools/re/dosapi_scan.py <program> [<program> ...] [--out-dir docs/data] [--tag eob1]
Writes dosapi_<tag>_<PROGRAM>.tsv per program and prints a summary.

Code is taken per segment (Borland FBOV resident code segments and overlays, as in tools/survey/bovl_map.py);
programs without FBOV and the *.OVL drivers are swept as one blob. The sweep is linear (capstone, 16-bit), so a few
hits inside data are possible; every row lists its sites so they can be checked.

Rows (tab-separated): kind, key, value, count, sites
  int     21/3D   AL=02      INT 21h with AH=3Dh (AL when known); key '21/?' = AH not a constant before the call
  port    out     3C9        port constant used by IN/OUT (from 'in al,imm' or 'mov dx,imm ... out dx,al')
  time    ...                sources of non-determinism: BIOS tick count (0040:006C), INT 1Ah, DOS date/time,
                             PIT counter latch/reads, CMOS
  mem     ...                memory managers: EMS (INT 67h), XMS (INT 2Fh AX=43xx)
Sites are 'seg:off' for resident code (segment relative to the load image), 'ovl<seg>:off' for overlay code,
'img:off' for programs swept as one blob.
"""
import collections, os, re, struct, sys
from capstone import Cs, CS_ARCH_X86, CS_MODE_16

MD = Cs(CS_ARCH_X86, CS_MODE_16)
STOP = re.compile(r'^(j|call|ret|iret|loop|int|lcall|ljmp|hlt)')
INTS = {0x10, 0x11, 0x12, 0x13, 0x15, 0x16, 0x17, 0x1A, 0x21, 0x2F, 0x33, 0x67, 0x3F}
IMM = r'(0x[0-9a-f]+|\d+)'


def blobs(path):
    """[(label_fn, bytes)] code regions of a program."""
    d = open(path, 'rb').read()
    if d[:2] != b'MZ':
        return [(lambda o: 'img:%04x' % o, d)]
    cblp, cp = struct.unpack_from('<2H', d, 2)
    hdr = struct.unpack_from('<H', d, 8)[0] * 16
    end = cp * 512 - ((512 - cblp) if cblp else 0)
    out = []
    if d[end:end + 4] == b'FBOV':
        _s, _ovr, tab, n = struct.unpack_from('<4sIII', d, end)
        for i in range(n):
            seg, maxoff, flags, _m = struct.unpack_from('<4H', d, tab + 8 * i)
            base = hdr + seg * 16
            if flags & 2 and d[base:base + 2] == b'\xcd\x3f':
                foff, csize = struct.unpack_from('<IH', d, base + 4)
                out.append(((lambda s: lambda o: 'ovl%04x:%04x' % (s, o))(seg), d[end + foff:end + foff + csize]))
            elif flags == 1 and maxoff not in (0, 0xFFFF):
                out.append(((lambda s: lambda o: '%04x:%04x' % (s, o))(seg), d[base:base + maxoff]))
    else:
        out.append((lambda o: 'img:%04x' % o, d[hdr:end]))
    return out


def sweep(code):
    """Linear sweep; skips one byte at undecodable positions."""
    insns = []
    pos = 0
    while pos < len(code):
        got = False
        for ins in MD.disasm(code[pos:], pos):
            insns.append(ins)
            pos = ins.address + ins.size
            got = True
        if not got or pos < len(code):
            pos += 1
    return insns


def imm(s):
    return int(s, 0)


def back_regs(insns, i, limit=12):
    """Constant AH/AL loaded before insns[i] (within the same straight-line run), None when unknown."""
    ah = al = None
    for j in range(i - 1, max(-1, i - 1 - limit), -1):
        ins = insns[j]
        m, ops = ins.mnemonic, ins.op_str
        if STOP.match(m):
            break
        if m == 'mov' and ops.startswith('ax, '):
            v = ops[4:]
            if re.fullmatch(IMM, v):
                x = imm(v)
                ah = (x >> 8) if ah is None else ah
                al = (x & 0xFF) if al is None else al
            else:
                ah = '?' if ah is None else ah
                al = '?' if al is None else al
            break
        if m in ('xor', 'sub') and ops in ('ax, ax', 'ah, ah', 'al, al'):
            if ops[0:2] in ('ax', 'ah') and ah is None:
                ah = 0
            if ops[0:2] in ('ax', 'al') and al is None:
                al = 0
            if ah is not None and al is not None:
                break
            continue
        for reg in ('ah', 'al'):
            if ops.startswith(reg + ', ') and m in ('mov',):
                v = ops[4:]
                val = imm(v) if re.fullmatch(IMM, v) else '?'
                if reg == 'ah' and ah is None:
                    ah = val
                elif reg == 'al' and al is None:
                    al = val
            elif ops.startswith(reg) and m in ('inc', 'dec', 'add', 'sub', 'or', 'and', 'shl', 'shr', 'xchg', 'pop',
                                                'lodsb', 'in'):
                if reg == 'ah' and ah is None:
                    ah = '?'
                elif reg == 'al' and al is None:
                    al = '?'
        if m in ('pop', 'xchg', 'lodsw', 'cwd', 'cbw', 'mul', 'imul', 'div', 'idiv') and (
                ops.startswith('ax') or m in ('lodsw', 'mul', 'imul', 'div', 'idiv', 'cbw')):
            ah = '?' if ah is None else ah
            al = '?' if al is None else al
        if ah is not None and al is not None:
            break
    return ah, al


def back_dx(insns, i, limit=12):
    adj = 0
    for j in range(i - 1, max(-1, i - 1 - limit), -1):
        m, ops = insns[j].mnemonic, insns[j].op_str
        if STOP.match(m):
            return None
        if ops.startswith('dx, ') or ops == 'dx' or ops.startswith('dl, ') or ops.startswith('dh, '):
            if m == 'mov' and re.fullmatch('dx, ' + IMM, ops):
                return (imm(ops[4:]) + adj) & 0xFFFF
            if m in ('inc', 'dec') and ops == 'dx':
                adj += 1 if m == 'inc' else -1
                continue
            if m in ('add', 'sub') and re.fullmatch('dx, ' + IMM, ops):
                adj += imm(ops[4:]) if m == 'add' else -imm(ops[4:])
                continue
            return None
    return None


def scan(path):
    rows = collections.defaultdict(list)       # (kind, key, value) -> [sites]
    for label, code in blobs(path):
        insns = sweep(code)
        for i, ins in enumerate(insns):
            m, ops = ins.mnemonic, ins.op_str
            site = label(ins.address)
            if m == 'int' and re.fullmatch(IMM, ops):
                n = imm(ops)
                if n not in INTS and not (0x08 <= n <= 0x0F or 0x1B <= n <= 0x1F or 0x22 <= n <= 0x28):
                    rows[('int', '%02X' % n, 'other')].append(site)
                    continue
                ah, al = back_regs(insns, i)
                if n in (0x33,):
                    key = '33/%s' % ('%04X' % ((ah << 8) | al) if isinstance(ah, int) and isinstance(al, int)
                                     else '%02X??' % ah if isinstance(ah, int) else '?')
                    val = ''
                elif n == 0x3F:
                    key, val = '3F', 'overlay stub'
                else:
                    key = '%02X/%s' % (n, '%02X' % ah if isinstance(ah, int) else '?')
                    val = 'AL=%02X' % al if isinstance(al, int) else ''
                rows[('int', key, val)].append(site)
                if n == 0x1A:
                    rows[('time', 'INT 1Ah', 'AH=%s' % ('%02X' % ah if isinstance(ah, int) else '?'))].append(site)
                if n == 0x21 and ah in (0x2A, 0x2C):
                    rows[('time', 'INT 21h date/time', 'AH=%02X' % ah)].append(site)
                if n == 0x67:
                    rows[('mem', 'EMS INT 67h', 'AH=%s' % ('%02X' % ah if isinstance(ah, int) else '?'))].append(site)
                if n == 0x2F and ah == 0x43:
                    rows[('mem', 'XMS INT 2Fh 43xx', 'AL=%s' % ('%02X' % al if isinstance(al, int) else '?'))].append(site)
                if n == 0x21 and ah == 0x35 and al == 0x67:
                    rows[('mem', 'EMS vector query (21/35 AL=67)', '')].append(site)
            elif m in ('in', 'out'):
                port_op = ops.split(', ')[1 if m == 'in' else 0]
                if port_op == 'dx':
                    p = back_dx(insns, i)
                    key = '%03X' % p if p is not None else 'dx=?'
                elif re.fullmatch(IMM, port_op):
                    p = imm(port_op)
                    key = '%03X' % p
                else:
                    continue
                rows[('port', m, key)].append(site)
                if m == 'in' and p in (0x40, 0x41, 0x42):
                    rows[('time', 'PIT counter read', 'port %02X' % p)].append(site)
                if m == 'in' and p in (0x71,):
                    rows[('time', 'CMOS read', 'port 71')].append(site)
            elif m == 'mov' and re.search(r'\[0x(46c|46e|6c|6e)\]', ops):
                near40 = any(re.search(r', 0x40$', insns[j].op_str) and insns[j].mnemonic == 'mov'
                             for j in range(max(0, i - 8), i))
                if '0x46' in ops or near40:
                    rows[('time', 'BIOS tick count 0040:006C', 'read' if not ops.startswith('word ptr') and
                          not ops.startswith('dword') else 'access')].append(site)
    return rows


ORDER = {'int': 0, 'port': 1, 'time': 2, 'mem': 3}


def write(rows, path):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# Generated by tools/re/dosapi_scan.py (static linear sweep). kind\tkey\tvalue\tcount\tsites\n')
        f.write('kind\tkey\tvalue\tcount\tsites\n')
        for (kind, key, val), sites in sorted(rows.items(), key=lambda kv: (ORDER[kv[0][0]], kv[0][1], kv[0][2])):
            f.write('%s\t%s\t%s\t%d\t%s\n' % (kind, key, val, len(sites), ' '.join(sites)))


def main(argv):
    out_dir = 'docs/data'
    tag = None
    progs = []
    it = iter(argv)
    for a in it:
        if a == '--out-dir':
            out_dir = next(it)
        elif a == '--tag':
            tag = next(it)
        else:
            progs.append(a)
    for p in progs:
        rows = scan(p)
        name = os.path.basename(p).upper()
        out = os.path.join(out_dir, 'dosapi_%s%s.tsv' % (tag + '_' if tag else '', name))
        write(rows, out)
        ints = collections.Counter()
        ports = set()
        for (kind, key, val), sites in rows.items():
            if kind == 'int':
                ints[key] += len(sites)
            elif kind == 'port':
                ports.add(val)
        print('%-12s int21 sites=%d int33=%d int10=%d ports=%s -> %s' % (
            name, sum(c for k, c in ints.items() if k.startswith('21/')), sum(c for k, c in ints.items() if k.startswith('33/')),
            sum(c for k, c in ints.items() if k.startswith('10/')), ','.join(sorted(ports)), out))
        for (kind, key, val), sites in sorted(rows.items()):
            if kind in ('time', 'mem'):
                print('    %-5s %-28s %-8s x%d' % (kind, key, val, len(sites)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
