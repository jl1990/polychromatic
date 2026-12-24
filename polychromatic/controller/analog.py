# SPDX-License-Identifier: GPL-3.0-or-later
"""Huntsman V2 Analog controls. Only loaded for the optional OpenRazer API."""
import os
from pathlib import Path
import shutil

from PyQt6.QtCore import QProcess, QSettings, Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)


COLOURS = {
    'dark': dict(surface='#111517', panel='#1b2124', field='#293236', text='#fafcfd',
                 muted='#c9d4da', accent='#74ee9b', active='#072612', fill='#16613d', line='#65777f'),
    'light': dict(surface='#f2f5f6', panel='#ffffff', field='#e6ecef', text='#14232b',
                  muted='#3e525d', accent='#096637', active='#ffffff', fill='#a4e7be', line='#788992'),
}


def set_contrast(dialog, dark):
    """Keep local overrides scoped to this dialog even in the system Qt theme."""
    c = COLOURS['dark' if dark else 'light']
    dialog.setStyleSheet(dialog.styleSheet() + """
        QDialog#HuntsmanPanel { background: %(surface)s; color: %(text)s; }
        #HuntsmanPanel QWidget { font-size: 14px; }
        #HuntsmanPanel QTabWidget::pane { background: %(panel)s; border: 1px solid %(line)s; }
        #HuntsmanPanel QTabBar::tab { background: %(surface)s; color: %(muted)s;
            padding: 9px 18px; border: 0; border-bottom: 3px solid transparent; }
        #HuntsmanPanel QTabBar::tab:selected { background: %(panel)s; color: %(text)s;
            border-bottom: 3px solid %(accent)s; font-weight: bold; }
        #HuntsmanPanel QLabel, #HuntsmanPanel QCheckBox { color: %(text)s; background: transparent; }
        #HuntsmanPanel QPushButton, #HuntsmanPanel QLineEdit, #HuntsmanPanel QComboBox,
        #HuntsmanPanel QSpinBox, #HuntsmanPanel QDoubleSpinBox {
            background: %(field)s; color: %(text)s; padding: 6px 12px;
            border-radius: 5px; border: 1px solid %(line)s; }
        #HuntsmanPanel QPushButton:hover, #HuntsmanPanel QPushButton:focus,
        #HuntsmanPanel QLineEdit:focus, #HuntsmanPanel QComboBox:focus,
        #HuntsmanPanel QSpinBox:focus, #HuntsmanPanel QDoubleSpinBox:focus { border-color: %(accent)s; }
        #HuntsmanPanel QPushButton:checked, #HuntsmanPanel QPushButton[primary="true"]:enabled {
            background: %(accent)s; color: %(active)s; font-weight: bold; border-color: %(accent)s; }
        #HuntsmanPanel QPushButton:disabled, #HuntsmanPanel QLineEdit:disabled,
        #HuntsmanPanel QComboBox:disabled, #HuntsmanPanel QSpinBox:disabled,
        #HuntsmanPanel QDoubleSpinBox:disabled { background: %(panel)s; color: %(muted)s; }
        #HuntsmanPanel QProgressBar { background: %(field)s; color: %(text)s;
            border: 1px solid %(line)s; text-align:center; min-height:40px; font-weight:bold; }
        #HuntsmanPanel QProgressBar::chunk { background: %(fill)s; }
        #HuntsmanPanel QLabel#Selection { font-size: 16px; font-weight: bold; }
    """ % c)


def supported(device):
    raw = getattr(device, '_rdevice', None)
    return bool(raw and device.vid == '1532' and device.pid == '0266' and raw.has('key_thresholds'))


def row(parent, *items):
    layout = QHBoxLayout()
    parent.addLayout(layout)
    for item in items:
        if item is None:
            layout.addStretch()
        else:
            layout.addWidget(item)
    return layout


def number(low, high, value, suffix=''):
    box = QDoubleSpinBox() if isinstance(low, float) else QSpinBox()
    if isinstance(box, QDoubleSpinBox):
        box.setDecimals(3)
        box.setSingleStep(.05)
    box.setRange(low, high)
    box.setValue(value)
    box.setSuffix(suffix)
    return box


