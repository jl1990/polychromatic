# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional local timer. Only the public upstream ref is queried."""
import json
import os
from pathlib import Path
import subprocess

from .analog_files import write_json
from .locales import Locales
from .paths import Paths


def _translator():
    # A background check should never create or rewrite user preferences.
    try:
        lang = json.loads(Path(Paths().preferences).read_text())['controller']['language']
    except (OSError, KeyError, TypeError, ValueError):
        lang = ''
    return Locales(lang if isinstance(lang, str) else '').init()


def check(project, cache):
    path = cache / (project + '.json')
    try:
        result = subprocess.run(['/usr/lib/' + project + '/check-analog-upstream.sh', '--url'],
                                check=True, timeout=40, capture_output=True, text=True)
        url = result.stdout.strip()
        if not url:
            path.unlink(missing_ok=True)
            print(project, 'up to date')
            return True
        print(project, url)
        if path.is_file() and path.read_text().strip() == json.dumps(url):
            return True
        _ = _translator()
        subprocess.run(['/usr/bin/notify-send', '--app-name=Polychromatic',
                        _('Upstream changes for {0}').format(project),
                        _('Review changes before updating. Nothing was installed.') + '\n' + url],
                       check=True, timeout=5)
        cache.mkdir(mode=0o700, parents=True, exist_ok=True)
        write_json(path, url)
        return True
    except (OSError, UnicodeError, subprocess.SubprocessError):
        print(project, 'check or notification unavailable')
        return False


def main(cache=None):
    if cache is None:
        cache = Path(os.environ.get('XDG_CACHE_HOME') or Path.home() / '.cache') / 'polychromatic' / 'upstream'
    results = [check(project, cache) for project in ('openrazer', 'polychromatic')]
    return int(not all(results))


if __name__ == '__main__':
    raise SystemExit(main())
