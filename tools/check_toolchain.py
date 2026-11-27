# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the pinned toolchain in tools/toolchain.lock against tools/external/.

Usage: python -I tools/check_toolchain.py [--hash]   (--hash also re-hashes the downloaded archives)
Exit status 0 when every tool is present, 1 otherwise.
"""
import sys, os, hashlib

HERE = os.path.dirname(os.path.abspath(__file__))
EXT = os.path.join(HERE, 'external')
DL = os.path.join(EXT, '_downloads')


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    rehash = '--hash' in sys.argv[1:]
    bad = 0
    for line in open(os.path.join(HERE, 'toolchain.lock'), encoding='utf-8'):
        if not line.strip() or line.startswith('#'):
            continue
        name, version, file, digest, _src, _lic, d, probe, url = line.rstrip('\n').split('\t')
        problems = []
        if not os.path.exists(os.path.join(EXT, d, probe)):
            problems.append(f'missing {d}/{probe}')
        archive = os.path.join(DL, file)
        if rehash:
            if not os.path.exists(archive):
                problems.append(f'archive {file} not kept')
            elif sha256(archive) != digest:
                problems.append(f'archive {file} hash mismatch')
        print(f'{"ok " if not problems else "BAD"} {name:13} {version:38} {"; ".join(problems)}')
        if problems:
            print(f'    fetch: {url}')
            bad += 1
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
