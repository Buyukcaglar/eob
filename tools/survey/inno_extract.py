# SPDX-License-Identifier: GPL-3.0-or-later
"""Minimal extractor for GOG Inno Setup 5.6.2 (unicode) single-file installers.

Written because running third-party binaries was not permitted in the survey environment.
Usage: python -I inno_extract.py <setup.exe> <outdir>

Format notes (Inno Setup 5.6.2 'u'):
  setup-0 = 64-byte version string + block1 (header + entries) + block2 (data/location entries)
  block   = crc32(4) storedSize(4) compressed(1) then 4 KiB sub-blocks each prefixed by crc32;
            payload is raw LZMA1 (5-byte props + stream)
  data entry (74 bytes) = firstSlice, lastSlice, chunkStart(u32), chunkSub(u64), size(u64),
            chunkCompSize(u64), sha1[20], filetime(u64), verMS, verLS, flags(u16)
  setup-1 chunks start with 'zlb\\x1a'; GOG uses LZMA2 (1 prop byte) or stored chunks.
  GOG 'galaxy' installers store each file as {tmp}/xx/yy\\<md5> and name it through
  the BeforeInstall script call before_install('<md5>', '<final name>', n).
"""
import sys, os, re, struct, zlib, lzma, hashlib, datetime

F_VERINFO_VALID, F_CALLOPT, F_COMPRESSED = 0x01, 0x10, 0x80


def read_block(buf, pos):
    crc, stored, comp = struct.unpack_from('<IIB', buf, pos)
    if zlib.crc32(buf[pos + 4:pos + 9]) & 0xffffffff != crc:
        raise ValueError('block header crc')
    pos += 9
    end = pos + stored
    data = bytearray()
    while pos < end:
        ccrc = struct.unpack_from('<I', buf, pos)[0]
        pos += 4
        n = min(4096, end - pos)
        chunk = buf[pos:pos + n]
        if zlib.crc32(chunk) & 0xffffffff != ccrc:
            raise ValueError('sub-block crc')
        data += chunk
        pos += n
    if comp:
        data = lzma1(bytes(data))
    return bytes(data), end


def lzma1(data):
    props = data[0]
    dsz = struct.unpack_from('<I', data, 1)[0]
    lc, props = props % 9, props // 9
    lp, pb = props % 5, props // 5
    d = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[
        {'id': lzma.FILTER_LZMA1, 'dict_size': dsz, 'lc': lc, 'lp': lp, 'pb': pb}])
    return d.decompress(data[5:])


def lzma2(data):
    p = data[0]
    dsz = 0xFFFFFFFF if p == 40 else (2 | (p & 1)) << (p // 2 + 11)
    d = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[{'id': lzma.FILTER_LZMA2, 'dict_size': dsz}])
    return d.decompress(data[1:])


def untransform_calls(buf):
    """Inverse of Inno Setup 5.2+ TransformCallInstructions, applied per 64 KiB buffer."""
    out = bytearray(buf)
    for base in range(0, len(out), 0x10000):
        size = min(0x10000, len(out) - base)
        if size < 5:
            continue
        lim = size - 4
        i = 0
        while i < lim:
            if out[base + i] in (0xE8, 0xE9):
                i += 1
                j = base + i
                if out[j + 3] in (0x00, 0xFF):
                    addr = (base + i + 4) & 0xFFFFFF
                    rel = (out[j] | (out[j + 1] << 8) | (out[j + 2] << 16))
                    rel = (rel - addr) & 0xFFFFFF
                    if rel & 0x800000:
                        out[j + 3] ^= 0xFF
                    out[j], out[j + 1], out[j + 2] = rel & 0xFF, (rel >> 8) & 0xFF, (rel >> 16) & 0xFF
                i += 4
            else:
                i += 1
    return bytes(out)


def rstr(b, p):
    if p + 4 > len(b):
        return None, p
    n = struct.unpack_from('<I', b, p)[0]
    if n > 8192 or n % 2 or p + 4 + n > len(b):
        return None, p
    try:
        return b[p + 4:p + 4 + n].decode('utf-16-le'), p + 4 + n
    except UnicodeDecodeError:
        return None, p


