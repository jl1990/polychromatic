# SPDX-License-Identifier: GPL-3.0-or-later
"""Adapter for the original OpenRazer analog preview, before daemon supervision.

Only callers using the legacy daemon need the on-disk settings and CLI fallback.
New OpenRazer clients own the settings, lifecycle, diagnostics and hardware access.
"""

import hashlib
import json
import math
import subprocess
import uuid
from contextlib import ExitStack
from pathlib import Path

from .analog_files import write_json


def _validate(key, pair):
    # Keep stock OpenRazer usable. Only the optional fork exposes these symbols.
    from openrazer.client.constants import HUNTSMAN_KEY_IDS
    from openrazer.client.devices.keyboard import _encode_thresholds

    if key not in HUNTSMAN_KEY_IDS or not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise ValueError("Invalid key or threshold pair")
    if any(type(value) not in (int, float) or not 1.5 <= value <= 3.6 or not math.isfinite(value) for value in pair):
        raise ValueError("Invalid threshold depth")
    _encode_thresholds(*pair)
    return tuple(pair)


class Thresholds:
    """Track original values and apply grouped changes to the keyboard's RAM."""

    def __init__(self, device, config_dir):
        if not device.has("key_thresholds") or not device.serial:
            raise ValueError("A supported keyboard with a serial is required")
        self.device = device
        identity = hashlib.sha256(str(device.serial).encode()).hexdigest()
        self.path = Path(config_dir) / "analog" / (identity + ".json")
        self._original = {}
        self._saved = {}
        if self.path.is_file():
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("version") != 1
                    or not isinstance(data.get("saved"), dict)
                    or not isinstance(data.get("original"), dict)
                    or data["saved"].keys() != data["original"].keys()):
                raise ValueError("Invalid keyboard threshold profile")
            self._saved = {k: _validate(k, v) for k, v in data["saved"].items()}
            self._original = {k: _validate(k, v) for k, v in data["original"].items()}
        self._session = self._saved.copy()

    def _save(self, saved, original):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        data = {"version": 1, "saved": saved, "original": {k: original[k] for k in saved}}
        write_json(self.path, data)

    def read(self, key):
        return self.device.get_key_thresholds(key)

    def remembered(self, key):
        return key in self._saved

    def can_restore(self, key):
        return key in self._original

    def _update(self, targets, remember=None, restore=False):
        if not targets:
            return 0
        if self.device._dbus_interfaces["device"].getDeviceMode() != "0:0":
            raise RuntimeError("Return to hardware mode before applying thresholds")

        # Validate all originals and replacements before the first hardware write.
        before = {k: _validate(k, self.read(k)) for k in targets}
        changes = {}
        saved, original, session = self._saved.copy(), self._original.copy(), self._session.copy()
        for key, pair in targets.items():
            value = tuple(old if new is None else new for old, new in zip(before[key], pair))
            changes[key] = _validate(key, value)
            if restore:
                saved.pop(key, None)
                original.pop(key, None)
                session.pop(key, None)
            elif remember is not None:
                original.setdefault(key, before[key])
                session[key] = value
                if remember:
                    saved[key] = value
                else:
                    saved.pop(key, None)

        # Requests in mm can map to the same hardware byte even when the
        # exact readback differs slightly (for example 2.0 vs 2.00235).
        from openrazer.client.devices.keyboard import _encode_thresholds
        with ExitStack() as rollback:
            for key, pair in changes.items():
                if _encode_thresholds(*before[key]) != _encode_thresholds(*pair):
                    # Even a failed USB transfer can have changed the assignment.
                    rollback.callback(self.device.set_key_thresholds, key, *before[key])
                    self.device.set_key_thresholds(key, *pair)
            if saved != self._saved:
                self._save(saved, original)
            rollback.pop_all()
        self._saved, self._original, self._session = saved, original, session
        return len(changes)

    def apply(self, keys, press=None, release=None, remember=False):
        """Keep omitted depths unchanged for each physical key individually."""
        return self._update({k: (press, release) for k in keys}, remember=remember)

    def restore(self, keys):
        return self._update({k: self._original[k] for k in keys if k in self._original}, restore=True)

    def reapply(self):
        return self._update(self._saved)

    def reapply_session(self):
        """Mode changes reload hardware defaults, including for temporary edits."""
        return self._update(self._session)


class LegacyAnalog(Thresholds):
    """Adapt v1 command-line sessions without opening any input device in Qt."""
    _process = None
    _token = ''

    def info(self):
        from openrazer.client.constants import HUNTSMAN_KEY_IDS
        return dict(remembered=list(self._saved), restorable=list(self._original),
                    keys=list(HUNTSMAN_KEY_IDS), positions=HUNTSMAN_KEY_IDS)

    def start(self, options):
        if self.status()['active']:
            raise RuntimeError("Analog session already running")
        command = ['openrazer-analog', options['mode'], '--seconds', str(options['seconds'])]
        if options['mode'] == 'rapid':
            command.extend(['--rapid-keys', ','.join(options['rapid_keys'])])
            for arg in ('delta', 'press', 'release'):
                command.extend(['--' + arg, str(options[arg])])
        else:
            command.extend(['--controls', ','.join(options['controls']), '--deadzone', str(options['deadzone'])])
        self._options = options
        self._token = uuid.uuid4().hex
        self._process = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self._token

    def stop(self, session):
        if not self._process or self._token != session:
            return False
        self._process.terminate()
        self._process.wait(timeout=3)
        self._process = None
        self.reapply_session()
        return True

    def status(self):
        if self._process:
            code = self._process.poll()
            if code is None:
                return dict(active=True, session=self._token, options=self._options, mode=self._options['mode'])
            self._process = None
            self.reapply_session()
            if code:
                raise RuntimeError("Legacy analog session failed")
        return dict(active=False)


def profile_for(device, config_dir):
    if device.has('analog_service'):
        return device.analog
    return LegacyAnalog(device, config_dir)


def resume_thresholds(backends, config_dir, warn):
    """Apply opted-in settings without interrupting normal Polychromatic startup."""
    for backend in backends:
        if backend.backend_id != "openrazer" or not backend.devman:
            continue
        for device in backend.devman.devices:
            try:
                if device.has("key_thresholds") and not device.has("analog_service"):
                    Thresholds(device, config_dir).reapply()
            except Exception as exc:
                warn("Couldn't restore keyboard thresholds ({0})".format(type(exc).__name__))
