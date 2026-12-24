# SPDX-License-Identifier: GPL-3.0-or-later
import os
from unittest.mock import Mock

import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtWidgets import QApplication
from polychromatic.controller.analog import AnalogDialog, supported


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


def test_device_filter():
    device = Mock(vid='1532', pid='0266')
    device._rdevice.has.return_value = True
    assert supported(device)
    device.pid = '026C'
    assert not supported(device)
    device.pid = '0266'
    device._rdevice.has.return_value = False
    assert not supported(device)
    assert not supported(None)


@pytest.fixture
def dialog(app, tmp_path):
    profile = Mock()
    profile.read.return_value = (2.678, 2.414)
    positions = dict(zip("WASDIJKL", [18, 31, 32, 33, 24, 37, 38, 39]))
    profile.info.return_value = dict(remembered=[], restorable=[], keys=list(positions), positions=positions)
    profile.status.return_value = dict(active=False, error='')
    profile.start.return_value = 'session-1'
    profile.rules.return_value = {}
    profile.stop.return_value = True
    profile.apply.return_value = 1
    window = AnalogDialog(profile, str(tmp_path), lambda text: text)
    yield window
    window.reject()


def test_single_and_all(dialog):
    assert set(dialog.keys) == set("WASDIJKL")
    dialog.keys['W'].click()
    dialog.release.setValue(2)
    dialog.remember.setChecked(True)
    dialog.apply.click()
    dialog.profile.apply.assert_called_once_with(['W'], press=None, release=2.0, remember=True)
    dialog.all_keys.click()
    dialog.apply.click()
    assert len(dialog.profile.apply.call_args.args[0]) == 8


def test_mode_args(dialog):
    for i, name in enumerate(['stick', 'drive', 'rapid']):
        dialog.mode.setCurrentIndex(i)
        assert dialog.options()['mode'] == name
    dialog.controls.setText('W,W,S,D')
    with pytest.raises(ValueError):
        dialog.options()


def test_invalid_and_rollback(dialog):
    dialog.release.setValue(2.0)
    dialog.profile.apply.side_effect = ValueError('bad input')
    dialog.apply.click()
    assert 'bad input' in dialog.status.text()
    dialog.profile.info.return_value['restorable'] = ['A']
    dialog.keys['A'].click()
    dialog.restore.click()
    dialog.profile.restore.assert_called_once_with(['A'])


def running(dialog, token='session-1'):
    return dict(active=True, mode='stick', session=token, error='', remaining=38,
                options=dialog.options(), depths={'W': 134, 'A': 255},
                stats={'presses': 31, 'fast_pairs': 2, 'peak': 255, 'noise': 3, 'reports': 800})


def test_live_depth_and_range(dialog):
    dialog.profile.status.return_value = running(dialog)
    dialog.show()
    dialog.poll()
    assert dialog.monitor.meters['A'].value() == 255 and dialog.monitor.meters['W'].value() == 134
    assert '31' in dialog.monitor.summary.text()
    dialog.monitor.reset.click()
    dialog.poll()
    dialog.profile.status.return_value['depths'] = {}
    dialog.poll()
    assert dialog.monitor.meters['W'].value() == 0
    assert dialog.monitor.ranges['W'] == (0, 134)
    dialog.profile.apply.assert_not_called()


def test_start_stop_owned_by_daemon(dialog):
    active = running(dialog)
    dialog.show()
    dialog.profile.status.return_value = active
    dialog.start.click()
    dialog.profile.start.assert_called_once_with(active['options'])
    assert not dialog.tabs.isTabEnabled(0)
    dialog.reject()
    assert not dialog.timer.isActive()
    dialog.profile.stop.assert_not_called()
    dialog.show()
    dialog.profile.status.return_value = {'active': False, 'error': ''}
    dialog.stop.click()
    dialog.profile.stop.assert_called_once_with('session-1')
    assert dialog.tabs.isTabEnabled(0) and dialog.start.isEnabled()
    dialog.profile.reapply_session.assert_not_called()


