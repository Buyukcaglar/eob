# SPDX-License-Identifier: GPL-3.0-or-later
"""Exit criteria X2-X4 (docs/9d-phase10.md), N7 (docs/98-phase4.md) and Q8 (docs/99-phase5.md): the native build and
its checks on Linux, in the pinned Debian VM.

Usage: python -I tools/vm/port_vm.py [--ref REV] [--mem MB] [--cpus N] [--timeout S] [--keep] [--arch arm64]
                                     [--steps A,B] [--skip A,B] [--dev] [replay names...]
  Boots the pinned Debian cloud image (tools/toolchain.lock, `debian-cloud`) under the pinned QEMU, headless, with a
  throwaway copy-on-write disk in build/vm-port/ (as tools/vm/e2_vm.py). cloud-init installs clang, Python and
  Unicorn from Debian and PyPI, fetches the repository at REV (`git archive`; default: the working tree's files as
  they are, the tracked ones and new ones git does not ignore) and the records bundle from the host (tools/port/bundle.py: the games' working
  copies, the rebuilt executables whose MZ headers the native build reads, the oracle's records of this machine's
  checks, the host's external sources), and runs tools/port/hostcheck.py there: the build with Debian's clang and
  libsdl3-dev, the residue table, the unit tests, every replay of suite `port` (or the named ones) and EOB3's CHGEN
  against the oracle's schedules and digests, the AESOP VM's and the cut-scene player's checks, the inspector's
  views, the automap's models and scripted UI, the launcher's scripted UI and Phase 8's checks (--steps and --skip
  as hostcheck's). The oracle is deterministic across systems (E2, tools/vm/e2_vm.py), so its records from this
  machine stand for a run in the VM; run the suites on the host first.
  --arch arm64: the programs are built for ARM64 Linux (clang --target=aarch64-linux-gnu, Debian's arm64 libraries)
  and run by qemu-user in the same VM (X4); the steps that only run the host's tools are the same.
  --dev: the VM stays up with an ssh server (root, the key build/vm-port/id, port 2222 on 127.0.0.1) and the
  repository and bundle unpacked in /opt/eob; nothing is run. `ssh -p 2222 -i build/vm-port/id root@127.0.0.1`;
  `poweroff` there ends it.
  Output: build/vm-port/serial.log (whole console), build/vm-port/result.txt, and the Linux package the package
  step wrote (build/package/EOB64-*-Linux-*.tar.gz and .sha256). Exit status 0 when everything passed.
  The game copies stay inside build/vm-port/ and the VM disk; nothing leaves the host.
"""
import functools, os, shutil, socketserver, subprocess, sys, tarfile, threading, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [HERE, os.path.join(ROOT, 'tools', 'port'), os.path.join(ROOT, 'tools', 'oracle'),
                os.path.join(ROOT, 'tests')]
import e2_vm  # noqa: E402
import bundle  # noqa: E402

VM = os.path.join(ROOT, 'build', 'vm-port')
PORT = 8124
SSH_PORT = 2222
PACKAGES = ['python3-venv', 'curl', 'clang', 'lld', 'make', 'pkgconf', 'cmake', 'ninja-build',
            # what SDL3's own build wants for a desktop (tools/port/sdl_build.py; Debian 13's libsdl3 is 3.2)
            'libx11-dev', 'libxext-dev', 'libxrandr-dev', 'libxcursor-dev', 'libxfixes-dev', 'libxi-dev', 'libxss-dev',
            'libxtst-dev', 'libxkbcommon-dev', 'libwayland-dev', 'wayland-protocols', 'libdecor-0-dev', 'libegl-dev',
            'libgl-dev', 'libgles-dev', 'libdrm-dev', 'libgbm-dev', 'libasound2-dev', 'libpulse-dev',
            'libpipewire-0.3-dev', 'libdbus-1-dev', 'libudev-dev', 'libibus-1.0-dev', 'liburing-dev']
