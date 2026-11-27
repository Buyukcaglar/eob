# SPDX-License-Identifier: GPL-3.0-or-later
"""Exit criterion E2 on a second machine (docs/91-phase0.md): run the replay tests in a headless Debian VM.

Usage: python -I tools/vm/e2_vm.py [--ref REV] [--mem MB] [--cpus N] [--timeout S] [--keep]
  Boots the pinned Debian cloud image (tools/toolchain.lock, `debian-cloud`) under the pinned QEMU, headless, with a
  throwaway copy-on-write disk in build/vm/. cloud-init (NoCloud over HTTP, announced through SMBIOS) installs
  Python and Unicorn 2.1.4 from Debian and PyPI, fetches the repository at REV (default HEAD, via `git archive`) and
  copies of the game installations configured in tests/local.cfg (eob1, eob2) from a web server on the host's
  loopback interface, runs `tests/run.py --no-unit` plus the tool unit tests, prints the result on the serial console
  and powers off. The committed golden hashes are the reference, so a PASS means a different OS, Python and Unicorn
  build reproduce this machine's hash streams byte for byte.
  Output: build/vm/serial.log (whole console), build/vm/result.txt (the test output). Exit status 0 when every replay
  passed. The game copies stay inside build/vm/ and the VM disk; nothing leaves the host.
  WHPX acceleration is used when Windows offers it, otherwise TCG (much slower).
"""
import functools, http.server, io, os, shutil, socketserver, subprocess, sys, tarfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [os.path.join(ROOT, 'tests')]
import localcfg  # noqa: E402

EXT = os.path.join(ROOT, 'tools', 'external')
QEMU = os.path.join(EXT, 'qemu-20260811')
BASE = os.path.join(EXT, '_downloads', 'debian-13-genericcloud-amd64.qcow2')
VM = os.path.join(ROOT, 'build', 'vm')
PORT = 8123
UNICORN = '2.1.4'

USER_DATA = '''#cloud-config
hostname: eob-e2
package_update: true
packages: [python3-venv, curl]
write_files:
  - path: /opt/e2.sh
    permissions: '0755'
    content: |
      #!/bin/sh
      set -x
      H=http://10.0.2.2:%(port)d
      mkdir -p /opt/eob/_games && cd /opt/eob
      curl -sSf $H/repo.tar | tar x
      curl -sSf $H/games.tar | tar x -C _games
      python3 -m venv /opt/venv && /opt/venv/bin/pip install -q unicorn==%(unicorn)s
      printf '[paths]\\neob1 = _games/eob1\\neob2 = _games/eob2\\nwork = build/work\\n' > tests/local.cfg
      {
        echo "host: $(uname -srm); $(/opt/venv/bin/python -V); unicorn $(/opt/venv/bin/python -c 'import unicorn; print(unicorn.__version__)')"
        /opt/venv/bin/python -I tests/run.py --no-unit -j %(cpus)d; echo "E2-RESULT rc=$?"
        /opt/venv/bin/python -I -m unittest discover -s tests/unit -p test_oracle_tools.py 2>&1; echo "UNIT-RESULT rc=$?"
      } > /opt/result.txt 2>&1
      curl -sS -X PUT --data-binary @/opt/result.txt $H/result.txt
      cat /opt/result.txt
runcmd:
  - [sh, -c, "/opt/e2.sh > /dev/ttyS0 2>&1; poweroff"]
'''


class Handler(http.server.SimpleHTTPRequestHandler):
    def do_PUT(self):                                   # the guest uploads its result here
        n = int(self.headers.get('Content-Length', 0))
        with open(os.path.join(VM, 'result.txt'), 'wb') as f:
            f.write(self.rfile.read(n))
        self.send_response(200)
        self.end_headers()

    def log_message(self, *args):
        pass


def payload(www, ref):
    with open(os.path.join(www, 'repo.tar'), 'wb') as f:
        subprocess.run(['git', '-C', ROOT, 'archive', '--format=tar', ref], stdout=f, check=True)
    with tarfile.open(os.path.join(www, 'games.tar'), 'w') as t:
        for game in ('eob1', 'eob2'):
            src = localcfg.path(game)
            if not src or not os.path.isdir(src):
                raise SystemExit('no installation configured for %s (tests/local.cfg)' % game)
            t.add(src, arcname=game)


def accel(qemu):
    out = subprocess.run([qemu, '-accel', 'help'], capture_output=True, text=True).stdout
    return ['-accel', 'whpx,kernel-irqchip=off', '-accel', 'tcg'] if 'whpx' in out else ['-accel', 'tcg']


def main(argv):
    rest = [a for a in argv if a != '--keep']
    o = dict(zip(rest[::2], rest[1::2]))
    ref = o.get('--ref', 'HEAD')
    cpus, mem, limit = int(o.get('--cpus', '4')), int(o.get('--mem', '4096')), int(o.get('--timeout', '5400'))
    shutil.rmtree(VM, ignore_errors=True)
    www = os.path.join(VM, 'www')
    os.makedirs(os.path.join(www, 'ci'))
    payload(www, ref)
    with open(os.path.join(www, 'ci', 'user-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(USER_DATA % dict(port=PORT, unicorn=UNICORN, cpus=cpus))
    with open(os.path.join(www, 'ci', 'meta-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('instance-id: eob-e2-%d\nlocal-hostname: eob-e2\n' % int(time.time()))
    disk = os.path.join(VM, 'disk.qcow2')
    subprocess.run([os.path.join(QEMU, 'qemu-img.exe'), 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b', BASE,
                    disk, '12G'], check=True)
    srv = socketserver.ThreadingTCPServer(('127.0.0.1', PORT), functools.partial(Handler, directory=www))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    qemu = os.path.join(QEMU, 'qemu-system-x86_64.exe')
    serial = os.path.join(VM, 'serial.log')
    cmd = [qemu, *accel(qemu), '-m', str(mem), '-smp', str(cpus), '-display', 'none', '-monitor', 'none',
           '-serial', 'file:' + serial, '-drive', 'file=%s,if=virtio,format=qcow2' % disk,
           '-nic', 'user,model=virtio-net-pci',
           '-smbios', 'type=1,serial=ds=nocloud;s=http://10.0.2.2:%d/ci/' % PORT]
    t0 = time.time()
    print('booting %s (%s), %d CPUs, %d MB; console: %s' % (os.path.basename(BASE), ref, cpus, mem, serial), flush=True)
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
    if '--keep' not in argv:
        os.remove(disk)
        shutil.rmtree(www)
    return 0 if 'E2-RESULT rc=0' in text and 'UNIT-RESULT rc=0' in text else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
