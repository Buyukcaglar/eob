# SPDX-License-Identifier: GPL-3.0-or-later
"""Integration checks for the optional oblique automap, using recorded native replay inputs.

Usage: python -I tools/inspect/automap_oblique_ui.py [--out DIR] [--plain] [CASE...]
       python -I tools/inspect/automap_oblique_ui.py --capture-plain

Build the unified host first with tools/port/build.py eob. EOB3's vmrun builds on demand.
Requires tools/inspect/check.py outputs, as automap_ui.py does. Game files are read from
the configured work copies; save overlays, preferences, screenshots and reports stay in build/.

Checks behavior rather than blessing new screenshot hashes: four distinct orientations,
inverse/full-turn and style round trips, consistent cell picking/notes, high contrast, panel,
zoom/pan, export, unchanged party fields, and preferences loaded by a second EOB2 process.
--plain also compares the existing plain-map scripts with previously captured, golden-verified
screenshots, excluding only the 14-pixel header/footer whose control hints intentionally change.
Shots after the old script's zoom/pan operations are listed separately when their camera layout
changes; the corrected camera no longer recentres itself at fitted scale. Untouched map views,
panels, sidecars and state must still match, and plain exports must ignore the current camera.
No committed golden hashes are rewritten.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import automap_ui

CASES = ('eob1-camp', 'eob2-combat', 'eob3-camp')
REFERENCE = ROOT / 'build' / 'inspect' / 'automap_plain_reference'
DEFAULT_OUT = ROOT / 'build' / 'inspect' / 'automap_oblique_ui'
# These named SCRIPT/DEBUG views inherit zoom/pan. The old script never resets the camera;
# its per-level views also follow those operations. "closed" still calls am_draw after Escape,
# so it retains that camera too; only the side panel has an independent layout.
CAMERA_LAYOUT_SHOTS = frozenset(('zoom', 'pan', 'browse_next', 'browse_prev', 'reveal', 'small',
                                 'dbg_panel', 'dbg_teleport', 'closed'))


def within_build(path):
    path = Path(path).resolve()
    if not path.is_relative_to((ROOT / 'build').resolve()) or path == (ROOT / 'build').resolve():
        raise ValueError('test output must be a dedicated directory below the repository build/')
    return path


def capture_plain():
    """Keep only original screenshots whose complete bytes match the committed golden record."""
    golden = automap_ui.load_golden()
    old = ROOT / 'build' / 'inspect' / 'automap_ui'
    copied = 0
    for key, expected in golden.items():
        case, name = key.split('/', 1)
        if name.startswith('sidecar/') or name.endswith('.txt'):
            continue
        source = old / case / 'shots' / (name + '.png')
        if source.is_file() and automap_ui.sha1(source) == expected:
            target = REFERENCE / case / (name + '.png')
            target.parent.mkdir(parents=True, exist_ok=True)
            if not target.exists() or automap_ui.sha1(target) != expected:
                shutil.copyfile(source, target)
            copied += 1
    return copied


def png_pixels(path):
    """Decode the renderer's 8-bit RGB PNGs without a Pillow dependency."""
    data = Path(path).read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n':
        raise AssertionError('not a PNG: %s' % path)
    p, packed, width, height = 8, bytearray(), 0, 0
    while p + 12 <= len(data):
        n, kind = struct.unpack_from('>I4s', data, p)
        body = data[p + 8:p + 8 + n]
        if kind == b'IHDR':
            width, height, bits, color, comp, filt, interlace = struct.unpack('>IIBBBBB', body)
            if (bits, color, comp, filt, interlace) != (8, 2, 0, 0, 0):
                raise AssertionError('unexpected PNG format: %s' % path)
        elif kind == b'IDAT':
            packed.extend(body)
        p += 12 + n
        if kind == b'IEND':
            break
    raw = zlib.decompress(packed)
    stride = width * 3
    if len(raw) != height * (stride + 1):
        raise AssertionError('truncated PNG pixels: %s' % path)
    rows, prior, pos = [], bytearray(stride), 0
    for _ in range(height):
        filt = raw[pos]
        row = bytearray(raw[pos + 1:pos + stride + 1])
        pos += stride + 1
        if filt == 0:
            rows.append(bytes(row))
            prior = row
            continue
        for i in range(stride):
            a, b, c = (row[i - 3] if i >= 3 else 0), prior[i], (prior[i - 3] if i >= 3 else 0)
            if filt == 1:
                row[i] = (row[i] + a) & 255
            elif filt == 2:
                row[i] = (row[i] + b) & 255
            elif filt == 3:
                row[i] = (row[i] + ((a + b) // 2)) & 255
            elif filt == 4:
                value = a + b - c
                distances = (abs(value - a), abs(value - b), abs(value - c))
                predictor = (a, b, c)[distances.index(min(distances))]
                row[i] = (row[i] + predictor) & 255
            elif filt != 0:
                raise AssertionError('unsupported PNG filter')
        rows.append(bytes(row))
        prior = row
    return width, height, rows


def image_hash(path, margin=14):
    width, height, rows = png_pixels(path)
    body = b''.join(rows[margin:height - margin] if margin else rows)
    return width, height, hashlib.sha256(body).hexdigest()


def map_state(path):
    result = {'notes': []}
    for line in Path(path).read_text(encoding='utf-8').splitlines():
        key, _, tail = line.partition(' ')
        if key == 'note':
            x, y, text = tail.split(' ', 2)
            result['notes'].append((int(x), int(y), text))
        elif key == 'style':
            result[key] = tail
        else:
            result[key] = tuple(int(v) for v in tail.split())
    return result


def script_for(case):
    out = ['size 800 600', 'key tab', 'reveal 1', 'mouse -1 -1',
           'state logic_before', 'shot plain_before', 'export plain_export_before_zoom', 'mapstate initial', 'key t',
           'shot oblique_clean', 'mapstate orientation0', 'mouse party', 'mapstate pick0',
           'key a', 'type Rotation marker', 'key enter', 'mapstate note0', 'mouse -1 -1', 'shot rotation0']
    for r in range(1, 4):
        out += ['key e', 'mapstate orientation%d' % r, 'mouse party', 'mapstate pick%d' % r,
                'mouse -1 -1', 'shot rotation%d' % r]
    out += ['key e', 'mapstate full_turn', 'shot full_turn', 'key q', 'mapstate inverse_left',
            'shot inverse_left', 'key e', 'mouse party', 'key a']
    out += ['key backspace'] * len('Rotation marker')
    out += ['key enter', 'mapstate note_removed', 'mouse -1 -1', 'key t', 'shot plain_after',
            'mapstate plain_after', 'key q', 'key e', 'mapstate plain_rotation_keys',
            'key t', 'shot normal_before_contrast', 'key f1', 'shot help_open', 'key esc', 'shot help_closed',
            'key e', 'mapstate help_rotation', 'key q', 'contrast 1', 'shot high_contrast', 'contrast 0',
            'shot normal_after_contrast', 'size 160 400', 'panel oblique_panel', 'key t',
            'panel plain_panel', 'key t', 'size 320 200', 'shot small', 'size 800 600',
            'shot before_zoom', 'key pgup', 'key pgup', 'key pgup', 'shot zoom', 'mouse party',
            'mapstate zoom_pick', 'key left', 'key up', 'shot pan', 'key home', 'shot recenter',
            'mouse party', 'mapstate recenter_pick', 'mouse -1 -1', 'export oblique_export',
            'key t', 'export plain_export', 'state logic_after', 'key t', 'key e', 'key e',
            'mapstate preferences_saved', 'key esc']
    return '\n'.join(out) + '\n'


def run_case(case, out, script, preferences=None):
    out = within_build(out)
    if out.exists():
        shutil.rmtree(out)
    shots = out / 'shots'
    shots.mkdir(parents=True)
    if preferences is not None:
        (out / 'automap').mkdir(exist_ok=True)
        (out / 'automap' / 'view.cfg').write_bytes(preferences)
    script_path = out / 'script.txt'
    script_path.write_text(script, encoding='utf-8', newline='\n')
    base = Path(automap_ui.CHECK) / case
    args = ['--automap-dir', str(out), '--automap-script', str(script_path), '--automap-shots', str(shots)]
    if case.startswith('eob3'):
        import vm
        native_root = out / 'root'
        shutil.copytree(Path(vm.RES).parent / 'SAVEGAME', native_root / 'SAVEGAME')
        if (base / 'seeds').is_dir():
            shutil.copytree(base / 'seeds', native_root, dirs_exist_ok=True)
        schedule = base / 'vmsched.txt'
        cmd = [vm.build(), vm.RES, 'start', '--sched', str(schedule), '--trace', str(out / 'vmtrace.txt'),
               '--root', str(native_root)]
        if (base / 'helpers.txt').exists():
            cmd += ['--helpers', str(base / 'helpers.txt')]
    else:
        import run
        import replay
        r = replay.load(str(ROOT / 'tests' / 'replays' / (case + '.txt')))
        cmd = run.host_command(r, str(out / 'native'))
        schedule = base / 'oracle' / (case + '.sched')
        cmd += ['--schedule', str(schedule), '--digests', str(out / 'native.digests'), '--stride', '1']
    if not schedule.exists():
        raise AssertionError('missing recorded inputs: %s; run tools/inspect/check.py %s first' % (schedule, case))
    result = subprocess.run(cmd + args, cwd=ROOT, capture_output=True, text=True, timeout=300)
    (out / 'stdout.txt').write_text(result.stdout, encoding='utf-8')
    (out / 'stderr.txt').write_text(result.stderr, encoding='utf-8')
    if result.returncode or 'automap script' in result.stderr:
        raise AssertionError('%s exited %d: %s' % (case, result.returncode, result.stderr[-700:]))
    expected = [line.split()[1] + ('.png' if line.split()[0] in ('shot', 'panel', 'export') else '.txt')
                for line in script.splitlines() if line.split()[:1] in
                (['shot'], ['panel'], ['export'], ['state'], ['mapstate'])]
    missing = [name for name in expected if not (shots / name).is_file()]
    if missing:
        raise AssertionError('missing script outputs: %s' % ', '.join(missing))
    return shots


def check_case(case, out):
    shots = run_case(case, out, script_for(case))
    state = lambda name: map_state(shots / (name + '.txt'))
    image = lambda name, margin=14: image_hash(shots / (name + '.png'), margin)
    initial = state('initial')
    assert initial['style'] == 'plain', initial
    party = initial['party'][:2]
    for rotation in range(4):
        s = state('orientation%d' % rotation)
        assert s['style'] == 'oblique' and s['rotation'] == (rotation,), s
        s = state('pick%d' % rotation)
        assert s['hover'] == party, ('rotation pick', rotation, party, s)
    assert state('note0')['notes'] == [(*party, 'Rotation marker')], state('note0')
    assert not state('note_removed')['notes'], state('note_removed')
    assert len({image('rotation%d' % r) for r in range(4)}) == 4, 'orientations should differ'
    assert image('rotation0') == image('full_turn'), 'four clockwise turns did not return identical map pixels'
    assert image('rotation3') == image('inverse_left'), 'counter-clockwise turn does not reverse clockwise'
    assert state('full_turn')['rotation'] == (0,) and state('inverse_left')['rotation'] == (3,)
    assert image('plain_before') == image('plain_after'), 'plain/oblique/plain changed map pixels'
    assert state('plain_after')['style'] == 'plain' and state('plain_rotation_keys')['rotation'] == (0,)
    assert image('normal_before_contrast') != image('help_open'), 'F1 did not show help'
    assert image('normal_before_contrast') == image('help_closed'), 'Escape did not dismiss help cleanly'
    assert state('help_rotation')['rotation'] == (1,), 'Escape from help closed the map instead'
    assert image('normal_before_contrast') != image('high_contrast'), 'high contrast had no effect'
    assert image('normal_before_contrast') == image('normal_after_contrast'), 'contrast round trip changed pixels'
    assert image('oblique_panel', 0) != image('plain_panel', 0), 'panel did not follow selected style'
    assert image('before_zoom') != image('zoom'), 'zoom had no effect'
    assert image('zoom') != image('pan'), 'pan had no effect'
    for name in ('zoom_pick', 'recenter_pick'):
        assert state(name)['hover'] == party, (name, state(name), party)
    assert (shots / 'logic_before.txt').read_bytes() == (shots / 'logic_after.txt').read_bytes(), 'UI changed party fields'
    for name in ('plain_export', 'oblique_export'):
        w, h, rows = png_pixels(shots / (name + '.png'))
        assert w > 32 and h > 32 and len(set(b''.join(rows))) > 8, ('empty export', name)
    assert image('plain_export_before_zoom', 0) == image('plain_export', 0), 'plain export changed with zoom/pan'
    result = {'case': case, 'party': party, 'checks': 'rotation, picking, notes, styles, help, contrast, panel, zoom/pan, export, party fields',
              'screenshots': len(list(shots.glob('*.png')))}
    if case == 'eob2-combat':
        preferences = (Path(out) / 'automap' / 'view.cfg').read_bytes()
        rerun = run_case(case, Path(out).parent / (case + '-preferences'),
                         'size 800 600\nkey tab\nmapstate loaded\nshot loaded\nkey t\nmapstate toggled\nkey esc\n',
                         preferences=preferences)
        loaded = map_state(rerun / 'loaded.txt')
        assert loaded['style'] == 'oblique' and loaded['rotation'] == (2,), loaded
        assert map_state(rerun / 'toggled.txt')['style'] == 'plain'
        result['preferences'] = 'new process restored oblique rotation 2; plain remained selectable'
    return result


def check_plain(case, out):
    reference = REFERENCE / case
    expected = {name.split('/', 1)[1]: digest for name, digest in automap_ui.load_golden().items()
                if name.startswith(case + '/')}
    if not reference.is_dir():
        raise AssertionError('no golden-verified plain reference for %s; capture original output first' % case)
    out = within_build(out)
    got = automap_ui.run_case(case, str(out))
    camera_layout_shots = set(CAMERA_LAYOUT_SHOTS)
    if case in automap_ui.ALL_LEVELS:
        camera_layout_shots.update(line.split()[1] for line in automap_ui.levels_script(case[:4]).splitlines()
                                   if line.startswith('shot '))
    checked, layout_changes = 0, []
    for name, path in got.items():
        if name.startswith('sidecar/') or name.endswith('.txt'):
            assert automap_ui.sha1(path) == expected.get(name), ('plain sidecar/state changed', name)
        else:
            old = reference / (name + '.png')
            assert old.is_file() and automap_ui.sha1(old) == expected.get(name), ('missing valid reference', old)
            old_image = image_hash(old, 0 if name == 'panel' else 14)
            new_image = image_hash(path, 0 if name == 'panel' else 14)
            assert old_image[:2] == new_image[:2], ('plain screenshot dimensions changed', case, name)
            if old_image == new_image:
                checked += 1
            elif name in camera_layout_shots:
                layout_changes.append(name)
            else:
                raise AssertionError(('plain map body changed outside zoom/pan views', case, name))
    return {'case': case, 'plain_map_bodies': checked,
            'intentional_camera_layout_changes': layout_changes,
            'camera_layout_reason': 'Zoom follows the rendered scale and preserves the anchor; fitted scale no longer recentres.'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    parser.add_argument('--capture-plain', action='store_true')
    parser.add_argument('--plain', action='store_true')
    parser.add_argument('cases', nargs='*', choices=CASES)
    args = parser.parse_args(argv)
    captured = capture_plain()
    if args.capture_plain:
        print('golden-verified plain reference screenshots available:', captured)
        return 0
    out = within_build(args.out)
    report = {'plain_reference_count': captured, 'results': [], 'failures': []}
    for case in args.cases or CASES:
        try:
            report['results'].append(check_case(case, out / case))
            if args.plain:
                report['results'].append(check_plain(case, out / (case + '-plain')))
            print(case + ': PASS', flush=True)
        except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            report['failures'].append({'case': case, 'error': str(error)})
            print(case + ': FAIL: ' + str(error), flush=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print('report:', out / 'report.json')
    return int(bool(report['failures']))


if __name__ == '__main__':
    raise SystemExit(main())
