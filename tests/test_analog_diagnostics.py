# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only local checks, including unsupported/partial installations."""
from concurrent.futures import Future
import os
import subprocess
from unittest.mock import patch

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtWidgets import QApplication
from polychromatic.controller import analog_diagnostics as diag


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def sample():
    return dict(hid=True, uinput=True, hardware=True, daemon=True,
                loaded='3.9', installed='3.9',
                packages={name: ('3.9' if 'openrazer' in name else '0.9', True)
                          for name in diag.PACKAGES})


def test_local_checks_are_bounded_and_do_not_return_private_output():
    def run(args, **kw):
        assert kw['timeout'] <= 3 and not kw.get('shell')
        assert kw['stdin'] == subprocess.DEVNULL
        assert kw['stderr'] == subprocess.DEVNULL
        assert args[0].startswith('/usr/')
        if 'openrazer-analog' in args[0]:
            assert args[1:] == ['check']
            out = 'Depth interface: /dev/private readable: False\nuinput writable: True\nHardware mode: False'
        elif 'systemctl' in args[0]:
            assert args[1:] == ['--user', 'is-active', 'openrazer-daemon.service']
            out = 'active'
        elif 'dpkg-query' in args[0]:
            out = ('openrazer-daemon\t3.9\thi \npolychromatic\t0.9\tii \n'
                   'private\t9\thi \nopenrazer-meta\t3.9\trc \ninvalid')
        elif 'modinfo' in args[0]:
            out = '3.9\n'
        else:
            pytest.fail('Unexpected command')
        return subprocess.CompletedProcess(args, 0, stdout=out)

    with patch.object(diag.subprocess, 'run', run), patch.object(diag.Path, 'read_text', return_value='3.8\n'):
        data = diag.collect()
    assert data == dict(hid=False, uinput=True, hardware=False, daemon=True, loaded='3.8', installed='3.9',
                        packages={'openrazer-daemon': ('3.9', True), 'polychromatic': ('0.9', False)})


@pytest.mark.parametrize('error', [OSError('private'), subprocess.TimeoutExpired('private', 2)])
def test_missing_utilities_and_timeout_are_unknown(error):
    with patch.object(diag.subprocess, 'run', side_effect=error), patch.object(diag.Path, 'read_text', side_effect=OSError):
        data = diag.collect()
    assert all(value is None for value in data.values())


def test_widget_lazy_refresh_and_recovery(app):
    panel = diag.AnalogDiagnostics(lambda text: text)
    with patch.object(diag._checks, 'submit', side_effect=lambda fn: Future()) as start:
        start.assert_not_called()
        panel.show()
        assert start.call_count == 1
        panel.refresh.click()
        assert start.call_count == 1
        data = sample()
        data['packages']['polychromatic'] = ('0.9', False)
        data['loaded'] = '3.8'
        data['hardware'] = False
        panel._job.set_result(data)
        panel._timer.timeout.emit()
        assert panel.refresh.isEnabled()
        assert panel.results.topLevelItemCount() >= len(diag.PACKAGES)
        assert panel.results.findItems('Not held', diag.Qt.MatchFlag.MatchContains, 2)
        assert '2' in panel.summary.text()
        panel.refresh.click()
        assert start.call_count == 2
        panel._job.set_result(sample())
        panel._timer.timeout.emit()
        assert panel.summary.text() == 'All checks passed.'
        assert panel.minimumSizeHint().width() <= 798
        assert panel.minimumSizeHint().height() <= 440
    panel.close()


def test_unknown_does_not_count_as_success(app):
    panel = diag.AnalogDiagnostics(lambda text: text)
    panel.display(dict.fromkeys(sample()))
    assert panel.summary.text() != 'All checks passed.'
    panel.close()


def test_mixed_versions_inside_each_family_warn(app):
    panel = diag.AnalogDiagnostics(lambda text: text)
    data = sample()
    data['packages']['python3-openrazer'] = ('3.8', True)
    data['packages']['polychromatic-cli'] = ('0.8', True)
    panel.display(data)
    assert '2' in panel.summary.text()
    assert len(panel.results.findItems('Version mismatch', diag.Qt.MatchFlag.MatchContains, 2)) == 2
    panel.close()


def test_loaded_and_installed_module_may_both_be_stale(app):
    panel = diag.AnalogDiagnostics(lambda text: text)
    data = sample()
    data['loaded'] = data['installed'] = '3.8'
    panel.display(data)
    assert '1' in panel.summary.text()
    panel.close()


def test_closing_during_check_discards_result_and_allows_retry(app):
    panel = diag.AnalogDiagnostics(lambda text: text)
    with patch.object(diag._checks, 'submit', side_effect=lambda fn: Future()) as start:
        panel.show()
        job = panel._job
        assert job.set_running_or_notify_cancel()
        panel.close()
        assert not panel._timer.isActive()
        panel.show()
        assert start.call_count == 2
        retry = panel._job
        job.set_result(sample())
        panel._timer.timeout.emit()
        assert not panel.results.topLevelItemCount()
        assert panel._job is retry
        panel.close()
        assert retry.cancelled()


def test_destroyed_panel_cancels_queued_worker(app):
    from PyQt6.QtCore import QCoreApplication, QEvent
    panel = diag.AnalogDiagnostics(str)
    with patch.object(diag._checks, 'submit', return_value=Future()):
        panel.start()
        job = panel._job
        panel.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        assert job.cancelled()


def test_close_with_running_check_leaves_qt_free_to_shut_down(app):
    from threading import Event
    from PyQt6.QtCore import QThreadPool

    started, release, finished = Event(), Event(), Event()

    def slow_check():
        started.set()
        release.wait(5)
        finished.set()
        return sample()

    panel = diag.AnalogDiagnostics(str)
    pool = QThreadPool.globalInstance()
    baseline = pool.activeThreadCount()
    with patch.object(diag, 'collect', slow_check):
        try:
            panel.show()
            assert started.wait(2)
            panel.close()
            # QApplication destruction waits for every global Qt pool worker.
            assert pool.activeThreadCount() == baseline
        finally:
            release.set()
            assert finished.wait(2)
    app.processEvents()
    assert not panel.results.topLevelItemCount()
