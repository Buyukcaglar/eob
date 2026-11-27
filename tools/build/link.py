# SPDX-License-Identifier: GPL-3.0-or-later
"""Linker for the rebuilt Westwood programs (docs/96-phase2.md WP3).

Usage: python -I tools/build/link.py <linkmap.json> [--obj-dir dir] [--out file] [--compare original] [--map]

Reads OMF objects (from UASM or Borland's compilers and libraries, tools/re/omf.py) and writes a DOS MZ program the
way TLINK laid out the originals:

  * segments are combined by name and class (public and stack combine; private segments stay apart) and placed in
    the order the link map lists them; each module's contribution is aligned by its own SEGDEF alignment, in module
    order. A segment's frame is the paragraph at or below its first byte (TLINK packs byte-aligned code segments,
    docs/94-phase1.md §6), a group's frame that of its lowest member;
  * fixups follow the OMF rules: target segment (the module's own contribution), group or public symbol plus the
    displacement and the value already in the data; frame F0 segment, F1 group, F2 external, F4 location, F5
    target (an external's frame is its public's group when it has one); segment-relative and self-relative;
  * every base or pointer fixup into the load image becomes an MZ relocation. TLINK's order of the relocation table
    is no rule we know (docs/96 §4): the link map lists it as (module, segment, offset in the module's
    contribution); in a padded build the k-th listed word of a module's segment is its k-th fixed one, as padding
    moves a piece's words without reordering them; relocations the map does not list follow in address order;
  * the header: relocation table at 3Eh after TLINK's signature bytes (1Ch), header size rounded up to 512 bytes
    unless the map gives it; the stack segment gives SS:SP, a MODEND start address CS:IP; MINALLOC covers what
    follows the last byte written to the file, MAXALLOC comes from the map.

Overlays (kind "fbov", Borland's VROOMM as TLINK 3.0 to 5.1 wrote it, docs/96-phase2.md §6):

  * each overlay segment the map lists is placed after the load image, behind the 16-byte 'FBOV' header: its code,
    its fixup list (u16 offsets of its segment words, in the map's order, padded builds too), then free space to
    the paragraph and the paragraphs the map says (TLINK's reserve, no rule known);
  * its stub, a segment of class STUBSEG the linker writes: 'CD 3F', memswap 0, the code's offset in the overlay
    data, code size, fixup bytes, entry count, 0, a 16-byte work area, then per entry 'CD 3F <offset> 00' for the
    public labels the map lists, in its order;
  * _EXEINFO_, written by the linker too: the segment table, one entry {segment, end, flags, start} per segment of
    the load image in link order (flags 1 code, 3 a stub, 0 a segment or a group's first member, which carries the
    group's end; 4 a group's later members, listed at the group's frame plus their distance from the first member,
    with end = start - 1), then the output file's name and the link date (16 bytes from the map). Each entry's
    segment is an MZ relocation. __SEGTABLE__, __SEGTABEND__, __EXENAME__ and __EXEDATE__ are its symbols;
  * a reference to an overlay's public label from outside the overlay resolves to its stub entry, a far pointer by
    the overlay's segment too (a table in the overlay module's own DGROUP data names its functions so); a segment
    word in an overlay holds the segment table byte offset of its frame's entry (a group: its first member's; the
    overlay itself: its stub's) and goes to the overlay's fixup list instead of the relocation table;
  * the overlay manager's trap, __OVRTRAP__ in OVRDATA's _STUB_, gets 'CD 3F' (int 3Fh) too: the object holds
    zeros there;
  * the load image is written whole (BSS and stack too), MINALLOC 0.

TLINK 5.x (header signature FB 50, CHGEN.EXE) writes a far call into the call's own segment as 'nop; push cs; call
near' (90 0E E8 rel16) and a far jump as 'nop; nop; jmp near' (90 90 E9 rel16), without a relocation
(docs/94-phase1.md §6); the generated source already has those bytes, Borland's library objects need the rewrite.
TLINK 3.0 does the same inside an overlay (EOB1's and EOB2's overlays; their resident segments keep the far call):
a C overlay's call to a function defined after it.

A shifted (padded) build places the stack segment exactly STACK_SHIFT paragraphs above the map's start for it: the
paragraphs the padding added below it, and a gap for the rest. Every padded program then needs the same 3 KB more
than its original below the stack, where C0 puts the heap, and the oracle loads it that much lower (oracle.py
load_shift): the heap, the DOS memory blocks and their 1 KB steps (the far heap grows its block in 1 KB units from
the PSP) are where the original had them, and a padded run executes the original's instructions outside what the
padding moved (docs/96-phase2.md WP7).

overlay_tail N appends N zero bytes to each overlay's code: the overlays grow as 16 bytes of padding before their
code grow them, and nothing in them moves. Such a build (the timing twin, build.py --twin16) runs every size loop of
the padded build (the overlay manager moving an overlay: 8 more words), so the padded build must reproduce its
records exactly. A driver gets the same N bytes at the end of its file, before its uninitialised tail: both games
load a driver into a heap block of 64,000 bytes and shrink the block to the size its init reports, its end label,
so a padded driver moves every later heap block (EOB1's far heap then grows its DOS block at another moment). The
twin's source moves that label alike (16 uninitialised bytes before it under TWIN16, tools/build/emit.py), and the
header's MINALLOC counts the N bytes as loaded from the file.

Link map (JSON, written by tools/build/emit.py next to the sources):
  {"output": name, "kind": "exe" | "driver" | "fbov", "objects": [module names in link order],
   "segments": [{"name", "class", "start" (optional: checked), "generated": "stub" | "exeinfo", "group"}...],
   "relocs": [[module, segment, offset]...], "header": {"signature": hex, "maxalloc": n, "header_size": n or null},
   "trim": true, "overlays": [{"segment", "stub", "entries": [labels], "fixups": [[module, segment, offset]...],
   "pad": bytes}...], "exeinfo": hex}
"""
import collections, json, os, struct, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', 're'))
import omf  # noqa: E402

