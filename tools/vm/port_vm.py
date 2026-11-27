# SPDX-License-Identifier: GPL-3.0-or-later
"""Exit criteria N7 (docs/98-phase4.md) and Q8 (docs/99-phase5.md): the native build and suite `port` on Linux, in
the pinned Debian VM.

Usage: python -I tools/vm/port_vm.py [--ref REV] [--mem MB] [--cpus N] [--timeout S] [--keep] [replay names...]
  Boots the pinned Debian cloud image (tools/toolchain.lock, `debian-cloud`) under the pinned QEMU, headless, with a
  throwaway copy-on-write disk in build/vm-port/ (as tools/vm/e2_vm.py). cloud-init installs clang, Python and
  Unicorn from Debian and PyPI, fetches the repository at REV (default HEAD, via `git archive`), and from the host:
  the working copies of the two games (build/work/), the rebuilt executables whose MZ headers the native build reads
  (build/asm/<game>/<program>/*.EXE, byte-identical to the originals), and the oracle's records of this machine's
  check (build/port/check/<replay>/oracle/: the schedule, the digests, the overlay's files). In the VM it builds the
  native programs with Debian's clang (tools/port/build.py: the SDL3 host with Debian's libsdl3-dev and the host's
  Nuked-OPL3), checks the residue table (tools/port/status.py --check), runs the unit tests of tools/port, and checks every replay of suite `port` (or the
  named ones) with tools/port/check.py --reuse: the native Linux build against the oracle's schedule and digests.
  EOB3 (Q8): with its working copy, CHGEN's schedule check (eob3-chgen, as above), the AESOP VM's check of every AESOP
  replay (tools/aesop/check.py --suite --reuse on the oracle's records of build/tests/port-aesop/) and the cut-scene
  player's (tools/aesop/cine_check.py --suite --reuse, build/tests/port-cine/); run both suites on the host first.
  The oracle is deterministic across systems (E2, tools/vm/e2_vm.py), so its records from this machine stand for a
  run in the VM; run tools/port/check.py on the host first.
  Output: build/vm-port/serial.log (whole console), build/vm-port/result.txt. Exit status 0 when everything passed.
  The game copies stay inside build/vm-port/ and the VM disk; nothing leaves the host.
"""
import functools, http.server, io, os, shutil, socketserver, subprocess, sys, tarfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'port'), os.path.join(ROOT, 'tools', 'oracle'),
                os.path.join(ROOT, 'tests')]
import e2_vm  # noqa: E402
import native  # noqa: E402
import oracle  # noqa: E402
import replay as rp  # noqa: E402

VM = os.path.join(ROOT, 'build', 'vm-port')
PORT = 8124
WORK = ('eob1-1.7-cd', 'eob2-1.1-gog-en', 'eob3-gog')
PROGRAMS = ('eob1/start', 'eob1/intro', 'eob1/eob', 'eob2/start', 'eob3/chgen')
EXTRA_PORT = ('eob3-chgen',)            # schedule checks beyond tools/port/check.py's suite (WP11's CHGEN)
# the oracle's records the EOB3 checks reuse (tools/aesop/check.py, cine_check.py): per replay directory
AESOP_FILES = ('vmtrace.txt', 'vmsched.txt', 'helpers.txt', 'overlay', 'seeds', 'helpers')
CINE_FILES = ('cine.txt',)

