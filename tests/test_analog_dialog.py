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
    profile.remembered.return_value = False
    profile.can_restore.return_value = False
    profile.apply.return_value = 1
    window = AnalogDialog(profile, str(tmp_path), lambda text: text)
    yield window
    window.reject()


def test_single_and_all(dialog):
    assert len(dialog.keys) == 53
    dialog.keys['W'].click()
    dialog.release.setValue(2)
    dialog.remember.setChecked(True)
    dialog.apply.click()
    dialog.profile.apply.assert_called_once_with(['W'], press=None, release=2.0, remember=True)
    dialog.all_keys.click()
    dialog.apply.click()
    assert len(dialog.profile.apply.call_args.args[0]) == 53


def test_mode_args(dialog):
    for i, name in enumerate(['stick', 'drive', 'rapid']):
        dialog.mode.setCurrentIndex(i)
        assert dialog.arguments()[0] == name
    dialog.controls.setText('W,W,S,D')
    with pytest.raises(ValueError):
        dialog.arguments()


def test_invalid_and_rollback(dialog):
    dialog.release.setValue(2.0)
    dialog.profile.apply.side_effect = ValueError('bad input')
    dialog.apply.click()
    assert 'bad input' in dialog.status.text()
    dialog.profile.can_restore.return_value = True
    dialog.keys['A'].click()
    dialog.restore.click()
    dialog.profile.restore.assert_called_once_with(['A'])


def test_live_depth(dialog):
    dialog.render_depth({31: 255, 18: 134})
    assert dialog.meters['A'].value() == 255 and dialog.meters['W'].value() == 134
    dialog.render_depth({})
    assert dialog.meters['W'].value() == 0


def test_end_of_mode_reapplies_typing_settings(dialog):
    dialog.busy(True)
    assert not dialog.tabs.isTabEnabled(0)
    dialog.finished_mode(0, None)
    dialog.profile.reapply_session.assert_called_once()
    assert dialog.tabs.isTabEnabled(0) and dialog.start.isEnabled()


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
