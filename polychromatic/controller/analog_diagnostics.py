# SPDX-License-Identifier: GPL-3.0-or-later
"""Local, read-only analog checks. Never open the input stream or change modes."""
from pathlib import Path
import subprocess
from threading import Event

from PyQt6.QtCore import QObject, QRunnable, Qt, QThreadPool, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (QHBoxLayout, QHeaderView, QLabel, QPushButton, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout, QWidget)


PACKAGES = ('openrazer-daemon', 'openrazer-driver-dkms', 'python3-openrazer', 'openrazer-meta',
            'polychromatic', 'polychromatic-controller', 'polychromatic-common', 'polychromatic-cli',
            'polychromatic-tray-applet')


def _query(*args, codes=(0,)):
    """Never include command errors or arbitrary host information in the report."""
    try:
        result = subprocess.run(list(args), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True, errors='replace', timeout=2)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode in codes else None


def _packages():
    # dpkg reports both the desired action (hold/install) and actual install state.
    output = _query('/usr/bin/dpkg-query', '-W', '-f=${Package}\t${Version}\t${db:Status-Abbrev}\n',
                    *PACKAGES, codes=(0, 1))
    if output is None:
        return None
    packages = {}
    for line in output.splitlines():
        fields = line.split('\t')
        if len(fields) == 3:
            name, version, status = fields
            if name in PACKAGES and status.rstrip() in ('ii', 'hi'):
                packages[name] = (version, status.startswith('h'))
    return packages


def collect():
    """Run on a worker thread. Keep only booleans and known package/module versions."""
    data = dict.fromkeys(('hid', 'uinput', 'hardware', 'daemon', 'loaded', 'installed', 'packages'))
    report = _query('/usr/bin/openrazer-analog', 'check')
    for line in (report or '').splitlines():
        label, _, answer = line.rpartition(': ')
        if answer not in ('True', 'False'):
            continue
        if label.startswith('Depth interface: ') and label.endswith(' readable'):
            data['hid'] = answer == 'True'
        elif label == 'uinput writable':
            data['uinput'] = answer == 'True'
        elif label == 'Hardware mode':
            data['hardware'] = answer == 'True'

    state = _query('/usr/bin/systemctl', '--user', 'is-active', 'openrazer-daemon.service', codes=(0, 3, 4))
    if state:
        data['daemon'] = state.strip() == 'active'
    try:
        data['loaded'] = Path('/sys/module/razerkbd/version').read_text().strip() or None
    except OSError:
        pass
    data['installed'] = (_query('/usr/sbin/modinfo', '-F', 'version', 'razerkbd') or '').strip() or None
    data['packages'] = _packages()
    return data


class _Result(QObject):
    ready = pyqtSignal(dict)


class _Check(QRunnable):
    def __init__(self):
        super().__init__()
        self.result = _Result()
        self.cancelled = Event()

    def run(self):
        if self.cancelled.is_set():
            return
        data = collect()
        # The panel may have closed while a local command was running.
        if not self.cancelled.is_set():
            self.result.ready.emit(data)


class AnalogDiagnostics(QWidget):
    """Refresh on demand. Qt disconnects the result slot if the dialog is destroyed."""

    def __init__(self, translate):
        super().__init__()
        self._ = _ = translate
        self._job = None
        panel = QVBoxLayout(self)
        self.results = QTreeWidget()
        self.results.setHeaderLabels([_('Check'), _('Details'), _('Status')])
        self.results.setRootIsDecorated(False)
        header = self.results.header()
        header.setStretchLastSection(False)
        for column in (0, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        panel.addWidget(self.results)
        footer = QHBoxLayout()
        self.summary = QLabel(_('Read-only local checks'))
        self.summary.setWordWrap(True)
        self.refresh = QPushButton(_('Refresh'))
        self.refresh.clicked.connect(self.start)
        footer.addWidget(self.summary, 1)
        footer.addWidget(self.refresh)
        panel.addLayout(footer)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.results.topLevelItemCount():
            self.start()

    def hideEvent(self, event):
        if self._job is not None:
            self._job.cancelled.set()
            self._job = None
            self.refresh.setEnabled(True)
        super().hideEvent(event)

    def start(self):
        if not self.refresh.isEnabled():
            return
        self.refresh.setEnabled(False)
        self.summary.setText(self._('Checking local configuration…'))
        self._job = _Check()
        self.destroyed.connect(self._job.cancelled.set)
        self._job.result.ready.connect(self._complete)
        QThreadPool.globalInstance().start(self._job)

    @pyqtSlot(dict)
    def _complete(self, data):
        # Drop a queued delivery if a newer refresh has already started.
        if self._job is not None and self.sender() is self._job.result:
            self._job = None
            self.display(data)

    def display(self, data):
        _ = self._
        self.results.clear()
        issues = 0
        unknown = _('Unknown')

        def add(label, details, passed, warning=None, success=None):
            nonlocal issues
            if passed is not True:
                issues += 1
            if passed is None:
                status = unknown
            elif passed:
                status = success or _('OK')
            else:
                status = warning or _('Check')
            item = QTreeWidgetItem(self.results, [label, details, status])
            item.setToolTip(1, details)

        add(_('Depth interface'), _('HID read permission'), data['hid'])
        add(_('Virtual input'), _('Write permission for /dev/uinput'), data['uinput'])
        hardware = data['hardware']
        mode = {None: unknown, True: _('Hardware'), False: _('Driver')}[hardware]
        add(_('Keyboard mode'), mode, True if hardware is not None else None)
        add('openrazer-daemon', _('Active user service'), data['daemon'], _('Inactive'))
        packages = data['packages']
        loaded, installed = data['loaded'], data['installed']
        driver = (packages or {}).get('openrazer-driver-dkms')
        matching = None
        if loaded and installed:
            matching = loaded == installed and (not driver or driver[0] == installed)
        versions = loaded if loaded and loaded == installed else _('Loaded {0} · On disk {1}').format(
            loaded or unknown, installed or unknown)
        add('razerkbd', versions, matching, _('Version mismatch'))
        for name in PACKAGES:
            if packages is None:
                add(name, unknown, None)
            elif name not in packages:
                add(name, _('Not installed'), False)
            else:
                version, held = packages[name]
                family = 'polychromatic' if name.startswith('polychromatic') else 'openrazer-daemon'
                if family in packages and version != packages[family][0]:
                    add(name, version, False, _('Version mismatch') if held else _('Not held'))
                else:
                    add(name, version, held, _('Not held'), _('Held'))
        self.summary.setText(_('Checks to review: {0}').format(issues) if issues else _('All checks passed.'))
        self.refresh.setEnabled(True)
