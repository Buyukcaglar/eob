# SPDX-License-Identifier: GPL-3.0-or-later
import sys, struct, datetime
b2 = open(sys.argv[1], 'rb').read()
RS = 74
print('records', len(b2) / RS)
for k in range(len(b2) // RS):
    r = b2[k*RS:(k+1)*RS]
    fs, ls, so, sub, osz, csz = struct.unpack_from('<IIIQQQ', r, 0)
    sha = r[36:56].hex()
    ts, vms, vls, fl = struct.unpack_from('<QIIH', r, 56)
    t = datetime.datetime(1601,1,1) + datetime.timedelta(microseconds=ts//10)
    print(f'{k:4d} sl={fs}-{ls} chunk@{so:9d} sub={sub:9d} size={osz:9d} csz={csz:9d} {t:%Y-%m-%d %H:%M} fl={fl:04x}')
