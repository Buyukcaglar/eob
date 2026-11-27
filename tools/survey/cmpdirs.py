# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare two game directories: same / differ / only-in, with sizes."""
import sys, os, hashlib
a, b = sys.argv[1], sys.argv[2]
skip = ('_inno_manifest.tsv',)
def files(d):
    return {f.upper(): f for f in os.listdir(d) if os.path.isfile(os.path.join(d, f)) and f not in skip}
fa, fb = files(a), files(b)
same, diff = [], []
for k in sorted(set(fa) & set(fb)):
    da = open(os.path.join(a, fa[k]), 'rb').read(); db = open(os.path.join(b, fb[k]), 'rb').read()
    (same if da == db else diff).append((k, len(da), len(db)))
print('identical: %d' % len(same))
print('differ   : %d' % len(diff))
for k, x, y in diff: print('   %-14s %8d -> %8d' % (k, x, y))
print('only in A: ' + ' '.join(sorted(set(fa) - set(fb))))
print('only in B: ' + ' '.join(sorted(set(fb) - set(fa))))
