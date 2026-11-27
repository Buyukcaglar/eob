# SPDX-License-Identifier: GPL-3.0-or-later
"""Phase 3 tools (docs/97-phase3.md WP1, WP3-WP5, WP7-WP9, WP11, WP15): BSS order model, lint, names, pad points,
scaffold, classification, common modules, compiler rules.

The BSS order model is checked against the orders the pilot's C reproduces byte for byte (EOB1 START.EXE under TC++
1.00, EOB2 SETUP.EXE under BC++ 2.0): names only, no game data. The compiler tests compile small synthetic C files
with the original compilers in headless DOSBox-X (tools/dec/cc.py) and are skipped when those are not installed.
Run: python -I -m unittest discover -s tests/unit
"""
import collections, os, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'dec'), os.path.join(ROOT, 'tools', 'build'), os.path.join(ROOT, 'tools', 're')]
import bssorder  # noqa: E402
import lint  # noqa: E402


class BssOrder(unittest.TestCase):
    def test_single_character(self):
        self.assertEqual(bssorder.tc_hash('i', 'tcpp100'), ord('i'))
        self.assertEqual(bssorder.tc_hash('i', 'bcpp20'), ord('i'))

    def test_pilot_orders(self):
        # the globals of the pilot's C in the original's _BSS order, defined in that order (start.c, setup.c)
        start = ['i', 'graphicsMode', 'soundMode', 'useMouse', 'adapter', 'bit', 'videoInfo']
        setup = ['vidInfo', 'videoMode', 'textAttr', 'wantMouse', 'sndMode', 'yesNoText']
        self.assertEqual(bssorder.check(start, 'tcpp100'), [])
        self.assertEqual(bssorder.check(setup, 'bcpp20'), [])
        self.assertEqual(bssorder.order(list(reversed(start)), 'tcpp100'), start)

    def test_toolchains_differ(self):
        # BCC 2.0 counts the NUL: the same two names can swap places between the compilers
        self.assertNotEqual(bssorder.tc_hash('videoMode', 'tcpp100'), bssorder.tc_hash('videoMode', 'bcpp20'))
        self.assertEqual(bssorder.order(['a1', 'b2', 'c3'], 'bcpp31'), ['c3', 'b2', 'a1'])


class Lint(unittest.TestCase):
    def test_clean(self):
        text = ('#include "dt.h"\n'
                '/*@ 0000:0010 */\n'
                'DT_PLATFORM void probe(void)\n'
                '{\n'
                '    if (*DT_FP(char, 0xF000, 0xC000) == 0x21)   /* f_0000_0010 in a comment is fine */\n'
                '        show("d_5a4d in a string is fine");\n'
                '}\n'
                '\n'
                'int add(int a, int b)\n'
                '{\n'
                '    return a + b;    /* match: kept as the original adds */\n'
                '}\n')
        res = lint.check_text(text)
        self.assertEqual((res['names'], res['borland'], res['platform']), ([], [], []))
        self.assertEqual((res['functions'], res['marked'], res['match']), (2, 1, 1))

    def test_failures(self):
        text = ('void f_0cf7_0007(void)\n'
                '{\n'
                '    int86(0x10, &regs, &regs);\n'
                '    x = *(char far *)0xF000C000L;\n'
                '    y = d_5a4d + p->unk0E;\n'
                '}\n'
                'DT_PLATFORM int pure(int a)\n'
                '{\n'
                '    return a;\n'
                '}\n')
        res = lint.check_text(text)
        self.assertEqual(res['names'], ['1: f_0cf7_0007', '5: d_5a4d'])
        self.assertEqual(res['borland'], ['4: far'])
        self.assertEqual(len(res['platform']), 2)           # f uses int86 unmarked; pure is marked for nothing
        self.assertEqual(res['unk'], 1)