def test_external_mode_and_stale_stop(dialog):
    dialog.show()
    external = running(dialog, 'foreign')
    external['options'].update(mode='drive', controls=['I', 'J', 'K', 'L'])
    external['mode'] = 'drive'
    dialog.profile.status.return_value = external
    dialog.poll()
    assert dialog.mode.currentData() == 'drive' and dialog.controls.text() == 'I,J,K,L'
    dialog.profile.stop.return_value = False
    dialog.stop.click()
    dialog.profile.stop.assert_called_once_with('foreign')
    assert dialog.stop.isEnabled()
    dialog.profile.status.side_effect = RuntimeError('unplugged')
    dialog.poll()
    assert 'unplugged' in dialog.status.text() and not dialog.start.isEnabled()
    dialog.profile.status.side_effect = None
    dialog.profile.status.return_value = dict(active=False, error='')
    dialog.poll()
    assert dialog.start.isEnabled() and dialog.mode.currentData() == 'stick'


def test_rules_explicit_only(dialog):
    dialog.show()
    rules = dialog.rules
    dialog.profile.set_rules.assert_not_called()
    rules.name.setText('game.exe')
    rules.save.click()
    expected = {'game.exe': dialog.options()}
    dialog.profile.set_rules.assert_called_once_with(expected)
    dialog.profile.rules.return_value = expected
    rules.refresh()
    rules.select.setCurrentIndex(rules.select.findData('game.exe'))
    dialog.mode.setCurrentIndex(1)
    rules.load.click()
    assert dialog.mode.currentData() == 'stick'
    rules.remove.click()
    dialog.profile.set_rules.assert_called_with({})
    dialog.profile.start.assert_not_called()


def test_hidden_pause_and_error(dialog):
    dialog.show()
    assert dialog.timer.isActive()
    dialog.hide()
    assert not dialog.timer.isActive()
    dialog.profile.start.side_effect = RuntimeError('busy')
    dialog.start_mode()
    assert 'busy' in dialog.status.text()


def test_mode_switch_keeps_edits(dialog):
    dialog.seconds.setValue(90)
    dialog.mode.setCurrentIndex(1)
    dialog.seconds.setValue(180)
    dialog.mode.setCurrentIndex(0)
    assert dialog.seconds.value() == 90


