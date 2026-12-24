# SPDX-License-Identifier: GPL-3.0-or-later
"""Qt lifetime and reconnection handling for the OpenRazer session feed."""
from contextlib import suppress

from PyQt6.QtCore import QObject, QTimer, pyqtSignal


class StatusFeed(QObject):
    changed = pyqtSignal(int, object)

    def __init__(self, parent, profile, features, render, offline):
        super().__init__(parent)
        self.profile, self.render, self.offline = profile, render, offline
        self.signals = 'signals' in features
        self.fallback = False
        self.live = callable(getattr(profile, 'rules', None))
        self.unsubscribe = None
        self.generation = 0
        self.visible = False
        self.changed.connect(self.receive)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def show(self):
        self.visible = True
        self.refresh()

    def hide(self):
        self.visible = False
        self.timer.stop()
        self.disconnect_feed()

    def disconnect_feed(self):
        self.generation += 1
        self.fallback = False
        unsubscribe, self.unsubscribe = self.unsubscribe, None
        if unsubscribe:
            with suppress(Exception):
                unsubscribe()

    def refresh(self):
        if self.visible and self.signals and not self.fallback and not self.unsubscribe:
            generation = self.generation
            try:
                self.unsubscribe = self.profile.subscribe(lambda state: self.changed.emit(generation, state))
            except Exception:
                # A session bus without GLib integration can still serve synchronous reads.
                self.fallback = True
        try:
            state = self.profile.status()
        except Exception as exc:
            self.disconnected(str(exc))
        else:
            self.receive(self.generation, state)

    def receive(self, generation, state):
        if generation != self.generation:
            return
        if state is None:
            self.disconnected('')
            return
        self.render(state)
        if self.unsubscribe:
            self.timer.stop()
        elif self.visible:
            interval = 80 if state['active'] and self.live else 1000
            if not self.timer.isActive() or self.timer.interval() != interval:
                self.timer.start(interval)

    def disconnected(self, message):
        self.disconnect_feed()
        self.offline(message)
        if self.visible:
            self.timer.start(2000)
