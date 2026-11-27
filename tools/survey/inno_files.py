# SPDX-License-Identifier: GPL-3.0-or-later
import sys, struct, re
b1 = open(sys.argv[1], 'rb').read()
nde = int(sys.argv[2])
def rstr(p):
    n = struct.unpack_from('<I', b1, p)[0]
    if n > 4096 or p + 4 + n > len(b1) or n % 2: return None, p
    try: s = b1[p+4:p+4+n].decode('utf-16-le')
    except Exception: return None, p
    return s, p + 4 + n
out = []
for m in re.finditer('{app}'.encode('utf-16-le'), b1):
    p0 = m.start() - 4
    s, p = rstr(p0)
    if s is None or not s.startswith('{app}'): continue
    # preceding Source string must end exactly at p0: try empty source (4 zero bytes)
    if b1[p0-4:p0] != b'\0\0\0\0': continue
    strs = [s]; q = p
    ok = True
    for _ in range(8):
        t, q2 = rstr(q)
        if t is None: ok = False; break
        strs.append(t); q = q2
    if not ok: continue
    q += 20  # MinVersion + OnlyBelowVersion (10 bytes each)
    loc, attr, ext = struct.unpack_from('<iIQ', b1, q)
    if 0 <= loc < nde:
        out.append((loc, s, strs[3], strs[4], strs[5], strs[6]))
for o in sorted(out): print(o[0], o[1], '|comp=%s|tasks=%s|lang=%s|check=%s' % o[2:])
print(len(out), 'file entries found')