def test_readable_colours():
    from polychromatic.controller.analog import COLOURS

    def brightness(value):
        parts = [int(value[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        return sum(weight * (c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4)
                   for weight, c in zip((.2126, .7152, .0722), parts))

    for theme in COLOURS.values():
        for fg, bg in [('text', 'surface'), ('text', 'panel'), ('text', 'field'),
                       ('muted', 'field'), ('muted', 'panel'), ('active', 'accent'),
                       ('text', 'fill'), ('muted', 'surface')]:
            a, b = sorted([brightness(theme[fg]), brightness(theme[bg])])
            assert (b + .05) / (a + .05) >= 4.5, (fg, bg)


def test_external_session_preserves_all_drafts(dialog):
    dialog.mode.setCurrentIndex(1)
    dialog.seconds.setValue(300)
    dialog.mode.setCurrentIndex(0)
    external = running(dialog)
    external['options'].update(mode='drive', seconds=900)
    dialog.profile.status.return_value = external
    dialog.show()
    assert dialog.seconds.value() == 900
    dialog.profile.status.return_value = dict(active=False)
    dialog.poll()
    dialog.mode.setCurrentIndex(1)
    assert dialog.seconds.value() == 300


def test_offline_blocks_writes_until_recovered(dialog):
    dialog.profile.status.side_effect = RuntimeError('disconnected')
    dialog.show()
    assert not dialog.typing.isEnabled() and not dialog.rules.isEnabled()
    dialog.profile.status.side_effect = None
    dialog.poll()
    assert dialog.typing.isEnabled() and dialog.rules.isEnabled()


def test_rules_reject_concurrent_change(dialog):
    rules = dialog.rules
    rules.name.setText('game.exe')
    dialog.profile.rules.return_value = {'game.exe': dialog.options()}
    rules.save.click()
    dialog.profile.set_rules.assert_not_called()
    assert 'changed' in rules.message.text()


def test_no_stale_bars_when_editing_keys(dialog):
    dialog.controls.setText('W,W,S,D')
    dialog.mode.setCurrentIndex(1)
    dialog.mode.setCurrentIndex(0)
    dialog.mode.setCurrentIndex(1)
    assert dialog.monitor.bars.count() == 4


def test_reopen_during_session_never_queries_thresholds(dialog, tmp_path):
    profile = dialog.profile
    profile.status.return_value = running(dialog)
    profile.read.reset_mock()
    window = AnalogDialog(profile, str(tmp_path), lambda text: text)
    window.show()
    assert window.stop.isEnabled()
    profile.read.assert_not_called()
    window.reject()


def test_last_summary_remains_visible_without_live_depth(dialog):
    dialog.profile.status.return_value = running(dialog)
    dialog.show()
    dialog.profile.status.return_value = dict(active=False)
    dialog.poll()
    assert dialog.monitor.meters['A'].value() == 0
    assert '31' in dialog.monitor.summary.text()
    assert '800' in dialog.monitor.summary.text()
    assert not dialog.monitor.reset.isEnabled()


@pytest.fixture
def modern(dialog, tmp_path):
    profile = dialog.profile
    profile.info.return_value['features'] = ['calibration', 'curves', 'statistics', 'latency', 'signals']
    window = AnalogDialog(profile, str(tmp_path), lambda text: text)
    window.show()
    yield window
    window.reject()


def test_subscription_teardown_reconnect_and_no_polling(modern, app):
    api = modern.profile
    api.subscribe.assert_called_once()
    callback = api.subscribe.call_args.args[0]
    assert not modern.timer.isActive()
    api.status.reset_mock()
    callback(running(modern))
    app.processEvents()
    api.status.assert_not_called()
    assert modern.session and not modern.timer.isActive()
    callback(None)
    app.processEvents()
    assert modern.timer.isActive() and modern.offline
    api.subscribe.return_value.assert_called_once()
    modern.poll()
    assert not modern.timer.isActive() and api.subscribe.call_count == 2
    callback(running(modern))
    app.processEvents()
    assert not modern.session
    modern.hide()
    assert api.subscribe.return_value.call_count == 2
    assert not modern.timer.isActive()


def test_subscription_unavailable_falls_back_to_polling(dialog, tmp_path):
    dialog.profile.info.return_value['features'] = ['signals']
    dialog.profile.subscribe.side_effect = RuntimeError('unavailable')
    window = AnalogDialog(dialog.profile, str(tmp_path), lambda text: text)
    window.show()
    assert window.timer.isActive() and not window.offline
    window.reject()


def test_statistics_opt_in_and_curve_drafts(modern):
    assert not modern.options()['statistics']
    assert modern.options()['curve'] == 'linear'
    modern.curve.setCurrentIndex(modern.curve.findData('soft'))
    modern.statistics.click()
    assert modern.options()['statistics'] and modern.options()['curve'] == 'soft'
    modern.mode.setCurrentIndex(1)
    assert modern.options()['curve'] == 'linear'
    modern.mode.setCurrentIndex(0)
    assert modern.options()['curve'] == 'soft'
    modern.mode.setCurrentIndex(2)
    assert modern.curve.isHidden()
    modern.load_rule(dict(mode='stick', controls=list('WASD')))
    assert not modern.options()['statistics'] and modern.options()['curve'] == 'linear'


def test_latency_and_no_disabled_counts(modern):
    state = running(modern)
    state['latency'] = dict(samples=8, mean_us=22, max_us=144)
    modern.profile.status.return_value = state
    modern.poll()
    assert '144' in modern.monitor.summary.text()
    assert 'Pairs' not in modern.monitor.summary.text()
    assert not modern.statistics.isEnabled() and not modern.curve.isEnabled()


def measuring(dialog, quality='collecting'):
    data = dict(key='W', cycles=8, required=8, quality=quality, press=None, release=None)
    if quality == 'ready':
        data.update(press=2.70, release=2.10)
    return dict(active=True, ready=True, session='measure', options=dict(
        mode='rapid', calibrate='W', rapid_keys=['W'], seconds=45), calibration=data)


def test_calibration_explicit_review_then_apply(modern):
    modern.keys['W'].click()
    modern.calibrate.click()
    page = modern.calibration
    assert modern.tabs.currentWidget() == page and page.key.currentData() == 'W'
    api = modern.profile
    api.start.return_value = 'measure'
    api.status.return_value = measuring(modern)
    page.start.click()
    options = api.start.call_args.args[0]
    assert options['calibrate'] == 'W' and options['rapid_keys'] == ['W']
    assert not options.get('statistics') and options['mode'] == 'rapid'
    assert not page.review.isEnabled()
    api.status.return_value = measuring(modern, 'unstable')
    modern.poll()
    assert not page.review.isEnabled()
    api.status.return_value = measuring(modern, 'ready')
    modern.poll()
    assert page.review.isEnabled()
    api.status.return_value = dict(active=False)
    page.review.click()
    api.stop.assert_called_once_with('measure')
    api.apply.assert_not_called()
    assert modern.tabs.currentWidget() == modern.typing
    assert modern.target == ['W'] and not modern.keep.isChecked()
    modern.apply.click()
    api.apply.assert_called_once_with(['W'], press=2.70, release=2.10, remember=False)


def test_calibration_does_not_overwrite_replacement_session(modern):
    api = modern.profile
    api.status.return_value = measuring(modern, 'ready')
    modern.poll()
    api.status.return_value = running(modern, 'replacement')
    api.stop.return_value = False
    modern.calibration.review.click()
    assert modern.session == 'replacement' and not modern.tabs.isTabEnabled(0)
    api.apply.assert_not_called()
    modern.reject()
    api.stop.assert_called_once_with('measure')


def test_closing_ends_calibration_only(modern):
    modern.profile.status.return_value = measuring(modern)
    modern.poll()
    modern.reject()
    modern.profile.stop.assert_called_once_with('measure')


def test_previous_daemon_has_no_new_options(dialog):
    assert 'curve' not in dialog.options() and 'statistics' not in dialog.options()
    assert dialog.tabs.count() == 3


def test_replacement_does_not_open_diagnostics(modern):
    modern.diagnostics.start = Mock()
    modern.profile.status.return_value = measuring(modern)
    modern.poll()
    modern.profile.status.return_value = running(modern, 'replacement')
    modern.poll()
    modern.diagnostics.start.assert_not_called()


def test_expiry_delivers_final_calibration_reading(modern):
    active = measuring(modern)
    modern.profile.status.return_value = active
    modern.poll()
    active.update(active=False, calibration=measuring(modern, 'ready')['calibration'])
    modern.poll()
    assert modern.calibration.review.isEnabled()
    modern.calibration.review.click()
    modern.profile.apply.assert_not_called()
    modern.profile.stop.assert_not_called()


def test_subscription_recovers_after_daemon_restart(modern):
    api = modern.profile
    api.subscribe.call_args.args[0](None)
    api.subscribe.side_effect = RuntimeError('Not present')
    api.status.side_effect = RuntimeError('Not present')
    modern.poll()
    assert modern.offline and modern.timer.isActive()
    api.subscribe.side_effect = api.status.side_effect = None
    modern.poll()
    assert not modern.timer.isActive()
    assert not modern.offline


def test_status_is_allocated_the_dialog_width(modern, app):
    modern.profile.status.return_value = running(modern)
    modern.poll()
    app.processEvents()
    assert modern.status.width() > modern.width() * .65