class Names(unittest.TestCase):
    def test_declared_name(self):
        import names
        cases = {
            'DT_PLATFORM void main(void)': 'main',
            'extern void putCharRep(char c, char attr, int count);': 'putCharRep',
            'char adapterMask[7] = { 0, 0, 1, 5, 9, 13, 3 };': 'adapterMask',
            'char *menu[5] = { "1. CGA", "2. EGA" };': 'menu',
            'struct VideoInfo vidInfo;': 'vidInfo',
            'void printCentered(register char *s)': 'printCentered',
            'int (*handler)(int);': 'handler',
            'extern void (FAR *copyPageFunc)();': 'copyPageFunc',
            'extern u8 FAR *curFont;': 'curFont',
            'u8 FAR *loadFont(char FAR *name)': 'loadFont',
        }
        for text, want in cases.items():
            self.assertEqual(names.declared_name(text), want, text)

    def test_objdiff_declared_name(self):
        import objdiff
        cases = {
            'extern void (FAR *setClipFunc)(int left, int right, int top, int bottom);': ('setClipFunc', False),
            'extern void (FAR *drawShapeFunc)(int page, u8 FAR *shape, int x, int y);': ('drawShapeFunc', False),
            'extern int (FAR *memErrorFunc)(void);': ('memErrorFunc', False),
            'extern void FAR *memAlloc(unsigned long size, int flags);': ('memAlloc', True),
            'void (*getvect(int n))(void);': ('getvect', True),
            'extern ScreenDim screenDims[];': ('screenDims', False),
            'int dimBot;': ('dimBot', False),
            'extern void setButtonHook(int unused, void (FAR *hook)());': ('setButtonHook', True),
            'void DT_INTERRUPT (FAR *oldInt3F)();': ('oldInt3F', False),
            'extern void DT_INTERRUPT ovrInterrupt();': ('ovrInterrupt', True),
        }
        for text, want in cases.items():
            self.assertEqual(objdiff._declared_name(text), want, text)

    def test_c_tags(self):
        import names
        src = ('/*@ DGROUP:00a8 */ char detected = 0;\n'
               '/*@ 0000:0239 */\n'
               'void main(void)\n'
               '{\n'
               '    /*@ DGROUP:0be4 */ static union REGS regs;\n'
               '}\n')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'x.c')
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(src)
            self.assertEqual(names.c_tags(p), [('DGROUP:00a8', 'detected', 1), ('0000:0239', 'main', 2)])


class PadPoints(unittest.TestCase):
    def test_asm_pads(self):
        import build
        src = ('_TEXT SEGMENT\n'
               '; 0000:0239-16a2, 5225 bytes\n'
               'IFDEF PAD16\n'
               '    db 16 dup(0)                                    ; padding (shiftable builds)\n'
               'ENDIF\n'
               '_main:\n'
               '_TEXT ENDS\n'
               '_DATA SEGMENT\n'
               'IFDEF PAD2\n'
               '    db 2 dup(0)                                     ; padding (shiftable builds)\n'
               'ENDIF\n'
               '    db 3 dup(0)\n'
               '_DATA ENDS\n')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'm.asm')
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(src)
            self.assertEqual(build.asm_pads(p), [('_TEXT', 'PAD16', 16), ('_DATA', 'PAD2', 2)])


