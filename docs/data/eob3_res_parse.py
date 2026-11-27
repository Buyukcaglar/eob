#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""AESOP .RES resource-file parser (stdlib only).

Format source of truth (all paths relative to C:\\Projects\\eob\\_extracted\\aesop):
  aesop32/DEV/RESFILE.H + RESFILE.C   (writer: ARC resource compiler, 1993)
  runtime/RTRES.H + RTRES.C           (reader: AESOP/32 interpreter, 1993)
  aesop32/DEV/RESOURCE.C  DICT_save() (dictionary resource layout)
  aesop32/DEV/RSCOMP.H/.C, SOPCOMP.C  (meaning of special resources 0..4)

Layout (all integers little-endian):
  RF_file_hdr  @0, 36 bytes: char signature[16] ("AESOP/16 V1.00\\0..."),
               u32 file_size, u32 lost_space, u32 FOB (offset of first
               ordinal-directory block), u32 create_time, u32 modify_time
               (times = DOS date<<16 | DOS time)
  OD_block     644 bytes: u32 next, u8 flags[128] (1=SA_UNUSED, 2=SA_DELETED),
               u32 index[128] (file offset of the entry header)
  entry        RF_entry_hdr {u32 timestamp, u32 data_attrib, u32 data_size}
               followed by data_size bytes.  data_attrib: 0x1 FIXED,
               0x10 DISCARDABLE, 0x20 PRECIOUS, 0x10000000 PLACEHOLDER
  dictionary   u16 hash_size, u32 chain_offset[hash_size] (from dict start),
               chains of {u16 tag_len, tag[tag_len] (NUL incl.),
               u16 def_len, def[def_len]} terminated by tag_len==0
  special resources: 0 ROED name->ordinal, 1 RDES description,
               2 RDEP dependencies, 3 CRFD C-function name->vector offset,
               4 MSGD message name->number

Usage:  python -I eob3_res_parse.py EYE.RES [out.tsv] [--dump-dicts DIR] [--orphans OUT.tsv]
                                    [--reconstruct OUT.RES [--restore-cp]]

--orphans walks the byte ranges no directory entry references and lists
every well-formed entry record found there (superseded copies, e.g. the
original AESOP/16 bitmaps/fonts/CRFD/"menu" left behind in the GOG EYE.RES
by the DAESOP 0.85 conversion).  Each orphan is paired with the live entry
that replaced it: same timestamp, stored after the last superseded record
(DAESOP copies the old entry header when it appends), lowest unused ordinal
first; one left-over orphan and one left-over appended entry are paired by
elimination (the CRFD, whose header came from SAMPLE.RES).