class AnalogDialog(QDialog):
    def __init__(self, profile, config, translate, parent=None):
        super().__init__(parent)
        self.profile, self._ = profile, translate
        _ = translate
        self.setWindowTitle(_('Huntsman V2 Analog'))
        self.setObjectName('HuntsmanPanel')
        self.resize(840, 550)
        self.settings = QSettings(str(Path(config) / 'analog-modes.ini'), QSettings.Format.IniFormat)
        self.process = QProcess(self)
        self.process.finished.connect(self.finished_mode)
        self.process.errorOccurred.connect(self.process_error)
        self.stream = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        self.tabs = QTabWidget()
        outer.addWidget(self.tabs)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        close = QPushButton(_('Close'))
        close.clicked.connect(self.reject)
        row(outer, self.status, None, close)
        self.typing = QWidget()
        self.tabs.addTab(self.typing, _('Typing'))
        self.build_typing()
        self.build_modes()
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.select('A')
        self.tabs.currentChanged.connect(lambda _: self.status.clear())

    def build_typing(self):
        from openrazer.client.constants import HUNTSMAN_KEY_IDS
        _ = self._
        panel = QVBoxLayout(self.typing)
        panel.setContentsMargins(16, 15, 16, 15)
        panel.setSpacing(8)
        self.all_keys = QPushButton(_('All typing keys'))
        self.all_keys.setCheckable(True)
        self.all_keys.clicked.connect(lambda: self.select(None))
        self.selection = QLabel()
        self.selection.setObjectName('Selection')
        row(panel, self.selection, None, self.all_keys)
        names = {'GRAVE': '`', 'MINUS': '-', 'EQUAL': '=', 'BACKSPACE': '⌫', 'TAB': 'Tab',
                 'LEFTBRACE': '[', 'RIGHTBRACE': ']', 'BACKSLASH': '\\', 'SEMICOLON': ';',
                 'APOSTROPHE': "'", 'NON_US_POUND': '#', 'ENTER': 'Enter', 'NON_US_BACKSLASH': '<',
                 'COMMA': ',', 'PERIOD': '.', 'SLASH': '/', 'SPACE': _('Space')}
        self.keys = {}
        for low, high, inset in [(1, 15, 0), (16, 29, 10), (31, 43, 20), (45, 55, 42), (61, 61, 170)]:
            line = row(panel)
            line.setSpacing(4)
            line.setContentsMargins(inset, 0, inset, 0)
            for key, position in HUNTSMAN_KEY_IDS.items():
                if low <= position <= high:
                    btn = QPushButton(names.get(key, key))
                    btn.setToolTip(key)
                    btn.setCheckable(True)
                    btn.setMinimumHeight(30)
                    btn.setStyleSheet('padding: 3px 4px;')
                    btn.clicked.connect(lambda checked, k=key: self.select(k))
                    self.keys[key] = btn
                    line.addWidget(btn, 2 if key in ('BACKSPACE', 'ENTER', 'TAB') else 1)
        panel.addSpacing(6)
        self.press, self.release = number(1.624, 3.559, 2.678, ' mm'), number(1.541, 3.476, 2.0, ' mm')
        self.keep = QCheckBox(_('Keep current actuation'))
        self.keep.setChecked(True)
        self.press.setDisabled(True)
        self.keep.toggled.connect(self.press.setDisabled)
        row(panel, QLabel(_('Actuation')), self.press, self.keep, None, QLabel(_('Release')), self.release)
        self.help = QLabel(_('A lower release point requires the key to travel farther back before it can fire again.'))
        self.help.setWordWrap(True)
        panel.addWidget(self.help)
        self.remember = QCheckBox(_('Reapply at login'))
        self.restore = QPushButton(_('Restore original'))
        self.restore.clicked.connect(lambda: self.change(True))
        self.apply = QPushButton(_('Apply'))
        self.apply.setProperty('primary', True)
        self.apply.clicked.connect(lambda: self.change(False))
        panel.addStretch()
        row(panel, self.remember, None, self.restore, self.apply)

    def select(self, key):
        self.target = [key] if key else list(self.keys)
        for k, btn in self.keys.items():
            btn.setChecked(k == key)
        self.all_keys.setChecked(key is None)
        self.selection.setText(self._('Physical key') + '  ·  ' + key if key else
                               self._('All typing keys') + '  ·  ' + str(len(self.target)))
        self.remember.setChecked(all(self.profile.remembered(k) for k in self.target))
        self.restore.setEnabled(any(self.profile.can_restore(k) for k in self.target))
        self.keep.setChecked(True)
        self.status.clear()
        self.apply.setEnabled(True)
        if key:
            try:
                press, release = self.profile.read(key)
                self.press.setValue(press)
                self.release.setValue(release)
            except Exception as exc:
                self.status.setText(str(exc))
                self.apply.setEnabled(False)
        else:
            self.status.setText(self._('Release will be set to the displayed value for every selected key.'))

    def change(self, restore):
        try:
            if restore:
                count = self.profile.restore(self.target)
            else:
                count = self.profile.apply(self.target, press=None if self.keep.isChecked() else self.press.value(),
                                           release=self.release.value(), remember=self.remember.isChecked())
            self.select(self.target[0] if len(self.target) == 1 else None)
            self.status.setText(self._('Keys restored: {0}').format(count) if restore else
                                self._('Keys updated: {0}').format(count))
        except Exception as exc:
            self.status.setText(str(exc))

    def build_modes(self):
        _ = self._
        page = QWidget()
        self.tabs.addTab(page, _('Analog modes'))
        panel = QVBoxLayout(page)
        panel.setContentsMargins(18, 16, 18, 12)
        self.mode = QComboBox()
        for title, value in [(_('Joystick'), 'stick'), (_('Driving'), 'drive'), ('Rapid Trigger', 'rapid')]:
            self.mode.addItem(title, value)
        self.seconds = number(1, 14400, 600, ' s')
        row(panel, self.mode, None, QLabel(_('Duration')), self.seconds)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        panel.addWidget(self.hint)
        self.form = QFormLayout()
        self.controls = QLineEdit('W,A,S,D')
        self.controls.setMaxLength(100)
        self.deadzone = number(0, 254, 12)
        self.delta = number(1, 255, 32)
        self.trigger = number(1, 255, 143)
        self.reset = number(0, 254, 111)
        self.form.addRow(_('Keys'), self.controls)
        self.form.addRow(_('Dead zone'), self.deadzone)
        self.form.addRow(_('First press'), self.trigger)
        self.form.addRow(_('Release for other keys'), self.reset)
        self.form.addRow(_('Rapid Trigger travel'), self.delta)
        panel.addLayout(self.form)
        self.meters = {}
        self.bars = row(panel)
        panel.addStretch()
        note = QLabel(_('Live depth (0–255) is only read during a session. Exit with left Ctrl + left Alt + Esc.'))
        note.setWordWrap(True)
        panel.addWidget(note)
        self.start = QPushButton(_('Start session'))
        self.stop = QPushButton(_('Stop'))
        self.stop.setEnabled(False)
        self.start.setProperty('primary', True)
        self.start.clicked.connect(self.start_mode)
        self.stop.clicked.connect(self.process.terminate)
        row(panel, None, self.stop, self.start)
        self.drafts = {}
        self.last_mode = None
        self.mode.currentIndexChanged.connect(self.load_mode)
        self.load_mode()

    def load_mode(self):
        if self.last_mode:
            self.drafts[self.last_mode] = {name: field.value() for name, field, _ in self.fields()}
            self.drafts[self.last_mode]['keys'] = self.controls.text()
        self.last_mode = self.mode.currentData()
        draft = self.drafts.get(self.last_mode, {})
        pref = self.last_mode + '/'
        self.controls.setText(draft.get('keys', self.settings.value(pref + 'keys', 'W,A,S,D')))
        for name, field, default in self.fields():
            field.setValue(draft.get(name, self.settings.value(pref + name, default, type=int)))
        rapid = self.mode.currentData() == 'rapid'
        self.form.setRowVisible(self.deadzone, not rapid)
        for field in [self.delta, self.trigger, self.reset]:
            self.form.setRowVisible(field, rapid)
        self.hint.setText([self._('Up, left, down, right. The four keys control the X and Y axes.'),
                           self._('Throttle, left, brake, right. Bind RZ, X and Z in your game.'),
                           self._('Enter comma-separated keys. A reversal of the selected travel releases or retriggers them.')
                           ][self.mode.currentIndex()])
        self.make_bars(self.controls.text().split(','))

    def fields(self):
        return [('deadzone', self.deadzone, 12), ('press', self.trigger, 143),
                ('release', self.reset, 111), ('delta', self.delta, 32), ('seconds', self.seconds, 600)]

    def make_bars(self, keys):
        for bar in self.meters.values():
            self.bars.removeWidget(bar)
            bar.deleteLater()
        self.meters.clear()
        for key in keys[:6]:
            bar = QProgressBar()
            bar.setRange(0, 255)
            bar.setFormat(key + '   %v')
            bar.setValue(0)
            self.meters[key] = bar
            self.bars.addWidget(bar)

    def arguments(self):
        mode = self.mode.currentData()
        keys = [k.strip().upper() for k in self.controls.text().split(',')]
        if len(set(keys)) != len(keys) or any(k not in self.keys for k in keys):
            raise ValueError(self._('Use distinct physical key names, separated by commas.'))
        args = [mode, '--seconds', str(self.seconds.value())]
        if mode == 'rapid':
            if self.trigger.value() <= self.reset.value():
                raise ValueError(self._('Release must be lower than first press.'))
            args.extend(['--rapid-keys', ','.join(keys), '--delta', str(self.delta.value()),
                         '--press', str(self.trigger.value()), '--release', str(self.reset.value())])
        else:
            if len(keys) != 4:
                raise ValueError(self._('Choose exactly four keys.'))
            args.extend(['--controls', ','.join(keys), '--deadzone', str(self.deadzone.value())])
        return args

    def busy(self, active):
        self.tabs.setTabEnabled(0, not active)
        for widget in [self.mode, self.controls, self.start] + [f for _, f, _ in self.fields()]:
            widget.setDisabled(active)
        self.stop.setEnabled(active)

    def start_mode(self):
        try:
            from openrazer.analog import discover
            args = self.arguments()
            command = shutil.which('openrazer-analog')
            if not command:
                raise RuntimeError(self._('Install the OpenRazer analog extension.'))
            mode, raw = discover()
            if mode.read_bytes() != bytes(2):
                raise RuntimeError(self._('Another analog session is running.'))
            self.stream = os.open(raw, os.O_RDONLY | os.O_NONBLOCK)
            pref = args[0] + '/'
            keys = [k.strip().upper() for k in self.controls.text().split(',')]
            self.settings.setValue(pref + 'keys', ','.join(keys))
            for name, field, _ in self.fields():
                self.settings.setValue(pref + name, field.value())
            self.make_bars(keys)
            self.busy(True)
            self.status.setText(self._('Session active'))
            self.process.start(command, args)
            self.timer.start(33)
        except Exception as exc:
            self.close_stream()
            self.busy(False)
            self.status.setText(str(exc))

    def render_depth(self, depths):
        from openrazer.client.constants import HUNTSMAN_KEY_IDS
        for key, meter in self.meters.items():
            meter.setValue(depths.get(HUNTSMAN_KEY_IDS[key], 0))

    def poll(self):
        from openrazer.analog import decode
        last = None
        try:
            for _ in range(64):
                report = os.read(self.stream, 64)
                if not report:
                    self.process.terminate()
                    return
                sample = decode(report)
                if sample is not None:
                    last = sample
        except BlockingIOError:
            pass
        except OSError:
            self.process.terminate()
            return
        if last is not None:
            self.render_depth(last)

    def close_stream(self):
        self.timer.stop()
        if self.stream is not None:
            os.close(self.stream)
            self.stream = None
        self.render_depth({})

    def process_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.close_stream()
            self.busy(False)
            self.status.setText(self.process.errorString())

    def finished_mode(self, code, exit_status):
        self.close_stream()
        self.busy(False)
        message = bytes(self.process.readAllStandardError()).decode(errors='replace').strip()
        try:
            self.profile.reapply_session()
            self.status.setText(message or (self._('Session stopped') if code == 0 else self._('Session interrupted')))
        except Exception as exc:
            self.status.setText(str(exc))

    def done(self, result):
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.terminate()
            if not self.process.waitForFinished(3000):
                self.status.setText(self._('Waiting for the keyboard to return to typing mode.'))
                return
        super().done(result)