class Scaffold(unittest.TestCase):
    def test_function_entries(self):
        """A label after a call of exit is a dead fragment, one the code before falls into a second entry, one after
        a jump table a function: only those start C functions."""
        import scaffold
        src = ("_TEXT SEGMENT BYTE PUBLIC 'CODE'\n"
               '_TEXT ENDS\n'
               "_DATA SEGMENT WORD PUBLIC 'DATA'\n"
               '_DATA ENDS\n'
               'EXTRN _exit:NEAR\n'
               '_TEXT SEGMENT\n'
               '; 0000:0010-0030, 32 bytes\n'
               '_f:\n'
               '    push bp\n'
               '    call near ptr _exit\n'
               'f_0000_0014:\n'
               '    inc sp\n'
               '    ret\n'
               'f_0000_0017:\n'
               '    push bp\n'
               'f_0000_0018:\n'
               '    pop bp\n'
               'l_0000_0019:\n'
               '    ret\n'
               '    c_0000_001a label byte\n'
               '    dw offset l_0000_0019\n'
               '_g:\n'
               '    ret\n'
               '_TEXT ENDS\n'
               '_DATA SEGMENT\n'
               '; 01b5:0000-0004, 4 bytes\n'
               '_table label word\n'
               '    dw offset d_0002\n'
               'd_0002 label byte\n'
               "    db 'a', 0\n"
               '_DATA ENDS\n')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'm.asm')
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(src)
            pieces, externs = scaffold.parse(p)
        self.assertEqual(externs, [('_exit', 'NEAR')])
        self.assertEqual([(n, k) for n, k, _b in pieces[0]['items']],
                         [('_f', 'func'), ('f_0000_0014', 'frag'), ('f_0000_0017', 'func'), ('f_0000_0018', 'entry'),
                          ('l_0000_0019', 'local'), ('_g', 'func')])
        self.assertEqual([(n, k) for n, k, _b in pieces[1]['items']], [('_table', 'data'), ('d_0002', 'data')])
        self.assertEqual((pieces[1]['frame'], pieces[1]['size']), ('01b5', 4))


class DataPart(unittest.TestCase):
    def test_owners(self):
        """Owners follow the link order; a table the modules use out of order goes to the data-only module between
        them; a label nobody names goes to the module after it, unless that cut would fall on an odd address."""
        import datapart
        order, cheap = ['a', 'b', 'c', 'd'], {'b'}

        def owners(gap_at):
            items = [('a1', {'a'}, 0x100), ('t1', {'d'}, 0x102), ('t2', {'a'}, 0x104), ('t3', {'d'}, 0x106),
                     ('c1', {'c'}, 0x110), ('u', set(), gap_at), ('d1', {'d'}, 0x114)]
            cost, ks = datapart.assign(items, order, cheap, back=True)
            return cost, ''.join(order[k] for k in ks)

        self.assertEqual(owners(0x112), (1.5, 'abbbcdd'))
        self.assertEqual(owners(0x113), (1.5, 'abbbccd'))
        forced = [('a1', {'a'}, 0x100), ('t1', 'c', 0x102), ('t2', {'a', 'c'}, 0x104)]
        self.assertEqual(datapart.assign(forced, order, cheap, back=True), (0.0, [0, 2, 2]))


