# SPDX-License-Identifier: GPL-3.0-or-later
"""The one executable's front end (docs/9b-phase7.md): the detection table, eob.ini, `eob --detect` (U2), the
shared Westwood core's map (data/ww_functions.tsv)."""
import os, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.normpath(os.path.join(HERE, '..', '..'))
sys.path[:0] = [os.path.join(ROOT, 'tools', 'frontend'), os.path.join(ROOT, 'tools', 'port'),
                os.path.join(ROOT, 'tools', 'dec')]
import gen_hashes  # noqa: E402
import ini  # noqa: E402
import wwmap  # noqa: E402

EXE = os.path.join(ROOT, 'build', 'port', 'bin', 'eob' + ('.exe' if os.name == 'nt' else ''))
WORK = os.path.join(ROOT, 'build', 'work')
EXTRACTED = os.path.join(ROOT, '_extracted')


class Table(unittest.TestCase):
    def test_hashes_inc_up_to_date(self):
        path = gen_hashes.OUT
        with open(path, encoding='utf-8', newline='') as f:
            self.assertEqual(f.read(), gen_hashes.generate(), 'run tools/frontend/gen_hashes.py')

    def test_required(self):
        self.assertTrue(gen_hashes.required('EYE.RES'))
        self.assertTrue(gen_hashes.required('CHARGEN/ITEM.DAT'))
        self.assertFalse(gen_hashes.required('START.EXE'))
        self.assertFalse(gen_hashes.required('EOBDATA.SAV'))
        self.assertFalse(gen_hashes.required('CHARGEN/EOSPREFS.DAT'))


class SharedCore(unittest.TestCase):
    def test_ww_functions_up_to_date(self):
        with open(wwmap.OUT, encoding='utf-8', newline='') as f:
            self.assertEqual(f.read(), wwmap.generate()[0], 'run tools/dec/wwmap.py')


class Ini(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, 'eob.ini')
            doc = {'launcher': {'last': 'eob2'}, 'eob1': {'game': 'C:\\Games\\EOB', 'sound': 'off'}}
            ini.save(p, doc)
            self.assertEqual(ini.load(p), doc)


@unittest.skipUnless(os.path.exists(EXE), 'build/port/bin/eob not built')
class Detect(unittest.TestCase):
    def detect(self, d):
        r = subprocess.run([EXE, '--detect', d], capture_output=True, text=True)
        return r.stdout.strip()

    def check(self, sub, game, playable, words=()):
        d = os.path.join(*sub)
        if not os.path.isdir(d):
            self.skipTest('%s not there' % d)
        out = self.detect(d)
        self.assertIn(': %s ' % game, out)
        self.assertIn('playable' if playable else 'not supported', out)
        for w in words:
            self.assertIn(w, out)

    def test_working_copies(self):
        self.check((WORK, 'eob1-1.7-cd'), 'eob1', True, ('1.7 (CD)',))
        self.check((WORK, 'eob2-1.1-gog-en'), 'eob2', True, ('1.1 (GOG, English)',))
        self.check((WORK, 'eob3-gog'), 'eob3', True, ('GOG',))

    def test_unsupported_versions(self):
        self.check((EXTRACTED, 'eob2', 'floppy_1.0'), 'eob2', False, ('only version 1.1',))
        self.check((EXTRACTED, 'eob2', 'gog', 'de-DE'), 'eob2', False, ('translations',))
        self.check((EXTRACTED, 'eob2', 'gog', 'es-ES'), 'eob2', False, ('translations',))
        self.check((EXTRACTED, 'eob1', 'unofficial_patch_1.9.2', 'EotBv192'), 'eob1', False, ('Unofficial Patch',))

    def test_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIn('no known game', self.detect(d))



class HostPhase8(unittest.TestCase):
    """docs/9c-phase8.md E3, E4, E7 without a window: tests/host/test_phase8.c over eob.ini's rows, the player's keys,
    the scaling and filters (SDL's software renderer) and the flash limit."""

    def test_phase8(self):
        import shutil
        import native
        c, l = native.sdl_flags()
        out = os.path.join(ROOT, 'build', 'host-tests')
        exe = os.path.join(out, 'test_phase8' + ('.exe' if native.WIN else ''))
        os.makedirs(out, exist_ok=True)
        srcs = [os.path.join(ROOT, *p) for p in (('tests', 'host', 'test_phase8.c'), ('src', 'frontend', 'settings.c'),
                ('src', 'frontend', 'games.c'), ('src', 'platform', 'host', 'present.c'),
                ('src', 'platform', 'host', 'keymap.c'))]
        native.compile_exe(srcs, exe, c + ['-I', os.path.join(ROOT, 'src', 'frontend'),
                                           '-I', os.path.join(ROOT, 'src', 'platform', 'host'), '-Wall'] + l)
        native.sdl_runtime(out)
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([exe, d], capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn('FAIL', r.stdout)


if __name__ == '__main__':
    unittest.main()


@unittest.skipIf(os.name == 'nt', 'Windows keeps eob.ini beside the executable')
@unittest.skipIf(hasattr(os, 'geteuid') and os.geteuid() == 0, 'root can write everywhere')
class UserFolder(unittest.TestCase):
    """docs/9d-phase10.md section 4.3 (X6): eob.ini beside the executable while its folder can be written, else in
    the user's folder (src/frontend/settings.c data_directory)."""

    def run_launcher(self, prog, home, d):
        import shutil
        os.makedirs(prog)
        os.makedirs(home)
        for f in ('eob', 'libSDL3.so.0'):
            if os.path.exists(os.path.join(os.path.dirname(EXE), f)):
                shutil.copy2(os.path.join(os.path.dirname(EXE), f), prog)
        script = os.path.join(d, 'script.txt')
        with open(script, 'w', newline='\n') as f:
            f.write('key 2\nkey down\nkey enter\nshot settings\n')      # Settings: a setting changed, so saved
        env = {k: v for k, v in os.environ.items() if k != 'XDG_DATA_HOME'}
        env['HOME'] = home
        return script, env

    def test_read_only_folder(self):
        with tempfile.TemporaryDirectory() as d:
            prog, home = os.path.join(d, 'prog'), os.path.join(d, 'home')
            script, env = self.run_launcher(prog, home, d)
            os.chmod(prog, 0o555)
            try:
                r = subprocess.run([os.path.join(prog, 'eob'), '--launcher-script', script, '--launcher-shots',
                                    os.path.join(d, 'shots')], capture_output=True, text=True, env=env, timeout=120)
            finally:
                os.chmod(prog, 0o755)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            user = os.path.join(home, 'Library', 'Application Support', 'EOB64') if sys.platform == 'darwin' \
                else os.path.join(home, '.local', 'share', 'EOB64')
            self.assertTrue(os.path.exists(os.path.join(user, 'eob.ini')), r.stdout + r.stderr)
            self.assertFalse(os.path.exists(os.path.join(prog, 'eob.ini')))

    def test_writable_folder(self):
        with tempfile.TemporaryDirectory() as d:
            prog, home = os.path.join(d, 'prog'), os.path.join(d, 'home')
            script, env = self.run_launcher(prog, home, d)
            r = subprocess.run([os.path.join(prog, 'eob'), '--launcher-script', script, '--launcher-shots',
                                os.path.join(d, 'shots')], capture_output=True, text=True, env=env, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue(os.path.exists(os.path.join(prog, 'eob.ini')), r.stdout + r.stderr)
            self.assertEqual(os.listdir(home), [])