PUBLIC_COMBINE = {2, 4, 7}
STACK_COMBINE = 5
STACK_SHIFT = 0xC0                               # paragraphs a shifted build's stack moves up (3 KB)
STUB_HDR, STUB_ENTRY = 32, 5
NEAR_FORM = {0x9A: bytes((0x90, 0x0E, 0xE8)), 0xEA: bytes((0x90, 0x90, 0xE9))}   # TLINK 5.x: call far, jmp far
EXEINFO_SYMBOLS = (('__SEGTABLE__', 0), ('__SEGTABEND__', 1), ('__EXENAME__', 1), ('__EXEDATE__', 2))


def align_up(v, a):
    return (v + a - 1) // a * a


class LinkError(Exception):
    pass


class Contrib:
    """One module's piece of a segment."""
    def __init__(self, mi, mod, seg):
        self.mi, self.mod, self.seg = mi, mod, seg
        self.start = None


class Segment:
    def __init__(self, name, cls, combine):
        self.name, self.cls, self.combine = name, cls, combine
        self.contribs = []
        self.start = self.end = None
        self.group = None
        self.gen = None                         # 'stub' or 'exeinfo': content the linker writes
        self.gen_at = None
        self.overlay = None                     # the overlay record of an overlay segment or of a stub

    @property
    def frame(self):
        return self.start >> 4

    def __repr__(self):
        return 'Segment(%s %s %s-%s)' % (self.name, self.cls, self.start, self.end)