--reconstruct undoes such append-only replacements: it points every paired
slot back at its orphan, cuts the file where the appended tail starts, sets
file_size, checks that the result is gap- and overlap-free, and writes it.
--restore-cp additionally reverts the one-byte copy-protection patch found
in GOG EYE.RES (class "camp", code offset 0x3D23: SETB 0x07 -> NOT 0x06;
the original value is inferred, see docs/10-aesop.md section 4.3).
"""
import struct
import sys
import os
import collections
import hashlib

HDR = struct.Struct('<16s5I')
EHDR = struct.Struct('<3I')
OD_SIZE = 128
OD_BLOCK = 4 + OD_SIZE + 4 * OD_SIZE   # 644
SPECIAL = {0: 'ROED', 1: 'RDES', 2: 'RDEP', 3: 'CRFD', 4: 'MSGD'}


def dos_time(t):
    if not t:
        return ''
    tm, dt = t & 0xFFFF, t >> 16
    return '%04d-%02d-%02d %02d:%02d:%02d' % (
        (dt >> 9) + 1980, (dt >> 5) & 15, dt & 31,
        tm >> 11, (tm >> 5) & 63, (tm & 31) * 2)


def parse_dict(buf):
    """Return list of (tag, definition-or-None) in storage order."""
    out = []
    if len(buf) < 2:
        return out
    hsize = struct.unpack_from('<H', buf, 0)[0]
    for i in range(hsize):
        off = struct.unpack_from('<I', buf, 2 + 4 * i)[0]
        if not off:
            continue
        p = off
        while p + 2 <= len(buf):
            tl = struct.unpack_from('<H', buf, p)[0]
            p += 2
            if tl == 0:
                break
            tag = buf[p:p + tl].split(b'\0', 1)[0].decode('latin1')
            p += tl
            dl = struct.unpack_from('<H', buf, p)[0]
            p += 2
            d = buf[p:p + dl].split(b'\0', 1)[0].decode('latin1') if dl else None
            p += dl
            out.append((tag, d))
    return out


class ResFile:
    def __init__(self, path):
        self.path = path
        with open(path, 'rb') as f:
            self.data = f.read()
        (sig, self.file_size, self.lost_space, self.fob,
         self.ctime, self.mtime) = HDR.unpack_from(self.data, 0)
        self.signature = sig.split(b'\0', 1)[0].decode('latin1')
        self.entries = []          # (ordinal, flags, hdr_offset)
        self.blocks = []
        nxt, ordinal = self.fob, 0
        while nxt:
            self.blocks.append(nxt)
            blk_next = struct.unpack_from('<I', self.data, nxt)[0]
            flags = self.data[nxt + 4:nxt + 4 + OD_SIZE]
            idx = struct.unpack_from('<%dI' % OD_SIZE, self.data, nxt + 4 + OD_SIZE)
            for i in range(OD_SIZE):
                self.entries.append((ordinal, flags[i], idx[i]))
                ordinal += 1
            nxt = blk_next

    def header(self, ordinal):
        _, fl, off = self.entries[ordinal]
        if fl & 1:
            return None
        ts, attr, size = EHDR.unpack_from(self.data, off)
        return ts, attr, size, off + EHDR.size

    def raw(self, ordinal):
        h = self.header(ordinal)
        if h is None:
            return None
        ts, attr, size, doff = h
        if attr & 0x10000000:
            return b''
        return self.data[doff:doff + size]


def classify(name, buf, rdes, rdep, names):
    """Best-effort resource type (see doc 10-aesop.md, section 'RES')."""
    if name.endswith('.IMPT'):
        return 'import_dict'
    if name.endswith('.EXPT'):
        return 'export_dict'
    if (name + '.EXPT') in names:
        return 'sop_code'
    if buf[:2] == b'S:':
        return 'string'
    desc = (rdes.get(name) or '').lower()
    dep = (rdep.get(name) or '').lower()
    for pfx in ('palette:', 'map:', 'sequence:', 'sample:', 'file:'):
        if desc.startswith(pfx):
            kind = pfx[:-1]
            if kind in ('palette', 'map'):
                return kind
            ext = os.path.splitext(dep.split(',')[0])[1] if dep else ''
            ext = {'.bmp': 'bitmap', '.shp': 'bitmap', '.fnt': 'font',
                   '.xmi': 'music', '.snd': 'sound', '.voc': 'sound',
                   '.raw': 'sound', '.pcm': 'sound', '.ad': 'timbre',
                   '.txt': 'text'}.get(ext, None)
            return '%s/%s' % (kind, ext) if ext else kind
    return 'unknown'


def find_orphans(rf, gaps):
    """Consecutive well-formed entry records inside unreferenced ranges."""
    out = []
    for a, b in gaps:
        p = a
        while p + EHDR.size <= b:
            ts, attr, size = EHDR.unpack_from(rf.data, p)
            year = (ts >> 25) + 1980
            if attr & ~0x10000031 or p + EHDR.size + size > b or not 1985 <= year <= 2099:
                break
            out.append((p, ts, attr, size))
            p += EHDR.size + size
    return out


def pair_orphans(rf, gaps):
    """[[hdr_off, timestamp, attrib, size, replacing_ordinal_or_None, note], ...] and the tail limit."""
    live = collections.defaultdict(list)          # timestamp -> [(ordinal, hdr_off)]
    for ordinal, fl, off in rf.entries:
        if not fl & 1:
            live[EHDR.unpack_from(rf.data, off)[0]].append((ordinal, off))
    orphans = find_orphans(rf, gaps)
    # replacements live in the tail appended after the last superseded record
    tail = max((p + EHDR.size + size for p, _, _, size in orphans), default=0)
    used, pairs = set(), []
    for p, ts, attr, size in orphans:
        cand = sorted(o for o, off in live.get(ts, []) if off >= tail and o not in used)
        rep = cand[0] if cand else None
        if cand:
            used.add(rep)
        note = ''
        if not cand:
            try:
                d = parse_dict(rf.data[p + EHDR.size:p + EHDR.size + size])
                note = 'dictionary, %d entries: %s' % (len(d), ','.join(t for t, _ in d[:3]))
            except (struct.error, IndexError):
                note = 'unpaired'
        pairs.append([p, ts, attr, size, rep, note])
    if used:
        cut = min(off for o, fl, off in rf.entries if o in used)
        left = [x for x in pairs if x[4] is None]
        rest = [o for o, fl, off in rf.entries if not fl & 1 and off >= cut and o not in used]
        if len(left) == 1 and len(rest) == 1:
            left[0][4] = rest[0]
            left[0][5] = (left[0][5] + '; ' if left[0][5] else '') + 'paired by elimination (header replaced too)'
    return pairs, tail


def write_orphans(rf, pairs, tail, rows, path):
    names = {r[0]: (r[1], r[3]) for r in rows}
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# unreferenced entry records in %s (superseded copies); replaced_by = live ordinal with same '
                'timestamp stored after the last superseded record (offset >= %d)\n' % (os.path.basename(rf.path), tail))
        f.write('hdr_offset\tdata_offset\tsize\tattrib\ttimestamp\treplaced_by\tname\tlive_size\tnote\n')
        for p, ts, attr, size, rep, note in pairs:
            nm, lsize = names.get(rep, ('', ''))
            f.write('%d\t%d\t%d\t0x%x\t%s\t%s\t%s\t%s\t%s\n' % (p, p + EHDR.size, size, attr, dos_time(ts),
                                                              '' if rep is None else rep, nm, lsize, note))
    print('orphaned entry records: %d -> %s' % (len(pairs), path))


CP_CLASS, CP_PC, CP_SIG = 'camp', 0x3D23, bytes([0x21, 0x02, 0x07, 0x01, 0x2A, 0x3D])   # CALL 2; SETB; BRF 0x3D2A


def reconstruct(rf, pairs, path, restore_cp=False):
    """Point paired slots back at the superseded records, cut the appended tail, verify, write."""
    back = {rep: p for p, ts, attr, size, rep, note in pairs if rep is not None}
    if not back:
        print('reconstruct: nothing to undo')
        return False
    cut = min(rf.entries[o][2] for o in back)
    ok = all(rf.entries[o][2] >= cut for o in back) and all(
        off + EHDR.size + (0 if EHDR.unpack_from(rf.data, off)[1] & 0x10000000 else EHDR.unpack_from(rf.data, off)[2])
        <= cut for o, fl, off in rf.entries if not fl & 1 and o not in back)
    img = bytearray(rf.data[:cut])
    struct.pack_into('<I', img, 16, cut)                      # RF_file_hdr.file_size
    for o, p in back.items():
        b, s = divmod(o, OD_SIZE)
        struct.pack_into('<I', img, rf.blocks[b] + 4 + OD_SIZE + 4 * s, p)
    cover = [(0, HDR.size)] + [(b, b + OD_BLOCK) for b in rf.blocks]
    for o, fl, off in rf.entries:
        if fl & 1:
            continue
        off = back.get(o, off)
        ts, attr, size = EHDR.unpack_from(img, off)
        cover.append((off, off + EHDR.size + (0 if attr & 0x10000000 else size)))
    cover.sort()
    gaps = overlaps = pos = 0
    for a, b in cover:
        gaps += a > pos
        overlaps += a < pos
        pos = max(pos, b)
    ok = ok and pos == cut and not gaps and not overlaps
    print('reconstruct: %d slots repointed, cut at %d, coverage end %d, gaps %d, overlaps %d -> %s'
          % (len(back), cut, pos, gaps, overlaps, 'consistent' if ok else 'INCONSISTENT, not written'))
    if not ok:
        return False
    if restore_cp:
        roed = dict(parse_dict(rf.raw(0) or b''))
        o = int(roed.get(CP_CLASS, -1))
        doff = struct.unpack_from('<I', img, rf.blocks[o // OD_SIZE] + 4 + OD_SIZE + 4 * (o % OD_SIZE))[0] + EHDR.size \
            if o >= 0 else -1
        at = doff + CP_PC - 2
        if o >= 0 and img[at:at + len(CP_SIG)] == CP_SIG:
            img[doff + CP_PC] = 0x06                          # NOT: accept only the right word again
            print('restore-cp: %s code+0x%X (file offset %d) SETB -> NOT' % (CP_CLASS, CP_PC, doff + CP_PC))
        else:
            print('restore-cp: signature not found, byte left unchanged')
    with open(path, 'wb') as f:
        f.write(img)
    print('wrote %s: %d bytes, md5 %s' % (path, len(img), hashlib.md5(img).hexdigest()))
    return True


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1
    rf = ResFile(argv[1])
    out = argv[2] if len(argv) > 2 and not argv[2].startswith('--') else None
    dumpdir = argv[argv.index('--dump-dicts') + 1] if '--dump-dicts' in argv else None

    dicts = {k: dict(parse_dict(rf.raw(k) or b'')) for k in SPECIAL}
    roed = dicts[0]
    by_ord = collections.defaultdict(list)
    for nm, d in roed.items():
        try:
            by_ord[int(d)].append(nm)
        except (TypeError, ValueError):
            pass
    names = set(roed)

    rows = []
    covered = [(0, HDR.size)] + [(b, b + OD_BLOCK) for b in rf.blocks]
    for ordinal, fl, off in rf.entries:
        if fl & 1:
            continue
        ts, attr, size, doff = rf.header(ordinal)
        buf = rf.data[doff:doff + size] if not attr & 0x10000000 else b''
        covered.append((off, doff + (0 if attr & 0x10000000 else size)))
        nm = SPECIAL.get(ordinal) or '|'.join(sorted(by_ord.get(ordinal, []))) or ''
        typ = ('special_' + SPECIAL[ordinal].lower()) if ordinal in SPECIAL else \
            ('placeholder' if attr & 0x10000000 else
             classify(nm, buf, dicts[1], dicts[2], names))
        a = []
        a.append('F' if attr & 1 else 'M')
        a.append('P' if attr & 0x20 else ('D' if attr & 0x10 else 'T'))
        if attr & 0x10000000:
            a.append('PH')
        if fl & 2:
            a.append('DEL')
        rows.append((ordinal, nm, typ, size, doff, '%s(0x%x)' % (''.join(a), attr),
                     dos_time(ts), (dicts[2].get(nm) or '')))

    if out:
        with open(out, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# source=%s signature=%r file_size=%d lost_space=%d FOB=%d '
                    'created=%s modified=%s dir_blocks=%d\n' % (
                        os.path.basename(argv[1]), rf.signature, rf.file_size,
                        rf.lost_space, rf.fob, dos_time(rf.ctime),
                        dos_time(rf.mtime), len(rf.blocks)))
            f.write('index\tname\ttype\tsize\tdata_offset\tattrib\ttimestamp\tsource_file(RDEP)\n')
            for r in rows:
                f.write('\t'.join(str(x).replace('\t', ' ') for x in r) + '\n')

    # summary
    print('signature=%r size=%d (actual %d) lost=%d FOB=%d created=%s modified=%s'
          % (rf.signature, rf.file_size, len(rf.data), rf.lost_space, rf.fob,
             dos_time(rf.ctime), dos_time(rf.mtime)))
    print('directory blocks=%d slots=%d used=%d' % (len(rf.blocks), len(rf.entries), len(rows)))
    for k, v in SPECIAL.items():
        print('  special %d %s: %d entries' % (k, v, len(dicts[k])))
    cnt = collections.Counter(r[2] for r in rows)
    byt = collections.Counter()
    for r in rows:
        byt[r[2]] += r[3]
    for t, c in sorted(cnt.items(), key=lambda x: -x[1]):
        print('  %-18s %5d  %10d bytes' % (t, c, byt[t]))
    covered.sort()
    gaps, pos = [], 0
    for a, b in covered:
        if a > pos:
            gaps.append((pos, a))
        pos = max(pos, b)
    if pos < len(rf.data):
        gaps.append((pos, len(rf.data)))
    print('unreferenced byte ranges: %d, total %d bytes' % (len(gaps), sum(b - a for a, b in gaps)))
    for a, b in gaps[:20]:
        print('   0x%08x-0x%08x (%d)' % (a, b, b - a))

    if '--orphans' in argv or '--reconstruct' in argv:
        pairs, tail = pair_orphans(rf, gaps)
        if '--orphans' in argv:
            write_orphans(rf, pairs, tail, rows, argv[argv.index('--orphans') + 1])
        if '--reconstruct' in argv:
            reconstruct(rf, pairs, argv[argv.index('--reconstruct') + 1], '--restore-cp' in argv)

    if dumpdir:
        os.makedirs(dumpdir, exist_ok=True)
        for k, v in SPECIAL.items():
            with open(os.path.join(dumpdir, '%d_%s.tsv' % (k, v)), 'w', encoding='utf-8', newline='\n') as f:
                for tag, d in parse_dict(rf.raw(k) or b''):
                    f.write('%s\t%s\n' % (tag, '' if d is None else d))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