# --arch arm64: Debian's cross tool chain with its arm64 C library (/usr/aarch64-linux-gnu, which qemu-user is told
# to load the programs' libraries from), qemu-user with binfmt so that the arm64 programs start like any other
ARM64_PACKAGES = ['gcc-aarch64-linux-gnu', 'libc6-dev-arm64-cross', 'qemu-user', 'qemu-user-binfmt']
ARM64_ENV = 'EOB_TARGET=aarch64-linux-gnu QEMU_LD_PREFIX=/usr/aarch64-linux-gnu EOB_SDL_CONSOLE=1'

USER_DATA = '''#cloud-config
hostname: eob-port
disable_root: false
%(ssh)s
package_update: true
packages: [%(packages)s]
write_files:
  - path: /opt/setup.sh
    permissions: '0755'
    content: |
      #!/bin/sh
      set -x
      H=http://10.0.2.2:%(port)d
      mkdir -p /opt/eob && cd /opt/eob
      curl -sSf $H/repo.tar | tar x
      curl -sSf $H/host.tar | tar x
      python3 -m venv /opt/venv && /opt/venv/bin/pip install -q unicorn==%(unicorn)s
      useradd -m eob && chown -R eob /opt/eob /opt/venv      # the checks run as a user, not as root
  - path: /opt/port.sh
    permissions: '0755'
    content: |
      #!/bin/sh
      set -x
      H=http://10.0.2.2:%(port)d
      cd /opt/eob
      runuser -u eob -- env %(env)s /opt/venv/bin/python -I tools/port/hostcheck.py -j %(cpus)d %(args)s
      curl -sS -X PUT --data-binary @build/hostcheck/result.txt $H/result.txt
      for f in build/package/EOB64-*-Linux-*.tar.gz*; do [ -f "$f" ] && curl -sS -T "$f" $H/; done
runcmd:
  - [sh, -c, "%(run)s"]
'''


class Handler(e2_vm.Handler):
    def do_PUT(self):
        # result.txt, and the Linux packages (engine and SDL only, no game files) into build/package/
        name = os.path.basename(self.path)
        if name.startswith('EOB64-') and '-Linux-' in name and name.endswith(('.tar.gz', '.tar.gz.sha256')):
            out = os.path.join(ROOT, 'build', 'package')
            os.makedirs(out, exist_ok=True)
            out = os.path.join(out, name)
        else:
            out = os.path.join(VM, 'result.txt')
        n = int(self.headers.get('Content-Length', 0))
        with open(out, 'wb') as f:
            f.write(self.rfile.read(n))
        self.send_response(200)
        self.end_headers()


def repo_tar(out, ref):
    """the repository's files: at a revision (git archive), or the working tree's (tracked, and new ones git does not
    ignore) as they are"""
    if ref:
        with open(out, 'wb') as f:
            subprocess.run(['git', '-C', ROOT, 'archive', '--format=tar', ref], stdout=f, check=True)
        return
    names = subprocess.run(['git', '-C', ROOT, 'ls-files', '-c', '-o', '--exclude-standard', '-z'],
                           capture_output=True, check=True).stdout.decode('utf-8').split('\0')
    with tarfile.open(out, 'w') as t:
        for n in sorted(set(names)):
            if n and os.path.isfile(os.path.join(ROOT, n)):
                t.add(os.path.join(ROOT, n), arcname=n)