def file_entries(b1, nde):
    """Heuristically locate [Files] entries: Source='' then DestName '{...}' then 8 strings."""
    found = {}
    for m in re.finditer('{'.encode('utf-16-le'), b1):
        p0 = m.start() - 4
        if p0 < 4 or b1[p0 - 4:p0] != b'\0\0\0\0':
            continue
        dest, p = rstr(b1, p0)
        if not dest or not dest.startswith('{'):
            continue
        strs = []
        q = p
        for _ in range(8):
            t, q2 = rstr(b1, q)
            if t is None:
                break
            strs.append(t)
            q = q2
        if len(strs) != 8:
            continue
        q += 20  # MinVersion, OnlyBelowVersion
        loc, attr, ext = struct.unpack_from('<iIQ', b1, q)
        if 0 <= loc < nde:
            found.setdefault(loc, []).append((dest, strs))
    return found


def main(exe, outdir):
    buf = open(exe, 'rb').read()
    sig = b'Inno Setup Setup Data (5.6.2) (u)'
    pos = buf.rfind(sig)
    if pos < 0:
        raise SystemExit('not an Inno Setup 5.6.2 (u) installer')
    b1, p = read_block(buf, pos + 64)
    b2, _ = read_block(buf, p)
    rs = 74
    nde = len(b2) // rs
    setup1 = buf.find(b'zlb\x1a')  # first chunk is at setup-1 offset 0
    ents = file_entries(b1, nde)
    # GOG multi-language installers gate each [Files] entry with check_if_install('<lang>#...', ...)
    def langs_of(strs):
        m = re.match(r"check_if_install\('([^']*)'", strs[5])
        return [x for x in m.group(1).split('#') if x] if m else []
    all_langs = sorted({lg for v in ents.values() for _d, s in v for lg in langs_of(s)})
    per_lang = len(all_langs) > 1
    cache = {}
    os.makedirs(outdir, exist_ok=True)
    manifest = []
    bad = 0
    for k in range(nde):
        r = b2[k * rs:(k + 1) * rs]
        _fs, _ls, so, sub, osz, csz = struct.unpack_from('<IIIQQQ', r, 0)
        sha = r[36:56]
        ts, _vms, _vls, fl = struct.unpack_from('<QIIH', r, 56)
        if so not in cache:
            c = setup1 + so
            assert buf[c:c + 4] == b'zlb\x1a', 'bad chunk signature'
            raw = buf[c + 4:c + 4 + csz]
            if fl & F_COMPRESSED:
                try:
                    raw = lzma2(raw)
                except lzma.LZMAError:
                    raw = lzma1(raw)
            cache = {so: raw}  # keep only the current chunk
        data = cache[so][sub:sub + osz]
        if fl & F_CALLOPT:
            data = untransform_calls(data)
        ok = hashlib.sha1(data).digest() == sha
        bad += not ok
        # after_install('<md5 of final file>', storedSize, finalSize) marks a zlib-compressed payload
        plain, check = data, 'OK' if ok else 'SHA1-MISMATCH'
        for _dest, strs in ents.get(k, []):
            a = re.match(r"after_install\('([0-9a-f]+)', (\d+), (\d+)\)", strs[6])
            if a and int(a.group(2)) == osz and int(a.group(3)) != osz:
                plain = zlib.decompress(data)
                good = hashlib.md5(plain).hexdigest() == a.group(1)
                bad += not good
                check = 'OK(zlib,md5)' if good and ok else 'MD5-MISMATCH'
                break
        data = plain
        names = []
        for dest, strs in ents.get(k, []):
            m = re.match(r"before_install\('([0-9a-f]+)', '(.*)', \d+\)", strs[7])
            nm = m.group(2) if m else dest
            for lg in (langs_of(strs) or all_langs if per_lang else ['']):
                names.append((lg, nm))
        if not names:
            names = [('', '_unnamed/entry_%03d' % k)]
        t = datetime.datetime(1601, 1, 1) + datetime.timedelta(microseconds=ts // 10)
        for lg, nm in sorted(set(names)):
            rel = nm.replace('{app}', '').replace('{', '_').replace('}', '_').replace('\\', '/').lstrip('/')
            if not rel or rel.endswith('/'):
                rel = '_unnamed/entry_%03d' % k
            if lg:
                rel = lg + '/' + rel
            dst = os.path.join(outdir, *rel.split('/'))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, 'wb') as f:
                f.write(data)
            manifest.append('%s\t%d\t%s\t%s\t%s' % (rel, len(data), hashlib.sha1(data).hexdigest(), t.strftime('%Y-%m-%d %H:%M'), check))
    with open(os.path.join(outdir, '_inno_manifest.tsv'), 'w', encoding='utf-8') as f:
        f.write('name\tsize\tsha1\tmtime_utc\tcheck\n' + '\n'.join(sorted(manifest)) + '\n')
    print('%d data entries, %d names written, %d sha1 mismatches' % (nde, len(manifest), bad))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
