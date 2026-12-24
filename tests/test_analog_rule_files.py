# SPDX-License-Identifier: GPL-3.0-or-later
"""Portable rule files never modify settings without explicit confirmation."""
import json
import os
from unittest.mock import Mock, patch

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog

from polychromatic.analog_files import read_rules, write_rules
from polychromatic.controller.analog_rules import ApplicationRules, RulePreview


def options(mode='drive', statistics=False):
    return {'mode': mode, 'controls': list('WASD'), 'rapid_keys': ['A'], 'seconds': 300,
            'statistics': statistics, 'curve': 'soft'}


def validate(mapping):
    # Simulate OpenRazer rejecting an invalid batch.
    if 'bad' in mapping:
        raise ValueError('invalid')
    return mapping


def test_private_roundtrip(tmp_path):
    path = tmp_path / 'rules.json'
    rules = {'game.exe': options(statistics=True)}
    write_rules(path, rules)
    assert path.stat().st_mode & 0o777 == 0o600
    assert read_rules(path, validate) == {'game.exe': options()}
    assert rules['game.exe']['statistics']
    original = path.read_bytes()
    with patch('os.replace', side_effect=OSError), pytest.raises(OSError):
        write_rules(path, {'new': options()})
    assert path.read_bytes() == original
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize('bad', [
    b'{}', b'[]', b'{"version":true,"rules":{"a":{}}}', b'{"version":2,"rules":{"a":{}}}',
    b'{"version":1,"rules":{}}', b'{"version":1,"rules":[]}', b'\xff', b'[' * 5000,
    b'{"version":1,"rules":{"a":{},"a":{}}}', b'{"version":1,"rules":{"a":{"mode":"stick","mode":"rapid"}}}',
    b'{"version":1,"rules":{"a":{},"bad":{}}}', b'{"version":1,"rules":{"a":{"calibrate":"A"}}}',
    b'{"version":1,"rules":{"a":{}},"serial":"x"}', b' ' * 300000 + b'{"version":1,"rules":{"a":{}}}',
])
def test_bad_files(tmp_path, bad):
    path = tmp_path / 'bad.json'
    path.write_bytes(bad)
    with pytest.raises(ValueError):
        read_rules(path, validate)


def test_refuse_nonregular(tmp_path):
    pipe = tmp_path / 'pipe'
    os.mkfifo(pipe)
    with pytest.raises(ValueError):
        read_rules(pipe, validate)


@pytest.fixture(scope='module')
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def panel(app):
    api = Mock()
    api.rules.return_value = {'old': options('stick'), 'keep': options()}
    api.validate_rules.side_effect = validate
    widget = ApplicationRules(api, lambda text: text, Mock(), Mock(), features={'profiles'})
    yield widget
    widget.close()


def test_preview_is_opt_in(panel):
    incoming = {'new': options(), 'old': options('rapid')}
    dialog = RulePreview(panel, incoming, panel.saved, panel._)
    assert dialog.selected() == {'new': options()}
    dialog.list.item(1).setCheckState(Qt.CheckState.Checked)
    assert dialog.selected() == incoming
    for i in range(2):
        dialog.list.item(i).setCheckState(Qt.CheckState.Unchecked)
    assert not dialog.confirm.isEnabled()
    dialog.reject()
    panel.profile.set_rules.assert_not_called()


def test_cancel_review_and_merge(panel, tmp_path):
    path = tmp_path / 'games.json'
    incoming = {'old': options('rapid'), 'new': options(statistics=True)}
    path.write_text(json.dumps({'version': 1, 'rules': incoming}))
    with patch('PyQt6.QtWidgets.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
            patch.object(RulePreview, 'exec', side_effect=[QDialog.DialogCode.Rejected, QDialog.DialogCode.Accepted]):
        panel.import_rules.click()
        panel.profile.set_rules.assert_not_called()
        panel.import_rules.click()
        panel.profile.set_rules.assert_called_once_with({**panel.saved, 'new': options()})


def test_stale_preview_cannot_overwrite(panel, tmp_path):
    path = tmp_path / 'games.json'
    write_rules(path, {'new': options()})
    panel.profile.rules.side_effect = [panel.saved, {'new': options('stick')}, {}]
    with patch('PyQt6.QtWidgets.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
            patch.object(RulePreview, 'exec', return_value=QDialog.DialogCode.Accepted):
        panel.import_rules.click()
    panel.profile.set_rules.assert_not_called()
    assert 'changed' in panel.message.text()


def test_selected_and_all_exports(panel, tmp_path):
    path = tmp_path / 'games.json'
    panel.select.setCurrentIndex(panel.select.findData('old'))
    with patch('PyQt6.QtWidgets.QFileDialog.getSaveFileName', return_value=(str(path), '')):
        panel.export_rule.click()
        assert read_rules(path, validate) == {'old': options('stick')}
        panel.export_all.click()
        assert read_rules(path, validate) == panel.saved
    panel.profile.set_rules.assert_not_called()


def test_mixed_versions_preserve_manual_rules(panel):
    legacy = ApplicationRules(panel.profile, lambda text: text, Mock(), Mock())
    assert not legacy.import_rules.isEnabled()
    assert legacy.save.isEnabled() and legacy.export_all.isEnabled()
    legacy.close()


def test_preview_is_released_after_cancel(panel, tmp_path, app):
    from PyQt6.QtCore import QCoreApplication, QEvent
    path = tmp_path / 'games.json'
    write_rules(path, {'new': options()})
    with patch('PyQt6.QtWidgets.QFileDialog.getOpenFileName', return_value=(str(path), '')), \
            patch.object(RulePreview, 'exec', return_value=QDialog.DialogCode.Rejected):
        panel.import_rules.click()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert not panel.findChildren(RulePreview)
