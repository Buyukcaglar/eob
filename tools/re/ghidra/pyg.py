# SPDX-License-Identifier: GPL-3.0-or-later
"""PyGhidra side of the Ghidra view (docs/94-phase1.md WP9). Run with the PyGhidra venv's Python (view.py does);
it reads only the layout JSON written by layout.py, so it needs neither capstone nor the game files.

  pyg.py import <project dir> <project name> <layout.json>... [--analyse]
      create (or replace) one program per layout: memory blocks, the database's instructions (disassembled at
      exactly the database's instruction starts, flow restricted to its instruction bytes), its functions with
      their bodies and names, stub entries as thunks of the overlay functions, data labels, DS = DGROUP;
      --analyse also runs Ghidra's auto-analysis afterwards
  pyg.py export <project dir> <project name> <out.json>
      the names a user gave in Ghidra (source USER_DEFINED): [{program, lin, seg, off, kind, name}]
  pyg.py decompile <project dir> <project name> <program> <out.json> [<lo lin> <hi lin>]
      Ghidra's decompilation of each function of one program (entry in lo..hi when given): [{lin, seg, off,
      name, c}], the draft C of docs/97-phase3.md section 4 (never committed)
"""
import base64, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))


def start():
    if 'GHIDRA_INSTALL_DIR' not in os.environ:
        ext = os.path.join(ROOT, 'tools', 'external')
        for d in sorted(os.listdir(ext)):
            if d.startswith('ghidra-'):
                sub = [s for s in os.listdir(os.path.join(ext, d)) if s.startswith('ghidra_')]
                if sub:
                    os.environ['GHIDRA_INSTALL_DIR'] = os.path.join(ext, d, sub[0])
    import pyghidra
    pyghidra.start()


def project(pdir, pname):
    from ghidra.base.project import GhidraProject
    pdir = os.path.abspath(pdir)
    os.makedirs(pdir, exist_ok=True)
    if os.path.exists(os.path.join(pdir, pname + '.gpr')):
        return GhidraProject.openProject(pdir, pname, True)
    return GhidraProject.createProject(pdir, pname, False)


def build(gp, d, analyse):
    import jpype
    from java.io import ByteArrayInputStream
    from java.math import BigInteger
    from ghidra.app.cmd.disassemble import DisassembleCommand
    from ghidra.app.cmd.function import CreateFunctionCmd
    from ghidra.program.database import ProgramDB
    from ghidra.program.model.address import AddressSet
    from ghidra.program.model.lang import LanguageID
    from ghidra.program.model.symbol import SourceType
    from ghidra.program.util import DefaultLanguageService
    from ghidra.util.task import TaskMonitor

    mon = TaskMonitor.DUMMY
    lang = DefaultLanguageService.getLanguageService().getLanguage(LanguageID(d['language']))
    name = d['label'].replace('/', '_')
    prog = ProgramDB(name, lang, lang.getDefaultCompilerSpec(), gp)
    space = prog.getAddressFactory().getDefaultAddressSpace()

    def A(seg, off):
        return space.getAddress(jpype.JInt(seg), jpype.JInt(off))

    stats = {'functions': 0, 'function bodies recomputed': 0, 'functions failed': 0, 'thunks': 0, 'labels': 0}
    failed = []
    tx = prog.startTransaction('import from the analysis database')
    try:
        mem = prog.getMemory()
        code_blocks = []
        for b in d['blocks']:
            start = A(b['lin'] >> 4, b['lin'] & 15)
            if 'bytes' in b:
                data = base64.b64decode(b['bytes'])
                stream = ByteArrayInputStream(jpype.JArray(jpype.JByte)(data))
                blk = mem.createInitializedBlock(b['name'], start, stream, len(data), mon, False)
                blk.setExecute(True)
                code_blocks.append(blk)
            else:
                blk = mem.createUninitializedBlock(b['name'], start, b['size'], False)
            blk.setRead(True)
            blk.setWrite(True)
        if d['ds'] is not None:
            ds = prog.getRegister('DS')
            ctx = prog.getProgramContext()
            for blk in code_blocks:
                ctx.setValue(ds, blk.getStart(), blk.getEnd(), BigInteger.valueOf(d['ds']))
        body_all = AddressSet()
        for f in d['functions']:
            for s, k, n in f['body']:
                body_all.addRange(A(s, k), A(s, k + n - 1))
        # One start at a time: an AddressSet merges adjacent starts into one range (a function right after a 1-byte
        # 'ret' would not be disassembled); then the instructions flow does not reach (jump table targets).
        listing = prog.getListing()
        for f in d['functions']:
            DisassembleCommand(A(f['seg'], f['off']), body_all, True).applyTo(prog, mon)
        for f in d['functions']:
            for o in f['starts']:
                a = A(f['seg'], o)
                if listing.getInstructionAt(a) is None:
                    DisassembleCommand(a, body_all, True).applyTo(prog, mon)
        fm = prog.getFunctionManager()
        for f in d['functions']:
            entry = A(f['seg'], f['off'])
            body = AddressSet()
            for s, k, n in f['body']:
                body.addRange(A(s, k), A(s, k + n - 1))
            src = SourceType.IMPORTED if f['name'] else SourceType.DEFAULT
            if CreateFunctionCmd(f['name'], entry, body, src).applyTo(prog, mon):
                stats['functions'] += 1
            elif CreateFunctionCmd(f['name'], entry, None, src).applyTo(prog, mon):
                stats['functions'] += 1
                stats['function bodies recomputed'] += 1
            elif fm.getFunctionAt(entry) is not None:          # created meanwhile (a body that holds this entry)
                if f['name']:
                    fm.getFunctionAt(entry).setName(f['name'], src)
                stats['functions'] += 1
                stats['function bodies recomputed'] += 1
            else:
                stats['functions failed'] += 1
                failed.append(f['db'])
        for t in d['thunks']:
            target = fm.getFunctionAt(A(*t['target']))
            entry = A(t['seg'], t['off'])
            if target is None or fm.getFunctionAt(entry) is not None:
                continue
            body = AddressSet(entry, A(t['seg'], t['off'] + 4))
            fm.createThunkFunction(None, None, entry, body, target, SourceType.IMPORTED)
            stats['thunks'] += 1
        st = prog.getSymbolTable()
        for lab in d['labels']:
            st.createLabel(A(lab['seg'], lab['off']), lab['name'], SourceType.IMPORTED)
            stats['labels'] += 1
        st.addExternalEntryPoint(A(*d['entry']))
    finally:
        prog.endTransaction(tx, True)
    if analyse:
        gp.analyze(prog)
    root = gp.getRootFolder()
    if root.getFile(name) is not None:
        root.getFile(name).delete()
    gp.saveAs(prog, '/', name, True)
    gp.close(prog)
    if failed:
        print('%s: no function at %s' % (name, ', '.join(failed[:10])), flush=True)
    return name, stats


