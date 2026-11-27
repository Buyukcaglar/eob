# SPDX-License-Identifier: GPL-3.0-or-later
"""EYE.RES (AESOP/32 resources, docs/10-aesop.md) for the inspector: entries by ordinal and name, dictionaries, and
the variables a class exports, at their offsets in an instance's statics (the root class's first, docs/9a-phase6.md
section 4.1). src/inspect/inspect3.c reads the same way."""
import struct


class Res:
    def __init__(self, path):
        with open(path, 'rb') as f:
            self.d = f.read()
        self.e = {}
        blk, n = struct.unpack_from('<I', self.d, 24)[0], 0
        while blk:
            nxt = struct.unpack_from('<I', self.d, blk)[0]
            flags = self.d[blk + 4:blk + 132]
            offs = struct.unpack_from('<128I', self.d, blk + 132)
            for i in range(128):
                if flags[i] == 0 and offs[i]:
                    _ts, _attr, size = struct.unpack_from('<III', self.d, offs[i])
                    self.e[n * 128 + i] = (offs[i] + 12, size)
            blk, n = nxt, n + 1
        self.roed = {k: int(v) for k, v in self.dictionary(0).items()}
        self.name = {}
        for k, v in self.roed.items():
            self.name.setdefault(v, k)
        self._vars = {}

    def data(self, o):
        a, s = self.e[o]
        return self.d[a:a + s]

    def dictionary(self, o):
        b = self.data(o)
        out = {}
        for i in range(struct.unpack_from('<H', b, 0)[0]):
            p = struct.unpack_from('<I', b, 2 + 4 * i)[0]
            while p:
                ln = struct.unpack_from('<H', b, p)[0]
                if not ln:
                    break
                tag = b[p + 2:p + 2 + ln].split(b'\0')[0].decode('latin1')
                p += 2 + ln
                ln2 = struct.unpack_from('<H', b, p)[0]
                out.setdefault(tag, b[p + 2:p + 2 + ln2].split(b'\0')[0].decode('latin1'))
                p += 2 + ln2
        return out

    def chain(self, cls):
        """[(name, exports)] of the class (an ordinal) and its ancestors, the class first"""
        out, seen = [], set()
        name = self.name.get(cls)
        while name and name not in seen and name + '.EXPT' in self.roed:
            seen.add(name)
            ex = self.dictionary(self.roed[name + '.EXPT'])
            out.append((name, ex))
            parent = ex.get('N:PARENT', '')
            if parent.lstrip('-').isdigit():
                parent = self.name.get(int(parent)) if int(parent) >= 0 else None
            name = parent or None
        return out

    def var(self, cls, var):
        """(type 'B'/'W'/'L', offset in the statics, count) of an exported variable, or None"""
        key = (cls, var)
        if key not in self._vars:
            found, base = None, 0
            for name, ex in reversed(self.chain(cls)):
                for t in 'BWL':
                    d = ex.get(t + ':' + var)
                    if d is not None and found is None:
                        f = d.split(',')
                        found = (t, base + int(f[0]), int(f[1]) if len(f) > 1 else 1)
                base += struct.unpack_from('<H', self.data(self.roed[name]), 0)[0]
            self._vars[key] = found
        return self._vars[key]