USER_DATA = '''#cloud-config
hostname: eob-port
package_update: true
packages: [python3-venv, curl, clang, lld, make, pkgconf, libsdl3-dev]
write_files:
  - path: /opt/port.sh
    permissions: '0755'
    content: |
      #!/bin/sh
      set -x
      H=http://10.0.2.2:%(port)d
      mkdir -p /opt/eob && cd /opt/eob
      curl -sSf $H/repo.tar | tar x
      curl -sSf $H/host.tar | tar x
      python3 -m venv /opt/venv && /opt/venv/bin/pip install -q unicorn==%(unicorn)s
      P=/opt/venv/bin/python
      {
        echo "host: $(uname -srm); $($P -V); $(clang --version | head -1)"
        $P -I tools/port/build.py; echo "BUILD-RESULT rc=$?"
        $P -I tools/port/status.py --check; echo "STATUS-RESULT rc=$?"
        $P -I -m unittest discover -s tests/unit -p test_port.py 2>&1; echo "UNIT-RESULT rc=$?"
        $P -I tools/port/check.py --reuse -j %(cpus)d %(replays)s; echo "PORT-RESULT rc=$?"
        $P -I tools/aesop/check.py --suite --reuse -j %(cpus)d; echo "AESOP-RESULT rc=$?"
        $P -I tools/aesop/cine_check.py --suite --reuse -j %(cpus)d; echo "CINE-RESULT rc=$?"
      } > /opt/result.txt 2>&1
      curl -sS -X PUT --data-binary @/opt/result.txt $H/result.txt
      cat /opt/result.txt
runcmd:
  - [sh, -c, "/opt/port.sh > /dev/ttyS0 2>&1; poweroff"]
'''


class Handler(e2_vm.Handler):
    def do_PUT(self):
        n = int(self.headers.get('Content-Length', 0))
        with open(os.path.join(VM, 'result.txt'), 'wb') as f:
            f.write(self.rfile.read(n))
        self.send_response(200)
        self.end_headers()


def payload(www, ref, replays):
    with open(os.path.join(www, 'repo.tar'), 'wb') as f:
        subprocess.run(['git', '-C', ROOT, 'archive', '--format=tar', ref], stdout=f, check=True)
    with tarfile.open(os.path.join(www, 'host.tar'), 'w') as t:
        for w in WORK:
            src = os.path.join(ROOT, 'build', 'work', w)
            if not os.path.isdir(src):
                raise SystemExit('no working copy %s (run the replays once: tests/run.py)' % src)
            t.add(src, arcname='build/work/' + w)
        for pid in PROGRAMS:
            d = os.path.join(ROOT, 'build', 'asm', *pid.split('/'))
            exes = [n for n in os.listdir(d) if n.upper().endswith('.EXE')] if os.path.isdir(d) else []
            if not exes:
                raise SystemExit('no rebuilt executable in %s (run tools/build/build.py)' % d)
            for n in exes:
                t.add(os.path.join(d, n), arcname='build/asm/%s/%s' % (pid, n))
        opl = os.path.join(ROOT, 'tools', 'external', os.path.basename(native.OPL))   # the SDL host's OPL (LGPL)
        for n in ('opl3.c', 'opl3.h', 'LICENSE'):
            t.add(os.path.join(opl, n), arcname='tools/external/%s/%s' % (os.path.basename(opl), n))
        for name in replays:
            r = rp.load(os.path.join(ROOT, 'tests', 'replays', name + '.txt'))
            for fname, sha in r.seed_ref:   # files named by hash: from the installation, by way of build/seeds/
                oracle.install_file(r.game, fname, sha)
                t.add(os.path.join(ROOT, 'build', 'seeds', sha), arcname='build/seeds/' + sha)
            d = os.path.join(ROOT, 'build', 'port', 'check', name, 'oracle')
            for n in (name + '.sched', name + '.digests'):
                if not os.path.exists(os.path.join(d, n)):
                    raise SystemExit('no oracle record %s (run tools/port/check.py first)' % os.path.join(d, n))
                t.add(os.path.join(d, n), arcname='build/port/check/%s/oracle/%s' % (name, n))
            if os.path.isdir(os.path.join(d, 'overlay')):
                t.add(os.path.join(d, 'overlay'), arcname='build/port/check/%s/oracle/overlay' % name)
        for suite, files in (('port-aesop', AESOP_FILES), ('port-cine', CINE_FILES)):
            base = os.path.join(ROOT, 'build', 'tests', suite)
            for name in sorted(os.listdir(base)) if os.path.isdir(base) else ():
                d = os.path.join(base, name)
                arc = 'build/tests/%s/%s/' % (suite, name)
                if not os.path.exists(os.path.join(d, name + '.hashes')):
                    continue
                t.add(os.path.join(d, name + '.hashes'), arcname=arc + name + '.hashes')
                for n in files:
                    src = os.path.join(d, n)
                    if n == 'helpers.txt' and os.path.exists(src):
                        # the helpers' files by paths in the repository, not this machine's
                        text = ''
                        for line in open(src, encoding='utf-8').read().splitlines():
                            k, rel, path = line.split('\t')
                            text += '%s\t%s\t%s\n' % (k, rel, os.path.relpath(path, ROOT).replace(os.sep, '/'))
                        info = tarfile.TarInfo(arc + n)
                        info.size = len(text.encode())
                        t.addfile(info, io.BytesIO(text.encode()))
                    elif os.path.exists(src):
                        t.add(src, arcname=arc + n)


