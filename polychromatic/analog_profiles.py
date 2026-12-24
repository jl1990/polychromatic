# SPDX-License-Identifier: GPL-3.0-or-later
"""Per-device working thresholds and optional login settings for OpenRazer."""

import hashlib
import json
import math
import os
import tempfile
from contextlib import ExitStack
from pathlib import Path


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
        with tempfile.NamedTemporaryFile(mode="w", dir=self.path.parent, delete=False, encoding="utf-8") as tmp:
            try:
                json.dump(data, tmp, sort_keys=True, indent=2)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, self.path)
            finally:
                if os.path.exists(tmp.name):
                    os.unlink(tmp.name)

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


def resume_thresholds(backends, config_dir, warn):
    """Apply opted-in settings without interrupting normal Polychromatic startup."""
    for backend in backends:
        if backend.backend_id != "openrazer" or not backend.devman:
            continue
        for device in backend.devman.devices:
            try:
                if device.has("key_thresholds"):
                    Thresholds(device, config_dir).reapply()
            except Exception as exc:
                warn("Couldn't restore keyboard thresholds ({0})".format(type(exc).__name__))
