# SPDX-License-Identifier: GPL-3.0-or-later
"""Private atomic profile writes and portable application rules."""
import json
import os
from pathlib import Path
import stat
import tempfile


_MAX_BYTES = 256 * 1024


def write_json(path, data):
    """Replace the file atomically, retaining only owner access."""
    path = Path(path)
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, delete=False, encoding='utf-8') as tmp:
        try:
            json.dump(data, tmp, sort_keys=True, indent=2, allow_nan=False, ensure_ascii=False)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def _unique_pairs(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def _portable(mapping):
    # Consent to counting key presses is local and never travels with a rule.
    return {name: dict(options, statistics=False) for name, options in mapping.items()}


def write_rules(path, rules):
    write_json(path, {'version': 1, 'rules': _portable(rules)})


def read_rules(path, validate):
    """Bound untrusted input before parsing. Use OpenRazer for option validation."""
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
    with os.fdopen(fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError
        data = stream.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise ValueError
    try:
        doc = json.loads(data.decode('utf-8'), object_pairs_hook=_unique_pairs)
    except RecursionError as exc:
        raise ValueError from exc
    if (not isinstance(doc, dict) or doc.keys() != {'version', 'rules'}
            or type(doc['version']) is not int or doc['version'] != 1
            or not isinstance(doc['rules'], dict) or not doc['rules']):
        raise ValueError
    if any(not isinstance(rule, dict) or 'calibrate' in rule for rule in doc['rules'].values()):
        raise ValueError
    return _portable(validate(doc['rules']))
