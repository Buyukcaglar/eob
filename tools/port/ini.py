# SPDX-License-Identifier: GPL-3.0-or-later
"""eob.ini, the one executable's settings (docs/9b-phase7.md section 4.3), read and written as
src/frontend/settings.c does: [section] lines, key=value lines, '#' or ';' comments; sections and keys keep their
order. The keys before the first section belong to section ''."""
import os


def load(path):
    doc = {}
    if not os.path.exists(path):
        return doc
    sec = ''
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line or line[0] in '#;':
                continue
            if line.startswith('[') and line.endswith(']'):
                sec = line[1:-1].strip().lower()
                doc.setdefault(sec, {})
            elif '=' in line:
                k, v = line.split('=', 1)
                doc.setdefault(sec, {})[k.strip().lower()] = v.strip()
    return doc


def save(path, doc):
    lines = []
    for sec, kv in doc.items():
        if sec:
            lines.append('[%s]' % sec)
        lines += ['%s=%s' % (k, v) for k, v in kv.items()]
        lines.append('')
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines))