class Linker:
    def __init__(self, lmap, objdir, shifted=False, overlay_tail=0, seg_renames=None, patches=None):
        self.map = lmap
        self.shifted = shifted                   # a padded build: the map's starts and orders no longer apply
        self.overlay_tail = overlay_tail         # zero bytes after each overlay's code (the timing twin, WP7)
        self.stack_gap = 0                       # paragraphs added before the stack segment (shifted builds)
        self.fbov = lmap.get('kind') == 'fbov'
        sig = lmap.get('header', {}).get('signature', '')
        self.near_calls = len(sig) == 12 and sig[4:6] == 'fb' and int(sig[6:8], 16) >= 0x50   # TLINK 5.x
        self.modules = []
        for name in lmap['objects']:
            path = name if os.path.isabs(name) else os.path.join(objdir, name)
            mods = omf.read(path)
            if len(mods) != 1:
                raise LinkError('%s: %d modules' % (path, len(mods)))
            for sg in mods[0].segments[1:]:          # a C module's far segments get the original's names
                sg.name = (seg_renames or {}).get(os.path.basename(name).lower(), {}).get(sg.name, sg.name)
            for segname, at, old, new in (patches or {}).get(os.path.basename(name).lower(), ()):
                sg = next((x for x in mods[0].segments[1:] if x.name == segname), None)    # a variant's bytes
                if sg is None or bytes(sg.data[at:at + len(old)]) != old:
                    raise LinkError('%s: the patch at %s:%04x does not find its bytes %s' % (name, segname, at,
                                                                                            old.hex()))
                sg.data[at:at + len(new)] = new
            self.modules.append(mods[0])
        self.names = [os.path.splitext(os.path.basename(n))[0].lower() for n in lmap['objects']]
        self.warnings = []

    # -- layout ------------------------------------------------------------------------------------------------
    def collect(self):
        self.segs, self.contrib = {}, {}             # key -> Segment; (module index, seg index) -> Contrib
        order = []
        for mi, mod in enumerate(self.modules):
            for seg in mod.segments[1:]:
                key = self._key(mi, seg.index)
                s = self.segs.get(key)
                if s is None:
                    s = self.segs[key] = Segment(seg.name, seg.cls, seg.combine)
                    order.append(key)
                c = Contrib(mi, mod, seg)
                s.contribs.append(c)
                self.contrib[(mi, seg.index)] = c
        # groups: name -> [segment keys]
        self.groups = {}
        for mi, mod in enumerate(self.modules):
            for gi in range(1, len(mod.groups)):
                g = self.groups.setdefault(mod.groups[gi], [])
                for si in mod.members[gi]:
                    key = self._key(mi, si)
                    if key not in g:
                        g.append(key)
                    self.segs[key].group = mod.groups[gi]
        # segments the linker writes
        for e in self.map.get('segments', []):
            if not e.get('generated'):
                continue
            key = (e['name'], e['class'])
            s = self.segs.get(key)
            if s is None:
                s = self.segs[key] = Segment(e['name'], e['class'], 2)
                order.append(key)
            if any(c.seg.length for c in s.contribs):
                raise LinkError('segment %s is written by the linker, a module gives it bytes' % e['name'])
            s.gen = e['generated']
            if e.get('group'):
                g = self.groups.setdefault(e['group'], [])
                if key not in g:
                    g.append(key)
                s.group = e['group']
        # overlays
        self.ovl = []
        byname = {}
        for key, s in self.segs.items():
            byname.setdefault(s.name, []).append(s)
        for o in self.map.get('overlays', []):
            seg = [s for s in byname.get(o['segment'], []) if not s.gen]
            stub = [s for s in byname.get(o['stub'], []) if s.gen == 'stub']
            if len(seg) != 1 or len(stub) != 1:
                raise LinkError('overlay %s: segment or stub not found' % o['segment'])
            rec = dict(o, seg=seg[0], stubseg=stub[0])
            seg[0].overlay = stub[0].overlay = rec
            self.ovl.append(rec)
        ovl_keys = {k for k, s in self.segs.items() if s.overlay is not None and not s.gen}
        # order: the link map's list first, then the rest in first-seen order
        listed = []
        for e in self.map.get('segments', []):
            key = (e['name'], e['class'])
            if 'module' in e:
                key += (self.names.index(e['module']),)
            if key not in self.segs:
                raise LinkError('link map segment %s %s not defined by any object' % key[:2])
            listed.append((key, e))
        seen = {k2 for k2, _e in listed}
        rest = [k for k in order if k not in seen and k not in ovl_keys]
        if rest:
            self.warnings.append('segments not in the link map, placed last: %s' % ', '.join(k[0] for k in rest))
        self.order = listed + [(k, {}) for k in rest]

    def _key(self, mi, si):
        seg = self.modules[mi].segments[si]
        if seg.combine in PUBLIC_COMBINE or seg.combine == STACK_COMBINE:
            return (seg.name, seg.cls)
        return (seg.name, seg.cls, mi)

    def gen_size(self, s):
        if s.gen == 'stub':
            return STUB_HDR + STUB_ENTRY * len(s.overlay['entries'])
        if s.gen == 'exeinfo':
            return 8 * len(self.order) + 16
        raise LinkError('generated segment %s: kind %s' % (s.name, s.gen))

    def place(self):
        pos = 0
        for key, e in self.order:
            s = self.segs[key]
            first = True
            parts = [(c.seg.align or 1, c.seg.length, c) for c in s.contribs]
            if s.gen:
                parts.append((16, self.gen_size(s), None))
            for al, n, c in parts:
                pos = align_up(pos, al)
                if first and self.shifted and s.combine == STACK_COMBINE and 'start' in e:
                    want = e['start'] + 16 * STACK_SHIFT
                    if pos > want or (want - pos) % 16:
                        raise LinkError('stack segment at %05x: the padding below it exceeds %d paragraphs'
                                        % (pos, STACK_SHIFT))
                    self.stack_gap = (want - pos) // 16
                    pos = want
                if first:
                    if 'start' in e and e['start'] != pos and not self.shifted:
                        if e.get('force'):
                            pos = e['start']
                        else:
                            self.warnings.append('segment %s placed at %05x, the map says %05x'
                                                 % (s.name, pos, e['start']))
                    s.start = pos
                    first = False
                if c is None:
                    s.gen_at = pos
                else:
                    c.start = pos
                pos += n
            if first:
                s.start = pos
            s.end = pos
        self.image_end = pos
        # the overlays after the load image and the FBOV header
        if self.fbov:
            if pos % 16:
                raise LinkError('the load image ends at %05x, not at a paragraph' % pos)
            foff = 0
            for o in self.ovl:
                s = o['seg']
                p = s.start = pos + 16 + foff
                for c in s.contribs:
                    p = align_up(p, c.seg.align or 1)
                    c.start = p
                    p += c.seg.length
                p += self.overlay_tail
                s.end = p
                nfix = sum(1 for c in s.contribs for l in c.seg.links
                           if l.loc in (2, 3) and not self._near_in_overlay(c, l, o))
                o['foff'], o['csize'], o['fbytes'] = foff, p - s.start, 2 * nfix
                foff = align_up(foff + o['csize'] + o['fbytes'], 16) + o.get('pad', 0)
            self.ovr_size = foff
            pos += 16 + foff
        self.size = pos
        self.gframe = {}
        for g, keys in self.groups.items():
            self.gframe[g] = min(self.segs[k].start for k in keys) >> 4
        # publics
        self.publics = {}
        for mi, mod in enumerate(self.modules):
            for si, off, name in mod.publics:
                if si == 0:
                    continue
                c = self.contrib[(mi, si)]
                if name in self.publics:
                    raise LinkError('public %s defined twice' % name)
                g = mod.pubgroup.get(name, 0)
                self.publics[name] = (c.start + off, mod.groups[g] if g else None, self.segs[self._key(mi, si)])
        for s in self.segs.values():
            if s.gen == 'exeinfo':                   # TLINK's symbols: in _EXEINFO_, no group (frame its own)
                n = len(self.order)
                for name, k in EXEINFO_SYMBOLS:
                    self.publics.setdefault(name, (s.gen_at + (0, 8 * n, 8 * n + 12)[k], None, s))
        self.pub_ovl = {}                            # public in an overlay -> its overlay record
        for name, (_lin, _g, s) in self.publics.items():
            if s.overlay is not None and not s.gen:
                self.pub_ovl[name] = s.overlay
        for mi, mod in enumerate(self.modules):
            for name, _near, _size in mod.comdefs:
                if name not in self.publics:
                    raise LinkError('communal variable %s: not supported yet' % name)

    # -- the segment table -------------------------------------------------------------------------------------
    def segtable(self):
        """[(segment, end, flags, start)] in link order, TLINK's way (module docstring)."""
        res = [self.segs[k] for k, _e in self.order]
        index = {id(s): i for i, s in enumerate(res)}
        self.gfirst, gend = {}, {}
        for g, keys in self.groups.items():
            ms = [self.segs[k] for k in keys]
            self.gfirst[g] = min(ms, key=lambda s: (s.start, index.get(id(s), 1 << 30)))
            gend[g] = max(s.end for s in ms)
        rows = []
        for s in res:
            if s.gen == 'stub':
                rows.append((s.frame, s.end - s.frame * 16, 3, s.start - s.frame * 16))
            elif s.group:
                f = self.gframe[s.group]
                first = self.gfirst[s.group]
                if s is first:
                    rows.append((f, gend[s.group] - f * 16, 0, s.start - f * 16))
                else:
                    lin = f * 16 + s.start - first.start
                    rows.append((lin >> 4, ((lin & 15) - 1) & 0xFFFF, 4, lin & 15))
            else:
                flags = 1 if s.cls.endswith('CODE') or s.cls == 'STUBSEG' else 0
                rows.append((s.frame, s.end - s.frame * 16, flags, s.start - s.frame * 16))
        self.tab_index = index
        return rows

    def tab_entry(self, obj):
        """Segment table byte offset for a frame: a group (its first member), a segment (an overlay: its stub)."""
        if isinstance(obj, str):
            obj = self.gfirst[obj]
        if obj.overlay is not None and not obj.gen:
            obj = obj.overlay['stubseg']
        if id(obj) not in self.tab_index:
            raise LinkError('segment %s has no segment table entry' % obj.name)
        return 8 * self.tab_index[id(obj)]

    # -- fixups ------------------------------------------------------------------------------------------------
    def frame_of(self, mi, method, index, tframe, tobj, loc_seg, ovl):
        """(frame, frame object: Segment or group name)."""
        mod = self.modules[mi]
        if method == 0:
            s = self.segs[self._key(mi, index)]
            return s.frame, s
        if method == 1:
            g = mod.groups[index]
            return self.gframe[g], g
        if method == 2:
            return self._ext_frame(mod.externs[index], ovl)
        if method == 4:
            return loc_seg.frame, loc_seg
        if method == 5:
            return tframe, tobj
        raise LinkError('frame method %d' % method)

    def _ext_frame(self, name, ovl=None):
        if name not in self.publics:
            raise LinkError('unresolved external %s' % name)
        o = self.pub_ovl.get(name)
        if o is not None and o is not ovl:
            st = o['stubseg']
            return st.frame, st
        lin, grp, seg = self.publics[name]
        return (self.gframe[grp], grp) if grp else (seg.frame, seg)

    def _near_in_overlay(self, c, l, o):
        """A far call or jump of an overlay's object into the overlay itself, which apply() writes near (no
        fixup in the overlay's list)."""
        if l.loc != 3 or not l.at or c.seg.data[l.at - 1] not in NEAR_FORM:
            return False
        method, index = l.target[0], l.target[1]
        if method == 0:
            return self.segs[self._key(c.mi, index)] is o['seg']
        if method == 2:                              # the public's segment (before publics have addresses)
            name = self.modules[c.mi].externs[index]
            for mi, mod in enumerate(self.modules):
                for si, _off, n in mod.publics:
                    if n == name and si:
                        return self.segs[self._key(mi, si)] is o['seg']
        return False

    def target(self, mi, method, index, ovl=None):
        """(linear address, its natural frame, frame object) of a fixup target without displacement; a public of
        another overlay than ovl (None: the load image) is its stub entry."""
        mod = self.modules[mi]
        if method == 0:
            c = self.contrib[(mi, index)]
            s = self.segs[self._key(mi, index)]
            return c.start, s.frame, s
        if method == 1:
            g = mod.groups[index]
            f = self.gframe[g]
            return f * 16, f, g
        if method == 2:
            name = mod.externs[index]
            if name not in self.publics:
                raise LinkError('%s: unresolved external %s' % (self.names[mi], name))
            o = self.pub_ovl.get(name)
            if o is not None and o is not ovl:
                if name not in o['entries']:
                    raise LinkError('%s: %s is in overlay %s but no entry of it' % (self.names[mi], name, o['segment']))
                st = o['stubseg']
                return st.gen_at + STUB_HDR + STUB_ENTRY * o['entries'].index(name), st.frame, st
            f, obj = self._ext_frame(name, ovl)
            return self.publics[name][0], f, obj
        raise LinkError('target method %d' % method)

    def build(self):
        img = bytearray(self.size)
        init = bytearray(self.size)
        self.fixed = []                              # (linear of segment word, module, seg, offset in contrib)
        self.ovl_fixed = {id(o): [] for o in self.ovl}
        segs = [self.segs[k] for k, _e in self.order] + [o['seg'] for o in self.ovl]
        for s in segs:
            for c in s.contribs:
                n = c.seg.length
                img[c.start:c.start + n] = c.seg.data[:n]
                init[c.start:c.start + n] = c.seg.init[:n]
        if self.fbov:
            self.write_generated(img, init)
        for s in segs:
            for c in s.contribs:
                for l in c.seg.links:
                    self.apply(img, s, c, l)
        self.image, self.init = img, init

    def write_generated(self, img, init):
        rows = self.segtable()
        for s in self.segs.values():
            if s.gen == 'stub':
                o = s.overlay
                b = bytearray(struct.pack('<2sHIHHHH', b'\xcd\x3f', 0, o['foff'], o['csize'], o['fbytes'],
                                          len(o['entries']), 0) + bytes(16))
                for name in o['entries']:
                    if self.pub_ovl.get(name) is not o:
                        raise LinkError('overlay %s: entry %s is not its public' % (o['segment'], name))
                    b += b'\xcd\x3f' + struct.pack('<H', self.publics[name][0] - o['seg'].start) + b'\0'
            elif s.gen == 'exeinfo':
                b = bytearray()
                for i, r in enumerate(rows):
                    b += struct.pack('<4H', *r)
                    self.fixed.append((s.gen_at + 8 * i, '@exeinfo', s.name, 8 * i))
                b += bytes.fromhex(self.map.get('exeinfo', '')).ljust(16, b'\0')[:16]
            else:
                continue
            img[s.gen_at:s.gen_at + len(b)] = b
            init[s.gen_at:s.gen_at + len(b)] = b'\1' * len(b)
        trap = self.publics.get('__OVRTRAP__')
        if trap is not None:                         # TLINK writes int 3Fh at the trap; OVRDATA's object has zeros
            img[trap[0]:trap[0] + 2] = b'\xcd\x3f'
            init[trap[0]:trap[0] + 2] = b'\1\1'

    def apply(self, img, s, c, l):
        ovl = s.overlay if not s.gen else None
        loc_lin = c.start + l.at
        tlin, tframe, tobj = self.target(c.mi, *l.target, ovl=ovl)
        tlin += l.disp
        frame, fobj = self.frame_of(c.mi, l.frame[0], l.frame[1], tframe, tobj, s, ovl)
        where = '%s %s+%04x' % (self.names[c.mi], c.seg.name, l.at)
        if l.loc in (1, 5):                          # 16-bit offset
            o = getattr(tobj, 'overlay', None)
            addend = struct.unpack_from('<H', img, loc_lin)[0]
            if l.segrel and o is not None and not tobj.gen and self.is_entry(o, tlin + addend):
                # the offset of an overlay's function taken as a pointer (C: pageBreakFunc = f; its segment word
                # names the stub): TLINK writes the stub entry's offset, as for a far pointer
                tlin, frame, fobj = self.stub_entry(o, tlin + addend, where)
                struct.pack_into('<H', img, loc_lin, 0)
            if l.segrel:
                v = tlin - frame * 16
            else:
                v = tlin - (loc_lin + 2)
                if self._space(tlin) != self._space(loc_lin):
                    raise LinkError('%s: a near branch to another overlay or out of one' % where)
            old = struct.unpack_from('<H', img, loc_lin)[0]
            if l.segrel and not 0 <= v < 0x10000:
                raise LinkError('%s: offset %x out of frame %04x' % (where, v, frame))
            struct.pack_into('<H', img, loc_lin, (old + v) & 0xFFFF)
        elif l.loc in (0, 4):                        # low or high byte
            v = tlin - frame * 16 if l.segrel else tlin - (loc_lin + 1)
            v = (v >> 8) if l.loc == 4 else v
            img[loc_lin] = (img[loc_lin] + v) & 0xFF
        elif l.loc == 2:                             # segment
            self.seg_word(img, loc_lin, frame, fobj, ovl, c, l.at)
        elif l.loc == 3 and (self.near_calls or ovl is not None) and loc_lin and img[loc_lin - 1] in NEAR_FORM and fobj is s \
                and tobj is s and s.start <= tlin < s.end:   # TLINK 5.x: a far call or jump into its own segment
            old = struct.unpack_from('<H', img, loc_lin)[0]  # the object's own offset part (a segment target)
            img[loc_lin - 1:loc_lin + 2] = NEAR_FORM[img[loc_lin - 1]]
            struct.pack_into('<H', img, loc_lin + 2, (tlin + old - (loc_lin + 4)) & 0xFFFF)
        elif l.loc == 3:                             # far pointer
            old = struct.unpack_from('<H', img, loc_lin)[0]
            o = getattr(tobj, 'overlay', None)
            if o is not None and not tobj.gen and o is not ovl:   # into an overlay by its segment, from outside it
                tlin, frame, fobj = self.stub_entry(o, tlin + old, where)
                old = 0
            v = tlin - frame * 16
            if not 0 <= v < 0x10000:
                raise LinkError('%s: offset %x out of frame %04x' % (where, v, frame))
            struct.pack_into('<H', img, loc_lin, (old + v) & 0xFFFF)
            self.seg_word(img, loc_lin + 2, frame, fobj, ovl, c, l.at + 2)
        else:
            raise LinkError('%s: location type %d' % (where, l.loc))

    def is_entry(self, o, lin):
        """Whether lin is the address of one of overlay o's stub entries."""
        return any(e in self.publics and self.publics[e][0] == lin for e in o['entries'])

    def stub_entry(self, o, lin, where):
        """(linear address, frame, stub) of the stub entry of overlay o's public label at lin."""
        for i, e in enumerate(o['entries']):
            if e in self.publics and self.publics[e][0] == lin:
                st = o['stubseg']
                return st.gen_at + STUB_HDR + STUB_ENTRY * i, st.frame, st
        raise LinkError('%s: a far pointer into overlay %s at %05x, no entry of it' % (where, o['segment'], lin))

    def seg_word(self, img, lin, frame, fobj, ovl, c, at):
        old = struct.unpack_from('<H', img, lin)[0]
        if ovl is None:
            struct.pack_into('<H', img, lin, (old + frame) & 0xFFFF)
            self.fixed.append((lin, self.names[c.mi], c.seg.name, at))
        else:
            struct.pack_into('<H', img, lin, (old + self.tab_entry(fobj)) & 0xFFFF)
            self.ovl_fixed[id(ovl)].append((lin, self.names[c.mi], c.seg.name, at))

    def _space(self, lin):
        for o in self.ovl:
            if o['seg'].start <= lin <= o['seg'].end:
                return id(o)
        return None

    # -- output ------------------------------------------------------------------------------------------------
    def ordered(self, fixed, listed, what):
        """Linear addresses of fixed segment words: the listed (module, segment, offset) first, then by address.
        In a shifted build the offsets are not the map's, but padding moves the words of a piece without reordering
        them: the k-th listed word of a module's segment is its k-th fixed one (all by address if the counts
        differ)."""
        if self.shifted:
            fx, ls = collections.defaultdict(list), collections.defaultdict(list)
            for lin, mod, seg, off in fixed:
                fx[(mod, seg)].append((off, lin))
            for mod, seg, off in listed:
                ls[(mod, seg)].append(off)
            if any(len(fx.get(k, ())) != len(v) for k, v in ls.items()):
                return sorted(lin for lin, *_x in fixed)
            by_key = {}
            for k, offs in ls.items():
                for off, (_o, lin) in zip(sorted(offs), sorted(fx[k])):
                    by_key[k + (off,)] = lin
        else:
            by_key = {(mod, seg, off): lin for lin, mod, seg, off in fixed}
        out, used = [], set()
        for mod, seg, off in listed:
            lin = by_key.get((mod, seg, off))
            if lin is None:
                self.warnings.append('listed %s %s %s+%04x has no fixup' % (what, mod, seg, off))
                continue
            out.append(lin)
            used.add(lin)
        rest = sorted(lin for lin, *_x in fixed if lin not in used)
        if rest and listed:
            self.warnings.append('%d %ss not in the link map' % (len(rest), what))
        return out + rest

    def relocs(self):
        """MZ relocations in the link map's order, then the unlisted ones by address."""
        return self.ordered(self.fixed, self.map.get('relocs', []), 'relocation')

    def entry(self):
        for mi, mod in enumerate(self.modules):
            if mod.start:
                (fm, fi), (tm, ti), disp = mod.start
                tlin, tframe, tobj = self.target(mi, tm, ti)
                tlin += disp
                frame = tframe if fm == 5 else self.frame_of(mi, fm, fi, tframe, tobj, None, None)[0]
                return frame, tlin - frame * 16
        return 0, 0

    def stack(self):
        for key, _e in self.order:
            s = self.segs[key]
            if s.combine == STACK_COMBINE:
                return s.frame, s.end - s.frame * 16
        return 0, 0

    def mz(self):
        h = self.map.get('header', {})
        relocs = self.relocs()
        trim = self.map.get('trim', True)
        size = self.image_end
        end = size
        if trim:
            while end > 0 and not self.init[end - 1]:
                end -= 1
        image = bytes(self.image[:end])
        if self.map.get('kind') == 'driver' and self.overlay_tail:
            image += bytes(self.overlay_tail)      # the timing twin: the file grows as PAD16 grows it, nothing moves
        sig = bytes.fromhex(h.get('signature', '0100fb306a72'))
        lfarlc = 0x1C + len(sig)
        lfarlc = max(lfarlc, h.get('lfarlc', 0x3E))
        hsize = h.get('header_size') or (lfarlc + 4 * len(relocs) + 511) // 512 * 512
        total = hsize + len(image)
        tail = self.overlay_tail if self.map.get('kind') == 'driver' else 0
        minalloc = (max(0, size - end - tail) + 15) // 16
        cs, ip = self.entry()
        ss, sp = self.stack()
        hdr = bytearray(hsize)
        struct.pack_into('<2s13H', hdr, 0, b'MZ', total % 512, (total + 511) // 512, len(relocs), hsize // 16,
                         minalloc, h.get('maxalloc', 0xFFFF), ss, sp, 0, ip, cs, lfarlc, 0)
        hdr[0x1C:0x1C + len(sig)] = sig
        for i, lin in enumerate(relocs):
            seg = self._reloc_seg(lin)
            struct.pack_into('<HH', hdr, lfarlc + 4 * i, lin - seg * 16, seg)
        out = bytes(hdr) + image
        if self.fbov:
            out += self.overlay_data(hsize)
        return out

    def overlay_data(self, hsize):
        """The FBOV header and the overlays: code, fixup list, free space."""
        ex = next(s for s in self.segs.values() if s.gen == 'exeinfo')
        out = bytearray(b'FBOV' + struct.pack('<III', self.ovr_size, hsize + ex.gen_at, len(self.order)))
        for o in self.ovl:
            s = o['seg']
            lins = self.ordered(self.ovl_fixed[id(o)], o.get('fixups', []), 'overlay fixup')
            if 2 * len(lins) != o['fbytes']:
                raise LinkError('overlay %s: %d fixups, %d expected' % (o['segment'], len(lins), o['fbytes'] // 2))
            blob = bytes(self.image[s.start:s.start + o['csize']]) + struct.pack('<%dH' % len(lins),
                                                                              *[x - s.start for x in lins])
            out += blob
            out += bytes(16 + o['foff'] + align_up(len(blob), 16) + o.get('pad', 0) - len(out))
        if len(out) != 16 + self.ovr_size:
            raise LinkError('overlay data: %d bytes, %d expected' % (len(out) - 16, self.ovr_size))
        return bytes(out)

    def _reloc_seg(self, lin):
        """The relocation entry's segment: the frame of the segment the word lies in (its group's unless the
        linker wrote the segment)."""
        best = None
        for key, _e in self.order:
            s = self.segs[key]
            if s.start <= lin < s.end and (best is None or s.start >= best.start):
                best = s
        if best is None:
            raise LinkError('relocation at %05x outside every segment' % lin)
        f = self.gframe[best.group] if best.group and not best.gen else best.frame
        if lin - f * 16 >= 0x10000:
            f = best.frame
        return f

    def link(self):
        self.collect()
        self.place()
        self.build()
        return self.mz()

    def mapfile(self):
        out = []
        for key, _e in self.order:
            s = self.segs[key]
            out.append('%05x-%05x %-12s %-10s %s' % (s.start, s.end, s.name, s.cls, s.group or ''))
            for c in s.contribs:
                if c.seg.length:
                    out.append('    %05x %5d %s' % (c.start, c.seg.length, self.names[c.mi]))
        for o in self.ovl:
            s = o['seg']
            out.append('overlay %s: file offset %x after the FBOV header, %d bytes, %d fixups' % (
                s.name, o['foff'], o['csize'], o['fbytes'] // 2))
        return '\n'.join(out)


    def layout(self):
        """The program's pieces for tools/oracle/lockstep.py (layout.json): {"image": [[module, segment, start in
        the load image, bytes]...], "overlays": [[segment, [[module, start in the overlay, bytes]...], stub segment,
        stub start in the load image]...]}."""
        image = []
        for key, _e in self.order:
            s = self.segs[key]
            for c in s.contribs:
                if c.seg.length:
                    image.append([self.names[c.mi], s.name, c.start, c.seg.length])
            if s.gen:
                image.append(['@' + s.gen, s.name, s.gen_at, self.gen_size(s)])
        ovls = [[o['seg'].name, [[self.names[c.mi], c.start - o['seg'].start, c.seg.length]
                                 for c in o['seg'].contribs if c.seg.length], o['stubseg'].name, o['stubseg'].gen_at]
                for o in self.ovl]
        return {'image': image, 'overlays': ovls}


def diff_report(a, b, limit=20):
    out = []
    if len(a) != len(b):
        out.append('sizes differ: %d (built) vs %d (original)' % (len(a), len(b)))
    n = 0
    for k in range(min(len(a), len(b))):
        if a[k] != b[k]:
            out.append('  file offset %06x: %02x, original %02x' % (k, a[k], b[k]))
            n += 1
            if n >= limit:
                out.append('  ...')
                break
    return out


def main(argv):
    args = [x for x in argv if not x.startswith('--')]
    opt = lambda name: argv[argv.index(name) + 1] if name in argv else None
    for name in ('--obj-dir', '--out', '--compare'):
        if opt(name):
            args.remove(opt(name))
    with open(args[0], encoding='utf-8') as fh:
        lmap = json.load(fh)
    objdir = opt('--obj-dir') or os.path.dirname(os.path.abspath(args[0]))
    lk = Linker(lmap, objdir)
    data = lk.link()
    out = opt('--out') or os.path.join(objdir, lmap['output'])
    with open(out, 'wb') as fh:
        fh.write(data)
    for w in lk.warnings:
        print('warning:', w)
    if '--map' in argv:
        print(lk.mapfile())
    if opt('--compare'):
        with open(opt('--compare'), 'rb') as fh:
            orig = fh.read()
        if orig == data:
            print('%s: identical to the original' % lmap['output'])
        else:
            print('%s: differs from the original' % lmap['output'])
            print('\n'.join(diff_report(data, orig)))
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
