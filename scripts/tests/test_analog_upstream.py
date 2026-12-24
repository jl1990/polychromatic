# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the upstream check offline, without user credentials or a network."""
import os
from pathlib import Path
import re
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "check-analog-upstream.sh"


@pytest.fixture
def check(tmp_path):
    base = re.search(r"^baseline=([0-9a-f]{40})$", SCRIPT.read_text(), re.M)[1]

    def run(reply, exit_code=0, *args):
        (tmp_path / 'reply').write_text(reply)
        git = tmp_path / 'git'
        git.write_text("""#!/bin/sh
set -eu
test -z "${GITHUB_TOKEN:-}"
test "$GIT_HTTP_USER_AGENT" = agent-client
test "$GIT_TERMINAL_PROMPT" = 0
test "$*" = "ls-remote --exit-code --refs https://github.com/polychromatic/polychromatic.git refs/heads/master"
cat "$(dirname "$0")/reply"
exit %d
""" % exit_code)
        git.chmod(0o700)
        return subprocess.run([SCRIPT, *args], cwd=tmp_path, text=True, capture_output=True,
                              env=dict(os.environ, GITHUB_TOKEN='test-only',
                                       PATH=str(tmp_path) + os.pathsep + os.environ['PATH']))

    return base, run


def test_up_to_date(check):
    base, run = check
    result = run(f"{base}\trefs/heads/master\n")
    assert result.returncode == 0
    assert 'up to date' in result.stdout
    assert '/compare/' not in result.stdout


def test_changed(check):
    base, run = check
    tip = 'a' * 40
    result = run(f"{tip}\trefs/heads/master\n")
    assert result.returncode == 0
    assert f'https://github.com/polychromatic/polychromatic/compare/{base}...{tip}' in result.stdout


@pytest.mark.parametrize('reply,code', [
    ('', 0), ('untrusted text', 0), ('b' * 40 + '\trefs/heads/other', 0),
    ('b' * 40 + '\trefs/heads/master\nuntrusted text', 0),
    ('b' * 40 + '\trefs/heads/master', 128),
])
def test_bad_upstream_response(check, reply, code):
    _, run = check
    result = run(reply, code)
    assert result.returncode != 0
    assert 'untrusted text' not in result.stdout
    assert 'up to date' not in result.stdout


def test_machine_output_only_for_new_revision(check):
    base, run = check
    assert run(f"{base}\trefs/heads/master\n", 0, '--url').stdout == ''
    tip = 'f' * 40
    url = run(f"{tip}\trefs/heads/master\n", 0, '--url').stdout.strip()
    assert url.startswith('https://github.com/') and url.endswith(f'/compare/{base}...{tip}')
