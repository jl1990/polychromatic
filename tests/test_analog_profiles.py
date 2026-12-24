# SPDX-License-Identifier: GPL-3.0-or-later
"""Profile tests use an in-memory keyboard and never connect to D-Bus."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from polychromatic.analog_profiles import Thresholds, resume_thresholds


class Keyboard:
    serial = "fake/test"
    mode = "0:0"
    original = {"A": (2.68, 2.41), "S": (2.50, 2.30)}

    def __init__(self):
        self.values = self.original.copy()
        self.writes = []
        self._dbus_interfaces = {"device": SimpleNamespace(getDeviceMode=lambda: self.mode)}

    def has(self, key):
        return key == "key_thresholds"

    def get_key_thresholds(self, key):
        return self.values[key]

    def set_key_thresholds(self, key, press, release):
        self.writes.append(key)
        self.values[key] = (press, release)


def test_temporary_then_restore(tmp_path):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    assert t.apply(["A", "S"], release=2.) == 2
    assert device.values == {"A": (2.68, 2.), "S": (2.50, 2.)}
    assert not t.remembered("A") and t.can_restore("A")
    t.apply(["A"], release=1.98)
    device.values = device.original.copy()
    assert Thresholds(device, tmp_path).reapply() == 0
    assert t.reapply_session() == 2
    assert device.values["A"] == (2.68, 1.98)
    assert t.restore(["A", "S"]) == 2
    assert device.values == device.original
    assert not t.can_restore("A")


def test_remember_and_restore_per_key(tmp_path):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    t.apply(["A", "S"], release=2., remember=True)
    t.apply(["A"], press=2.8, remember=True)
    device.values = device.original.copy()
    t = Thresholds(device, tmp_path)
    assert t.remembered("A")
    assert t.reapply() == 2
    assert device.values == {"A": (2.8, 2.), "S": (2.50, 2.)}
    assert t.restore(["A"]) == 1
    assert device.values["A"] == device.original["A"]
    assert t.remembered("S") and not t.remembered("A")
    t.apply(["S"], release=2., remember=False)
    assert Thresholds(device, tmp_path).reapply() == 0


def test_autostart_is_opt_in_and_isolated(tmp_path):
    device = Keyboard()
    backend = SimpleNamespace(backend_id="openrazer", devman=SimpleNamespace(devices=[device]))
    log = Mock()
    resume_thresholds([backend], tmp_path, log)
    assert not device.writes
    Thresholds(device, tmp_path).apply(["A"], release=2., remember=True)
    profile = next(tmp_path.rglob("*.json"))
    assert device.serial not in str(profile) and device.serial not in profile.read_text()
    device.values = device.original.copy()
    device.serial = "other"
    resume_thresholds([backend], tmp_path, log)
    assert device.values == device.original
    device.serial = "fake/test"
    resume_thresholds([backend], tmp_path, log)
    assert device.values["A"] == (2.68, 2.)
    profile.write_text(json.dumps({"unknown": True}))
    with pytest.raises(ValueError):
        Thresholds(device, tmp_path).reapply()
    resume_thresholds([backend], tmp_path, log)
    log.assert_called_once()


def test_transfer_failure_rolls_back(tmp_path):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    write = device.set_key_thresholds

    def fail(key, press, release):
        write(key, press, release)
        if key == "S" and release == 2.:
            raise OSError("USB error")

    device.set_key_thresholds = fail
    with pytest.raises(OSError):
        t.apply(["A", "S"], release=2., remember=True)
    assert device.values == device.original
    assert not t.remembered("A")


def test_invalid_or_busy(tmp_path):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    with pytest.raises(ValueError):
        t.apply(["A", "S"], release=2.44)
    assert not device.writes
    device.mode = "3:0"
    with pytest.raises(RuntimeError):
        t.apply(["A"], release=2.)
    assert not device.writes


def test_bad_saved_values_do_not_reach_device(tmp_path):
    device = Keyboard()
    Thresholds(device, tmp_path).apply(["A"], release=2., remember=True)
    path = next(tmp_path.rglob("*.json"))
    doc = json.loads(path.read_text())
    doc["saved"]["A"] = [2.4, 2.5]
    path.write_text(json.dumps(doc))
    device.writes.clear()
    with pytest.raises(ValueError):
        Thresholds(device, tmp_path).reapply()
    assert not device.writes


def test_file_failure_rolls_back(tmp_path, monkeypatch):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    monkeypatch.setattr("os.replace", Mock(side_effect=OSError("disk full")))
    with pytest.raises(OSError):
        t.apply(["A"], release=2., remember=True)
    assert device.values == device.original
    assert not t.remembered("A")


def test_reapplying_same_quantized_depth_skips_usb_write(tmp_path):
    device = Keyboard()
    t = Thresholds(device, tmp_path)
    t.apply(["A"], release=2., remember=True)
    device.values["A"] = (2.6776470588235295, 2.0023529411764707)
    device.writes.clear()
    t.reapply()
    assert device.writes == []
