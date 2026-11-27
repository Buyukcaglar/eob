# SPDX-License-Identifier: GPL-3.0-or-later
"""Locate the user's game installations: tests/local.cfg ([paths]) with EOB_<KEY> environment overrides."""
import configparser, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CFG = os.path.join(ROOT, 'tests', 'local.cfg')


def path(key, default=None):
    """Absolute path for a [paths] key (references, eob1, eob2, work), or default when not configured."""
    val = os.environ.get('EOB_' + key.upper())
    if val is None and os.path.exists(CFG):
        cp = configparser.ConfigParser(inline_comment_prefixes=('#',))
        cp.read(CFG, encoding='utf-8')
        val = cp.get('paths', key, fallback=None)
    if val is None:
        return default
    return val if os.path.isabs(val) else os.path.join(ROOT, val)