def main(argv):
    flags = {a for a in argv if a in ('--keep', '--dev')}
    rest = [a for a in argv if a not in flags]
    o, names, it = {}, [], iter(rest)
    for a in it:
        if a.startswith('--'):
            o[a] = next(it)
        else:
            names.append(a)
    keep, dev, arm = '--keep' in flags, '--dev' in flags, o.get('--arch') == 'arm64'
    ref = o.get('--ref')
    cpus, mem, limit = int(o.get('--cpus', '4')), int(o.get('--mem', '6144')), int(o.get('--timeout', '14400'))
    shutil.rmtree(VM, ignore_errors=True)
    www = os.path.join(VM, 'www')
    os.makedirs(os.path.join(www, 'ci'))
    repo_tar(os.path.join(www, 'repo.tar'), ref)
    replays = bundle.write(os.path.join(www, 'host.tar'), names)
    ssh = ''
    if dev:
        key = os.path.join(VM, 'id')
        subprocess.run(['ssh-keygen', '-q', '-t', 'ed25519', '-N', '', '-C', 'eob-port-vm', '-f', key], check=True)
        ssh = 'users:\n  - name: root\n    ssh_authorized_keys:\n      - %s' % open(key + '.pub').read().strip()
    args = ' '.join(['--%s %s' % (k, o['--' + k]) for k in ('steps', 'skip') if '--' + k in o] + names)
    # the scripts write to files: a getty opening the serial line would end a program that writes to it
    run = '/opt/setup.sh > /opt/setup.log 2>&1; cat /opt/setup.log > /dev/ttyS0'
    if not dev:
        run += '; /opt/port.sh > /opt/port.log 2>&1; cat /opt/port.log > /dev/ttyS0; poweroff'
    with open(os.path.join(www, 'ci', 'user-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write(USER_DATA % dict(
            port=PORT, unicorn=e2_vm.UNICORN, cpus=cpus, args=args, ssh=ssh, run=run,
            packages=', '.join(PACKAGES + (ARM64_PACKAGES if arm else [])),
            env=ARM64_ENV if arm else ''))
    with open(os.path.join(www, 'ci', 'meta-data'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('instance-id: eob-port-%d\nlocal-hostname: eob-port\n' % int(time.time()))
    disk = os.path.join(VM, 'disk.qcow2')
    subprocess.run([os.path.join(e2_vm.QEMU, 'qemu-img.exe'), 'create', '-q', '-f', 'qcow2', '-F', 'qcow2', '-b',
                    e2_vm.BASE, disk, '24G'], check=True)
    srv = socketserver.ThreadingTCPServer(('127.0.0.1', PORT), functools.partial(Handler, directory=www))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    qemu = os.path.join(e2_vm.QEMU, 'qemu-system-x86_64.exe')
    serial = os.path.join(VM, 'serial.log')
    nic = 'user,model=virtio-net-pci' + (',hostfwd=tcp:127.0.0.1:%d-:22' % SSH_PORT if dev else '')
    cmd = [qemu, *e2_vm.accel(qemu), '-m', str(mem), '-smp', str(cpus), '-display', 'none', '-monitor', 'none',
           '-serial', 'file:' + serial, '-drive', 'file=%s,if=virtio,format=qcow2' % disk, '-nic', nic,
           '-smbios', 'type=1,serial=ds=nocloud;s=http://10.0.2.2:%d/ci/' % PORT]
    t0 = time.time()
    print('booting %s (%s), %d CPUs, %d MB%s; %d replays; console: %s' % (
        os.path.basename(e2_vm.BASE), ref or 'the working tree', cpus, mem, ', arm64 programs' if arm else '', len(replays), serial),
        flush=True)
    if dev:
        print('ssh -p %d -i %s root@127.0.0.1 (ready when the console shows setup.sh done)' % (
            SSH_PORT, os.path.join(VM, 'id')), flush=True)
        limit = None
    try:
        rc = subprocess.run(cmd, timeout=limit).returncode
    except subprocess.TimeoutExpired:
        rc = 'timeout'
    srv.shutdown()
    print('VM stopped (%s) after %.0f s' % (rc, time.time() - t0))
    if dev:
        return 0
    res = os.path.join(VM, 'result.txt')
    if not os.path.exists(res):
        print('no result; see %s' % serial)
        return 1
    text = open(res, encoding='utf-8', errors='replace').read()
    print(text)
    if not keep:
        os.remove(disk)
        shutil.rmtree(www)
    return 0 if 'HOSTCHECK PASSED' in text else 1


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