def main(argv):
    import check
    keep = '--keep' in argv
    rest = [a for a in argv if a != '--keep']
    o, names, it = {}, [], iter(rest)
    for a in it:
        if a.startswith('--'):
            o[a] = next(it)
        else:
            names.append(a)
    ref = o.get('--ref', 'HEAD')
    cpus, mem, limit = int(o.get('--cpus', '4')), int(o.get('--mem', '6144')), int(o.get('--timeout', '7200'))
    replays = names or [os.path.splitext(os.path.basename(p))[0] for p in check.port_replays()] + list(EXTRA_PORT)
    shutil.rmtree(VM, ignore_errors=True)
    www = os.path.join(VM, 'www')
    os.makedirs(os.path.join(www, 'ci'))
    payload(www, ref, replays)
    with open(os.path.join(www, 'ci', 'user-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(USER_DATA % dict(port=PORT, unicorn=e2_vm.UNICORN, cpus=cpus,
                                 replays=' '.join('tests/replays/%s.txt' % n for n in replays)))
    with open(os.path.join(www, 'ci', 'meta-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('instance-id: eob-port-%d\nlocal-hostname: eob-port\n' % int(time.time()))
    disk = os.path.join(VM, 'disk.qcow2')
    subprocess.run([os.path.join(e2_vm.QEMU, 'qemu-img.exe'), 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b',
                    e2_vm.BASE, disk, '16G'], check=True)
    srv = socketserver.ThreadingTCPServer(('127.0.0.1', PORT), functools.partial(Handler, directory=www))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    qemu = os.path.join(e2_vm.QEMU, 'qemu-system-x86_64.exe')
    serial = os.path.join(VM, 'serial.log')
    cmd = [qemu, *e2_vm.accel(qemu), '-m', str(mem), '-smp', str(cpus), '-display', 'none', '-monitor', 'none',
           '-serial', 'file:' + serial, '-drive', 'file=%s,if=virtio,format=qcow2' % disk,
           '-nic', 'user,model=virtio-net-pci',
           '-smbios', 'type=1,serial=ds=nocloud;s=http://10.0.2.2:%d/ci/' % PORT]
    t0 = time.time()
    print('booting %s (%s), %d CPUs, %d MB; %d replays; console: %s' % (os.path.basename(e2_vm.BASE), ref, cpus, mem,
                                                                       len(replays), serial), flush=True)
    try:
        rc = subprocess.run(cmd, timeout=limit).returncode
    except subprocess.TimeoutExpired:
        rc = 'timeout'
    srv.shutdown()
    print('VM stopped (%s) after %.0f s' % (rc, time.time() - t0))
    res = os.path.join(VM, 'result.txt')
    if not os.path.exists(res):
        print('no result; see %s' % serial)
        return 1
    text = open(res, encoding='utf-8', errors='replace').read()
    print(text)
    if not keep:
        os.remove(disk)
        shutil.rmtree(www)
    return 0 if all('%s-RESULT rc=0' % k in text for k in ('BUILD', 'STATUS', 'UNIT', 'PORT', 'AESOP', 'CINE')) else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