def export(gp):
    from ghidra.program.model.symbol import SourceType, SymbolType
    out = []
    for f in gp.getRootFolder().getFiles():
        prog = gp.openProgram('/', f.getName(), True)
        try:
            it = prog.getSymbolTable().getAllSymbols(True)
            while it.hasNext():
                s = it.next()
                if s.getSource() != SourceType.USER_DEFINED or s.isExternal():
                    continue
                t = s.getSymbolType()
                if t not in (SymbolType.FUNCTION, SymbolType.LABEL):
                    continue
                a = s.getAddress()
                out.append({'program': f.getName(), 'lin': int(a.getOffset()), 'seg': int(a.getSegment()),
                            'off': int(a.getSegmentOffset()), 'kind': 'func' if t == SymbolType.FUNCTION else 'data',
                            'name': str(s.getName())})
        finally:
            gp.close(prog)
    return out


def decompile(gp, pname, lo=None, hi=None):
    from ghidra.app.decompiler import DecompInterface, DecompileOptions
    from ghidra.util.task import TaskMonitor
    prog = gp.openProgram('/', pname, True)
    out = []
    try:
        di = DecompInterface()
        di.setOptions(DecompileOptions())
        di.openProgram(prog)
        it = prog.getFunctionManager().getFunctions(True)
        while it.hasNext():
            f = it.next()
            a = f.getEntryPoint()
            lin = int(a.getOffset())
            if lo is not None and not lo <= lin < hi:
                continue
            r = di.decompileFunction(f, 60, TaskMonitor.DUMMY)
            c = r.getDecompiledFunction().getC() if r and r.decompileCompleted() else '/* %s */' % (
                r.getErrorMessage() if r else 'no result')
            out.append({'lin': lin, 'seg': int(a.getSegment()), 'off': int(a.getSegmentOffset()),
                        'name': str(f.getName()), 'c': str(c)})
        di.dispose()
    finally:
        gp.close(prog)
    return out


def main(argv):
    cmd, pdir, pname = argv[0], argv[1], argv[2]
    start()
    gp = project(pdir, pname)
    try:
        if cmd == 'import':
            for path in [x for x in argv[3:] if not x.startswith('--')]:
                with open(path, encoding='utf-8') as fh:
                    d = json.load(fh)
                name, stats = build(gp, d, '--analyse' in argv)
                print('%s: %s' % (name, ', '.join('%s %d' % kv for kv in stats.items())), flush=True)
        elif cmd == 'decompile':
            lo, hi = (int(argv[5], 0), int(argv[6], 0)) if len(argv) > 6 else (None, None)
            out = decompile(gp, argv[3], lo, hi)
            with open(argv[4], 'w', encoding='utf-8') as fh:
                json.dump(out, fh)
            print('%s: %d functions decompiled' % (argv[3], len(out)))
        elif cmd == 'export':
            out = export(gp)
            with open(argv[3], 'w', encoding='utf-8') as fh:
                json.dump(out, fh)
            print('%d user-defined names' % len(out))
    finally:
        gp.close()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
