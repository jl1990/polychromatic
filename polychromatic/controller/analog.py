# SPDX-License-Identifier: GPL-3.0-or-later
"""Huntsman V2 Analog controls. Only loaded for the optional OpenRazer API."""
from pathlib import Path

from PyQt6.QtCore import QSettings, Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QSpinBox, QTabWidget, QVBoxLayout, QWidget)

from .analog_calibration import Calibration
from .analog_feed import StatusFeed
from .analog_monitor import DepthMonitor
from .analog_rules import ApplicationRules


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
    return bool(raw and device.vid == '1532' and device.pid == '0266'
                and (raw.has('analog_service') or raw.has('key_thresholds')))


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
        self.resize(840, 576)
        self.settings = QSettings(str(Path(config) / 'analog-modes.ini'), QSettings.Format.IniFormat)
        self.service = callable(getattr(profile, 'rules', None))
        self.session = ''
        self.before_session = None
        self.offline = False
        info = profile.info()
        self.features = set(info.get('features', ()))
        self.feed = StatusFeed(self, profile, self.features, self.render_state, self.disconnect_device)
        self.timer = self.feed.timer
        self.calibration = None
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
        row(outer, self.status, close).setStretch(0, 1)
        self.typing = QWidget()
        self.tabs.addTab(self.typing, _('Typing'))
        self.build_typing(info['positions'])
        self.build_modes()
        if self.service:
            self.rules = ApplicationRules(profile, translate, self.options, self.load_rule, features=self.features)
            self.tabs.addTab(self.rules, _('Applications'))
        if 'calibration' in self.features:
            self.calibration = Calibration(translate, self.keys)
            self.calibration.requested.connect(self.start_measurement)
            self.calibration.stop_requested.connect(self.stop_mode)
            self.calibration.review_requested.connect(self.review_measurement)
            self.tabs.addTab(self.calibration, _('Calibration'))
        if self.features:
            from .analog_diagnostics import AnalogDiagnostics
            self.diagnostics = AnalogDiagnostics(translate)
            self.tabs.addTab(self.diagnostics, _('Diagnostics'))
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
        self.tabs.currentChanged.connect(self.tab_changed)
        self.target = ['A']
        self.poll()
        if not self.session and not self.offline:
            self.select('A', info)

    def build_typing(self, positions):
        _ = self._
        panel = QVBoxLayout(self.typing)
        panel.setContentsMargins(16, 15, 16, 15)
        panel.setSpacing(8)
        self.all_keys = QPushButton(_('All typing keys'))
        self.all_keys.setCheckable(True)
        self.all_keys.clicked.connect(lambda: self.select(None))
        self.selection = QLabel()
        self.selection.setObjectName('Selection')
        head = row(panel, self.selection, None)
        if 'calibration' in self.features:
            self.calibrate = QPushButton(_('Calibrate key'))
            self.calibrate.clicked.connect(self.open_calibration)
            head.addWidget(self.calibrate)
        head.addWidget(self.all_keys)
        names = {'GRAVE': '`', 'MINUS': '-', 'EQUAL': '=', 'BACKSPACE': '⌫', 'TAB': 'Tab',
                 'LEFTBRACE': '[', 'RIGHTBRACE': ']', 'BACKSLASH': '\\', 'SEMICOLON': ';',
                 'APOSTROPHE': "'", 'NON_US_POUND': '#', 'ENTER': 'Enter', 'NON_US_BACKSLASH': '<',
                 'COMMA': ',', 'PERIOD': '.', 'SLASH': '/', 'SPACE': _('Space')}
        self.keys = {}
        for low, high, inset in [(1, 15, 0), (16, 29, 10), (31, 43, 20), (45, 55, 42), (61, 61, 170)]:
            line = row(panel)
            line.setSpacing(4)
            line.setContentsMargins(inset, 0, inset, 0)
            for key, position in sorted(positions.items(), key=lambda item: item[1]):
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

    def select(self, key, info=None):
        self.target = [key] if key else list(self.keys)
        for k, btn in self.keys.items():
            btn.setChecked(k == key)
        self.all_keys.setChecked(key is None)
        if self.calibration:
            self.calibrate.setEnabled(key is not None)
        self.selection.setText(self._('Physical key') + '  ·  ' + key if key else
                               self._('All typing keys') + '  ·  ' + str(len(self.target)))
        try:
            if info is None:
                info = self.profile.info()
        except Exception as exc:
            self.apply.setEnabled(False)
            self.restore.setEnabled(False)
            self.status.setText(self._(str(exc)))
            return
        self.remember.setChecked(set(self.target).issubset(info['remembered']))
        self.restore.setEnabled(bool(set(self.target).intersection(info['restorable'])))
        self.keep.setChecked(True)
        self.status.clear()
        self.apply.setEnabled(True)
        if key:
            try:
                press, release = self.profile.read(key)
                self.press.setValue(press)
                self.release.setValue(release)
            except Exception as exc:
                self.status.setText(self._(str(exc)))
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
            self.status.setText(self._(str(exc)))

    def build_modes(self):
        _ = self._
        page = QWidget()
        self.modes = page
        self.tabs.addTab(page, _('Analog modes'))
        panel = QVBoxLayout(page)
        panel.setContentsMargins(18, 16, 18, 12)
        self.mode = QComboBox()
        for title, value in [(_('Joystick'), 'stick'), (_('Driving'), 'drive'), (_('Rapid Trigger'), 'rapid')]:
            self.mode.addItem(title, value)
        self.seconds = number(1, 14400, 600, ' s')
        row(panel, self.mode, None, QLabel(_('Duration')), self.seconds)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        panel.addWidget(self.hint)
        self.form = QFormLayout()
        self.controls = QLineEdit('W,A,S,D')
        self.controls.editingFinished.connect(self.refresh_keys)
        self.deadzone = number(0, 254, 12)
        self.delta = number(1, 255, 32)
        self.trigger = number(1, 255, 143)
        self.reset = number(0, 254, 111)
        self.form.addRow(_('Keys'), self.controls)
        self.form.addRow(_('Dead zone'), self.deadzone)
        self.curve = QComboBox()
        for label, code in [(_('Linear'), 'linear'), (_('Precision'), 'soft'), (_('Responsive'), 'sharp')]:
            self.curve.addItem(label, code)
        self.curve.setToolTip(_('Precision softens small movements. Responsive reaches higher output sooner.'))
        self.form.addRow(_('Response curve'), self.curve)
        self.form.addRow(_('First press'), self.trigger)
        self.form.addRow(_('Release for other keys'), self.reset)
        self.form.addRow(_('Rapid Trigger travel'), self.delta)
        panel.addLayout(self.form)
        self.monitor = DepthMonitor(_)
        panel.addWidget(self.monitor)
        self.monitor.setVisible(self.service)
        panel.addStretch()
        note = QLabel(_('Closing this window keeps the session running. Stop here or press left Ctrl + left Alt + Esc.')
                      if self.service else _('Legacy mode stops on close. Upgrade OpenRazer for diagnostics and app rules.'))
        note.setWordWrap(True)
        panel.addWidget(note)
        self.start = QPushButton(_('Start session'))
        self.stop = QPushButton(_('Stop'))
        self.stop.setEnabled(False)
        self.start.setProperty('primary', True)
        self.start.clicked.connect(self.start_mode)
        self.stop.clicked.connect(self.stop_mode)
        self.statistics = QCheckBox(_('Count fast pairs locally'))
        self.statistics.setToolTip(_('Count activations less than 40 ms apart on selected keys. No text is saved.'))
        row(panel, self.statistics, None, self.stop, self.start)
        self.statistics.setVisible('statistics' in self.features)
        self.drafts = {}
        self.last_mode = None
        self.mode.currentIndexChanged.connect(self.load_mode)
        self.load_mode()

    def load_mode(self):
        if self.last_mode and not self.before_session:
            self.drafts[self.last_mode] = self.snapshot()
        self.last_mode = self.mode.currentData()
        draft = self.drafts.get(self.last_mode, {})
        pref = self.last_mode + '/'
        self.controls.setText(draft.get('keys', self.settings.value(pref + 'keys', 'W,A,S,D')))
        for name, field, default in self.fields():
            field.setValue(draft.get(name, self.settings.value(pref + name, default, type=int)))
        rapid = self.mode.currentData() == 'rapid'
        self.form.setRowVisible(self.deadzone, not rapid)
        self.form.setRowVisible(self.curve, not rapid and 'curves' in self.features)
        curve = draft.get('curve', self.settings.value(pref + 'curve', 'linear'))
        self.curve.setCurrentIndex(max(0, self.curve.findData(curve)))
        for field in [self.delta, self.trigger, self.reset]:
            self.form.setRowVisible(field, rapid)
        self.hint.setText([self._('Up, left, down, right. The four keys control the X and Y axes.'),
                           self._('Throttle, left, brake, right. Bind RZ, X and Z in your game.'),
                           self._('Enter comma-separated keys. A reversal of the selected travel releases or retriggers them.')
                           ][self.mode.currentIndex()])
        self.refresh_keys()

    def refresh_keys(self):
        names = (name.strip().upper() for name in self.controls.text().split(','))
        self.monitor.set_keys(list(dict.fromkeys(k for k in names if k in self.keys)))

    def fields(self):
        return [('deadzone', self.deadzone, 12), ('press', self.trigger, 143),
                ('release', self.reset, 111), ('delta', self.delta, 32), ('seconds', self.seconds, 600)]

    def options(self):
        mode = self.mode.currentData()
        keys = [k.strip().upper() for k in self.controls.text().split(',')]
        if len(set(keys)) != len(keys) or any(k not in self.keys for k in keys):
            raise ValueError(self._('Use distinct physical key names, separated by commas.'))
        if mode == 'rapid' and self.trigger.value() <= self.reset.value():
            raise ValueError(self._('Release must be lower than first press.'))
        if mode != 'rapid' and len(keys) != 4:
            raise ValueError(self._('Choose exactly four keys.'))
        options = self.snapshot()
        options.pop('keys')
        options['rapid_keys' if mode == 'rapid' else 'controls'] = keys
        return options

    def snapshot(self):
        data = dict(mode=self.mode.currentData(), keys=self.controls.text(),
                    **{name: field.value() for name, field, _ in self.fields()})
        if 'curves' in self.features and data['mode'] != 'rapid':
            data['curve'] = self.curve.currentData()
        if 'statistics' in self.features:
            data['statistics'] = self.statistics.isChecked()
        return data

    def display_options(self, data):
        # Displaying a remote session should not replace unsaved local edits.
        self.mode.setCurrentIndex(self.mode.findData(data['mode']))
        for name, field, default in self.fields():
            field.setValue(data.get(name, default))
        self.curve.setCurrentIndex(max(0, self.curve.findData(data.get('curve', 'linear'))))
        self.statistics.setChecked(data.get('statistics', False))
        key_field = 'rapid_keys' if data['mode'] == 'rapid' else 'controls'
        self.controls.setText(data.get('keys', ','.join(data.get(key_field, []))))
        self.refresh_keys()

    def load_rule(self, data):
        self.display_options(data)
        self.tabs.setCurrentWidget(self.modes)

    def open_calibration(self):
        self.calibration.key.setCurrentIndex(self.calibration.key.findData(self.target[0]))
        self.tabs.setCurrentWidget(self.calibration)

    def start_measurement(self, options):
        try:
            self.profile.start(options)
            self.poll()
        except Exception as exc:
            self.status.setText(self._(str(exc)))

    def review_measurement(self, data):
        if self.session and (not self.calibration.running or not self.stop_mode()):
            return
        if self.session or self.offline:
            return
        self.tabs.setCurrentWidget(self.typing)
        self.select(data['key'])
        if self.apply.isEnabled():
            self.keep.setChecked(False)
            self.press.setValue(data['press'])
            self.release.setValue(data['release'])
            self.status.setText(self._('Suggested values only. Press Apply to update this key.'))

    def busy(self, active, measuring=False):
        self.tabs.setTabEnabled(self.tabs.indexOf(self.typing), not active)
        if self.service:
            self.tabs.setTabEnabled(self.tabs.indexOf(self.rules), not active)
        if self.calibration:
            self.calibration.set_running(measuring)
            self.tabs.setTabEnabled(self.tabs.indexOf(self.calibration), not active or measuring)
            self.tabs.setTabEnabled(self.tabs.indexOf(self.modes), not measuring)
        for widget in [self.mode, self.controls, self.curve, self.statistics, self.start] + [f for _, f, _ in self.fields()]:
            widget.setDisabled(active)
        self.stop.setEnabled(active)
        self.monitor.set_active(active)

    def start_mode(self):
        try:
            options = self.options()
            self.profile.start(options)
            pref = options['mode'] + '/'
            keys = options.get('controls') or options['rapid_keys']
            self.settings.setValue(pref + 'keys', ','.join(keys))
            for name, _, _ in self.fields():
                self.settings.setValue(pref + name, options[name])
            if 'curve' in options:
                self.settings.setValue(pref + 'curve', options['curve'])
            self.poll()
        except Exception as exc:
            self.status.setText(self._(str(exc)))

    def stop_mode(self):
        try:
            stopped = self.profile.stop(self.session)
            self.poll()
            return stopped
        except Exception as exc:
            self.status.setText(self._(str(exc)))
            return False

    def tab_changed(self, index):
        self.status.clear()
        if self.service and self.tabs.widget(index) == self.rules:
            self.rules.refresh(self.rules.select.currentData())

    def poll(self):
        self.feed.refresh()

    def disconnect_device(self, message):
        self.offline = True
        self.typing.setEnabled(False)
        self.modes.setEnabled(False)
        if self.service:
            self.rules.setEnabled(False)
        if self.calibration:
            self.calibration.setEnabled(False)
            self.calibration.clear()
        self.status.setText(self._(message) if message else self._('Keyboard disconnected. Reconnecting…'))

    def render_state(self, state):
        active = state['active']
        reconnected = self.offline
        if reconnected:
            self.offline = False
            self.typing.setEnabled(True)
            self.modes.setEnabled(True)
            if self.service:
                self.rules.setEnabled(True)
            if self.calibration:
                self.calibration.setEnabled(True)
        if active:
            options = state['options']
            measuring = bool(self.calibration and options.get('calibrate'))
            if state['session'] != self.session or reconnected:
                if not self.session:
                    self.before_session = self.snapshot()
                self.session = state['session']
                if self.calibration:
                    self.calibration.clear()
                # Select before disabling the previous page. Qt otherwise opens
                # unrelated tabs (such as the diagnostic checks) during replacement.
                target = self.calibration if measuring else self.modes
                self.tabs.setTabEnabled(self.tabs.indexOf(target), True)
                self.tabs.setCurrentWidget(target)
                self.busy(True, measuring)
                if not measuring:
                    self.display_options(options)
            if measuring:
                self.calibration.update_state(state)
            else:
                self.monitor.update_sample(state.get('depths', {}), state.get('stats', {}),
                                           state.get('latency', {}), options.get('statistics', True))
            remaining = state.get('remaining')
            self.status.setText(self._('Session active') if remaining is None else
                                self._('Session active · {0} s remaining').format(remaining))
        elif self.session or reconnected:
            if self.calibration and self.calibration.running and state.get('calibration'):
                self.calibration.update_state(state)
            self.session = ''
            if self.before_session:
                self.display_options(self.before_session)
                self.before_session = None
            self.busy(False)
            self.select(self.target[0] if len(self.target) == 1 else None)
            self.status.setText(self._('Session stopped') if not reconnected else '')
        if state.get('error'):
            self.status.setText(self._(state['error']))

    def showEvent(self, event):
        super().showEvent(event)
        self.feed.show()

    def hideEvent(self, event):
        self.feed.hide()
        super().hideEvent(event)

    def done(self, result):
        if self.session and (not self.service or (self.calibration and self.calibration.running and not self.offline)):
            try:
                self.profile.stop(self.session)
            except Exception as exc:
                self.status.setText(self._(str(exc)))
                return
        super().done(result)
