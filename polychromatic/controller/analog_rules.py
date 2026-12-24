# SPDX-License-Identifier: GPL-3.0-or-later
"""Edit opt-in per-application rules through the public OpenRazer API."""

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                             QVBoxLayout, QWidget)

from ..analog_files import read_rules, write_rules


def _describe(options, _):
    names = {'stick': _('Joystick'), 'drive': _('Driving'), 'rapid': _('Rapid Trigger')}
    mode = options['mode']
    keys = options['rapid_keys' if mode == 'rapid' else 'controls']
    return _('{0}  ·  {1}  ·  {2} s').format(names[mode], ', '.join(keys), options['seconds'])


class RulePreview(QDialog):
    """Choose which rules to activate. Replacements require individual opt-in."""

    def __init__(self, parent, incoming, current, _):
        super().__init__(parent)
        self.incoming = incoming
        self.setWindowTitle(_('Review application rules'))
        self.resize(620, 340)
        layout = QVBoxLayout(self)
        note = QLabel(_('Checked rules enable automatic activation. Existing rules are unchecked by default. Imported statistics stay off.'))
        note.setWordWrap(True)
        layout.addWidget(note)
        self.list = QListWidget()
        for name, options in sorted(incoming.items()):
            conflict = name in current
            action = _('Replace') if conflict else _('Add')
            item = QListWidgetItem('  ·  '.join((action, name, _describe(options, _))))
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setCheckState(Qt.CheckState.Unchecked if conflict else Qt.CheckState.Checked)
            self.list.addItem(item)
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        cancel = QPushButton(_('Cancel'))
        cancel.clicked.connect(self.reject)
        cancel.setDefault(True)
        self.confirm = QPushButton(_('Import and enable'))
        self.confirm.setAutoDefault(False)
        self.confirm.clicked.connect(self.accept)
        buttons.addStretch()
        buttons.addWidget(cancel)
        buttons.addWidget(self.confirm)
        layout.addLayout(buttons)
        self.list.itemChanged.connect(self.update_confirm)
        self.update_confirm()

    def update_confirm(self):
        self.confirm.setEnabled(bool(self.selected()))

    def selected(self):
        items = (self.list.item(i) for i in range(self.list.count()))
        names = [item.data(Qt.ItemDataRole.UserRole) for item in items
                 if item.checkState() == Qt.CheckState.Checked]
        return {name: self.incoming[name] for name in names}


