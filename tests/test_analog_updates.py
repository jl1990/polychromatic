# SPDX-License-Identifier: GPL-3.0-or-later
from unittest.mock import Mock
import subprocess

from polychromatic import analog_updates as updates


def test_only_new_base_changes_notify(tmp_path, monkeypatch):
    run = Mock()
    monkeypatch.setattr(updates.subprocess, 'run', run)
    url = 'https://github.com/openrazer/openrazer/compare/' + 'a'*40 + '...' + 'b'*40
    run.side_effect = [Mock(stdout=url), Mock(), Mock(stdout=url), Mock(stdout='')]
    for _ in range(3):
        updates.check('openrazer', tmp_path)
    assert run.call_count == 4
    assert run.call_args_list[0].args[0] == ['/usr/lib/openrazer/check-analog-upstream.sh', '--url']
    assert run.call_args_list[1].args[0][0] == '/usr/bin/notify-send'
    assert url in run.call_args_list[1].args[0][-1]
    assert not list(tmp_path.iterdir())


def test_notification_failure_does_not_hide_next_change(tmp_path, monkeypatch):
    url = 'https://github.com/polychromatic/polychromatic/compare/' + 'a'*40 + '...' + 'c'*40
    run = Mock(side_effect=[Mock(stdout=url), subprocess.TimeoutExpired('notify-send', 4),
                            Mock(stdout=url), Mock()])
    monkeypatch.setattr(updates.subprocess, 'run', run)
    assert not updates.check('polychromatic', tmp_path)
    assert updates.check('polychromatic', tmp_path)
    assert run.call_count == 4


def test_failures_do_not_skip_other_project(tmp_path, monkeypatch):
    run = Mock(side_effect=[FileNotFoundError(), Mock(stdout='')])
    monkeypatch.setattr(updates.subprocess, 'run', run)
    assert updates.main(tmp_path) == 1
    assert run.call_count == 2
