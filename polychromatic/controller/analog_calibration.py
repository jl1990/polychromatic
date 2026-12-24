# SPDX-License-Identifier: GPL-3.0-or-later
"""Single-key measurement. Only the Typing page can write thresholds."""

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout, QWidget


class Calibration(QWidget):
    requested = pyqtSignal(dict)
    stop_requested = pyqtSignal()
    review_requested = pyqtSignal(dict)

    def __init__(self, translate, keys):
        super().__init__()
        self._ = translate
        self.result = None
        self.running = False
        panel = QVBoxLayout(self)
        panel.setContentsMargins(18, 16, 18, 12)
        self.key = QComboBox()
        for key, button in keys.items():
            self.key.addItem(button.text(), key)
        self.key.setCurrentIndex(self.key.findData('A'))
        self.key.currentIndexChanged.connect(self.clear)
        form = QHBoxLayout()
        form.addWidget(QLabel(self._('Physical key')))
        form.addWidget(self.key)
        form.addStretch()
        panel.addLayout(form)
        self.prompt = QLabel()
        self.prompt.setWordWrap(True)
        self.prompt.setObjectName('Selection')
        panel.addWidget(self.prompt)
        self.progress = QProgressBar()
        panel.addWidget(self.progress)
        self.advice = QLabel()
        self.advice.setWordWrap(True)
        panel.addWidget(self.advice)
        panel.addStretch()
        note = QLabel(self._('Only the selected key is measured. Its normal output is suppressed for up to 45 seconds. '
                            'Close this dialog or press left Ctrl + left Alt + Esc to stop.'))
        note.setWordWrap(True)
        panel.addWidget(note)
        actions = QHBoxLayout()
        self.start = QPushButton(self._('Start measurement'))
        self.start.clicked.connect(self.measure)
        self.stop = QPushButton(self._('Stop'))
        self.stop.clicked.connect(self.stop_requested.emit)
        self.review = QPushButton(self._('Review in Typing'))
        self.review.setProperty('primary', True)
        self.review.clicked.connect(lambda: self.review_requested.emit(self.result))
        actions.addWidget(self.start)
        actions.addWidget(self.stop)
        actions.addStretch()
        actions.addWidget(self.review)
        panel.addLayout(actions)
        self.clear()
        self.set_running(False)

    def clear(self):
        self.result = None
        self.review.setEnabled(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setFormat('%p%')
        self.prompt.setText(self._('Choose a key and start the measurement.'))
        self.advice.setText(self._('Wait for the prompt before typing. You can review the suggestion before applying it.'))

    def measure(self):
        self.clear()
        key = self.key.currentData()
        self.requested.emit(dict(mode='rapid', calibrate=key, rapid_keys=[key], seconds=45))

    def set_running(self, active):
        self.running = active
        self.start.setDisabled(active)
        self.key.setDisabled(active)
        self.stop.setEnabled(active)
        if not active and not self.result:
            self.clear()

    def update_state(self, state):
        key = state['options']['calibrate']
        self.key.setCurrentIndex(self.key.findData(key))
        if state['active'] and not state.get('ready'):
            self.prompt.setText(self._('Preparing the keyboard…'))
            return
        self.prompt.setText(self._('Press and fully release {0} at your usual typing pressure.').format(key))
        data = state.get('calibration', {})
        if data.get('key') != key:
            return
        required, cycles = data['required'], data['cycles']
        self.progress.setRange(0, required)
        self.progress.setValue(min(cycles, required))
        self.progress.setFormat(self._('{0} of {1} presses').format(cycles, required))
        self.result = data if data.get('quality') == 'ready' else None
        self.review.setEnabled(bool(self.result))
        if self.result:
            self.prompt.setText(self._('Suggested thresholds for {0}').format(key))
            self.advice.setText(self._('Actuation {0:.3f} mm  ·  Release {1:.3f} mm. Review the values and press Apply to use them.').format(
                data['press'], data['release']))
        elif data.get('quality') == 'unstable':
            self.advice.setText(self._('The readings vary too much. Try again with even, separate presses.'))
        else:
            self.advice.setText(self._('Pause briefly between presses.'))