class ApplicationRules(QWidget):
    def __init__(self, profile, translate, get_options, load_options, *, features=()):
        super().__init__()
        self.profile, self._ = profile, translate
        self.get_options, self.load_options = get_options, load_options
        # Older daemons cannot store the normalized curve and statistics fields.
        self.can_import = 'profiles' in features and callable(getattr(profile, 'validate_rules', None))
        panel = QVBoxLayout(self)
        panel.setContentsMargins(18, 16, 18, 12)
        panel.setSpacing(12)
        description = QLabel(self._(
            'When a matching application runs, OpenRazer can start a session automatically. '
            'Use the exact executable name, including .exe for Proton. If several match, the first name alphabetically wins.'))
        description.setWordWrap(True)
        panel.addWidget(description)
        form = QFormLayout()
        self.select = QComboBox()
        self.name = QLineEdit()
        self.name.setPlaceholderText('game.exe')
        self.name.setMaxLength(255)
        form.addRow(self._('Saved rules'), self.select)
        form.addRow(self._('Executable'), self.name)
        panel.addLayout(form)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.summary.setTextFormat(Qt.TextFormat.PlainText)
        panel.addWidget(self.summary)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        panel.addWidget(self.message)
        transfers = QHBoxLayout()
        self.import_rules = QPushButton(self._('Import rules…'))
        self.export_rule = QPushButton(self._('Export rule…'))
        self.export_all = QPushButton(self._('Export all…'))
        self.import_rules.clicked.connect(self.import_file)
        self.export_rule.clicked.connect(lambda: self.export_file(True))
        self.export_all.clicked.connect(lambda: self.export_file(False))
        transfers.addWidget(self.import_rules)
        transfers.addStretch()
        transfers.addWidget(self.export_rule)
        transfers.addWidget(self.export_all)
        panel.addLayout(transfers)
        panel.addStretch()
        note = QLabel(self._('Choose your controls in Analog modes first. Saving a rule enables automatic activation, even after closing this window.'))
        note.setWordWrap(True)
        panel.addWidget(note)
        actions = QHBoxLayout()
        self.remove = QPushButton(self._('Remove rule'))
        self.load = QPushButton(self._('Edit in Analog modes'))
        self.save = QPushButton(self._('Save current mode'))
        self.save.setProperty('primary', True)
        actions.addWidget(self.remove)
        actions.addStretch()
        actions.addWidget(self.load)
        actions.addWidget(self.save)
        panel.addLayout(actions)
        self.select.currentIndexChanged.connect(self.selected)
        self.load.clicked.connect(self.load_rule)
        self.save.clicked.connect(lambda: self.change(False))
        self.remove.clicked.connect(lambda: self.change(True))
        self.saved = {}
        self.refresh()

    def refresh(self, selected=None):
        try:
            self.saved = self.profile.rules()
        except Exception as exc:
            self.message.setText(self._(str(exc)))
            for button in (self.save, self.load, self.remove, self.import_rules, self.export_rule, self.export_all):
                button.setEnabled(False)
            return
        self.import_rules.setEnabled(self.can_import)
        self.export_all.setEnabled(bool(self.saved))
        self.select.blockSignals(True)
        self.select.clear()
        self.select.addItem(self._('New rule'), '')
        for name in sorted(self.saved):
            self.select.addItem(name, name)
        self.select.setCurrentIndex(max(0, self.select.findData(selected or '')))
        self.select.blockSignals(False)
        self.selected()
        self.save.setEnabled(True)

    def selected(self):
        name = self.select.currentData()
        self.name.setText(name or '')
        self.name.setReadOnly(bool(name))
        self.load.setEnabled(bool(name))
        self.remove.setEnabled(bool(name))
        self.export_rule.setEnabled(bool(name))
        self.message.clear()
        self.summary.clear()
        if name:
            self.summary.setText(_describe(self.saved[name], self._))

    def export_file(self, single):
        path, _filter = QFileDialog.getSaveFileName(
            self, self._('Export rule…') if single else self._('Export all…'),
            'analog-rules.json', self._('JSON files (*.json)'))
        if not path:
            return
        try:
            name = self.select.currentData()
            rules = {name: self.saved[name]} if single else self.saved
            write_rules(path, rules)
            self.message.setText(self._('Rules exported: {0}').format(len(rules)))
        except Exception as exc:
            self.message.setText(self._(str(exc)))

    def import_file(self):
        path, _filter = QFileDialog.getOpenFileName(
            self, self._('Import rules…'), '', self._('JSON files (*.json)'))
        if not path:
            return
        try:
            incoming = read_rules(path, self.profile.validate_rules)
            current = self.profile.rules()
            preview = RulePreview(self, incoming, current, self._)
            try:
                if preview.exec() != QDialog.DialogCode.Accepted:
                    return
                selected = preview.selected()
            finally:
                preview.deleteLater()
            if not selected:
                return
            if current != self.profile.rules():
                self.refresh()
                self.message.setText(self._('Rules changed elsewhere. Review the file again.'))
                return
            self.profile.set_rules(self.profile.validate_rules(current | selected))
            self.refresh(next(iter(selected)))
            self.message.setText(self._('Rules imported: {0}').format(len(selected)))
        except ValueError:
            self.message.setText(self._('Invalid or unsupported rule file.'))
        except Exception as exc:
            self.message.setText(self._(str(exc)))

    def load_rule(self):
        name = self.select.currentData()
        if name in self.saved:
            self.load_options(self.saved[name])

    def change(self, remove):
        name = self.select.currentData() if remove else self.name.text().strip()
        try:
            if not name or '/' in name or '\\' in name or '*' in name:
                raise ValueError(self._('Enter an executable name without a path or wildcard.'))
            current = self.profile.rules()
            if current.get(name) != self.saved.get(name):
                self.refresh(name)
                raise ValueError(self._('This rule changed elsewhere. Review it and try again.'))
            if not remove and not self.select.currentData() and name in current:
                raise ValueError(self._('Select the existing rule before updating it.'))
            updated = current.copy()
            if remove:
                del updated[name]
            else:
                updated[name] = self.get_options()
            self.profile.set_rules(updated)
            self.refresh(None if remove else name)
            self.message.setText(self._('Rule removed') if remove else self._('Rule saved'))
        except Exception as exc:
            self.message.setText(self._(str(exc)))