class FieldTypes(unittest.TestCase):
    """WP9: tools/dec/fields.py reads a types.h (offsets from the fields' sizes, nested structs and arrays expanded
    into leaves) and judges an access by the leaf it lands on."""
    TEXT = '\n'.join([
        '#include "dt.h"',
        'typedef s16 Item;                       /* an index */',
        '/* Dice: a struct',
        '   whose comment spans lines. */',
        'typedef struct Dice {',
        '    u8 times;                           /* 00 */',
        '    s8 base;                            /* 01 */',
        '} Dice;',
        'DT_SIZE(Dice, 2);',
        'typedef struct Rec {',
        '    u8 id;                              /* 00 */',
        '    Item inv[3];                        /* 01 */',
        '    u32 timer;                          /* 07: a long */',
        '    char FAR *name;                     /* 0B */',
        '    Dice dice[2];                       /* 0F */',
        '    void (FAR *done)();                 /* 13 */',
        '} Rec;',
        'DT_SIZE(Rec, 0x17);', ''])

    def types(self, text):
        import fields
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'types.h')
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(text)
            return fields.Types(path)

    def test_layout(self):
        import fields
        t = self.types(self.TEXT)
        self.assertEqual(t.errors, [])
        self.assertEqual((t.size('Item'), t.size('Dice'), t.size('Rec')), (2, 2, 0x17))
        o = fields.layout(t, 'Rec', 4)
        for leaf in [(0x03, 2, 'inv[1]'), (0x07, 4, 'timer'), (0x0B, 4, 'name'), (0x12, 1, 'dice[1].base'),
                     (0x13, 4, 'done')]:
            self.assertIn(leaf, o['leaves'])
        self.assertIn((0x0F, 0x13, 2), o['arrays'])

    def test_judge(self):
        import fields
        o = fields.layout(self.types(self.TEXT), 'Rec', 4)

        def ok(rel, sizes, stride=0):
            return fields.judge(o, rel, sizes, stride)[1] == []
        self.assertTrue(ok(0x07, {2}) and ok(0x09, {2}) and ok(0x0B, {4}))     # a long or far pointer as two words
        self.assertFalse(ok(0x08, {1}))                                         # a byte inside a long
        self.assertFalse(ok(0x01, {4}))                                         # wider than the field
        self.assertTrue(ok(0x01, {2}, 2) and ok(0x0F, {1}, 0x17) and ok(0x0F, {1}, 2))   # inventory, records, dice
        self.assertFalse(ok(0x0F, {1}, 3))                                      # a stride that fits nothing

    def test_errors(self):
        bad = self.TEXT.replace('/* 07: a long */', '/* 08 */').replace('DT_SIZE(Rec, 0x17)', 'DT_SIZE(Rec, 0x18)')
        bad = bad.replace('char FAR *name;', 'char *name;')
        errors = self.types(bad).errors
        self.assertEqual(len(errors), 3)
        self.assertTrue(any('timer at 7, its comment says 08' in e for e in errors))
        self.assertTrue(any('name: a pointer without FAR or NEAR' in e for e in errors))
        self.assertTrue(any('DT_SIZE(Rec, 0x18)' in e for e in errors))


class PointerObjects(unittest.TestCase):
    """WP11: an object row may name a pointer type, one field that code reads as two words when it is FAR."""
    def test_pointer_row(self):
        import fields
        m = fields.OBJECT_TYPE.match('u8 FAR *')
        self.assertEqual((m.group(1), m.group(2), m.group(3)), ('u8', 'FAR', None))
        self.assertEqual(fields.OBJECT_TYPE.match('EoBItem[500]').group(3), '500')
        self.assertIsNone(fields.OBJECT_TYPE.match('u8 *'))
        o = fields.layout(FieldTypes().types(FieldTypes.TEXT), 'u8 FAR *')
        self.assertEqual((o['size'], o['leaves']), (4, [(0, 4, 'u8 FAR *')]))
        self.assertEqual(fields.judge(o, 2, {2}, 0)[1], [])                     # the segment word


class CommonModules(unittest.TestCase):
    """WP11: a module that two programs share is one file in derived/dec/<game>/common/ (uses.tsv), compiled under
    each module's name; names.py moves its tags to the other program through the generated assembler."""
    def test_job_name(self):
        import cc
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'font.c')
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write('int x;\n')
            a, b = cc.Job(p, 'tcpp100', ['-ml'], name='seg33'), cc.Job(p, 'tcpp100', ['-ml'], name='seg13')
            self.assertEqual((a.stem, b.stem, cc.Job(p, 'tcpp100').stem), ('SEG33', 'SEG13', 'FONT'))
            self.assertNotEqual(a.key(), b.key())                           # the object's names differ
            self.assertTrue(a.command().endswith(' SEG33.C'))
            self.assertRaises(ValueError, cc.Job, p, 'tcpp100', [], (), 'toolongname')

    def test_dec_source(self):
        import build
        path, tags = build.dec_source('eob1/intro', 'seg13')
        self.assertEqual(os.path.relpath(path, build.DEC_DIR).replace('\\', '/'), 'eob1/common/font.c')
        self.assertEqual(tags, ('eob1/eob', 'seg33'))
        self.assertEqual(build.dec_source('eob1/eob', 'seg33')[1], ('eob1/eob', 'seg33'))
        self.assertEqual(build.dec_source('eob1/start', 'start')[1], ('eob1/start', 'start'))
        self.assertEqual(build.dec_source('eob1/eob', 'seg36'), (None, None))     # assembler by origin

    def test_twin_map(self):
        import names
        m = names.twin_map('eob1/eob', 'seg33', 'eob1/intro', 'seg13')
        self.assertEqual(m['1a47:0005'], '09b5:000e')                       # loadFont
        self.assertEqual(m['DGROUP:fe4e'], 'DGROUP:2d28')                   # curFont, in the data files
        self.assertEqual(m['DGROUP:8100'], 'DGROUP:1f8c')                   # fontWidth, another module's
        tags = {n: a for a, n, _f, _l in names.program_tags('eob1/intro')}
        self.assertEqual((tags['loadFont'], tags['curFont']), ('09b5:000e', 'DGROUP:2d28'))


def have_program(pid):
    import build
    row = [r for r in build.PROGRAMS if r[0] == pid][0]
    layout = os.path.join(ROOT, 'build', 'asm', *pid.split('/'), 'layout.json')
    return os.path.exists(layout) and build.find_original(row[1], row[2], row[3]) is not None


class Classify(unittest.TestCase):
    @unittest.skipUnless(have_program('eob1/start'), 'EOB1 START.EXE or its build (build/asm) not available')
    def test_pilot_modules(self):
        """The pilot's modules, whose origin the pilot settled: start is C, probes is assembler with C-callable
        entry points (asm*); main's dead tails are fragments."""
        import build, classify
        row = [r for r in build.PROGRAMS if r[0] == 'eob1/start'][0]
        _pid, _p, _a, funcs = classify.classify_program(row)
        kinds = {mod: collections.Counter(fn.kind for fn in fns) for (mod, _k), fns in funcs.items()}
        self.assertEqual(kinds['start'], collections.Counter({'C': 2, 'frag': 2}))
        self.assertGreaterEqual(kinds['probes']['asm'], 2 * kinds['probes']['C'])


def have_compilers():
    import dosrun
    return os.path.exists(dosrun.DOSBOX) and os.path.isdir(dosrun.TOOLCHAINS['bcpp20'])


@unittest.skipUnless(have_compilers(), 'DOSBox-X or Borland C++ 2.0 not installed (tools/external)')
class CompilerRules(unittest.TestCase):
    def test_register_allocation_bcpp20(self):
        """BC++ 2.0 -O gives SI and DI to the variables declared register first, by use count, and only then to
        automatic ones (the pilot's chooseSound and chooseMouse: key register, again plain)."""
        import cc
        from capstone import Cs, CS_ARCH_X86, CS_MODE_16
        import omf
        src = ('extern int readKey(void); extern void f(int); extern int m;\n'
               'int s(void) { register int key; int again; again = 1; f(1);\n'
               ' while (again) { f(2); key = readKey(); f(3); switch (key) { case 0x1b: return 0x1b;\n'
               ' case 49: m = 1; f(4); again = 0; break; case 50: f(5); m = 2; again = 0; break;\n'
               ' case 51: f(6); m = 0; again = 0; break; } } f(7); return 1; }\n')
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'regs.c')
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write(src)
            r = cc.compile([cc.Job(p, 'bcpp20', ['-ms', '-O', '-G'])], cache=False)[0]
            self.assertTrue(r.ok, r.messages)
            code = [s for s in omf.read(r.obj)[0].segments[1:] if s.is_code][0]
            text = ['%s %s' % (x.mnemonic, x.op_str) for x in Cs(CS_ARCH_X86, CS_MODE_16).disasm(bytes(code.data), 0)]
        self.assertIn('mov di, 1', text)                     # again: DI, though used more often than key
        self.assertIn('mov si, ax', text)                    # key = readKey(): SI


if __name__ == '__main__':
    unittest.main()
