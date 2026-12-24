# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise the GTK adapter without a display, D-Bus service or keyboard."""
from unittest.mock import Mock

import pytest

from polychromatic.analog_tray import AnalogTray


@pytest.fixture
def tray():
    renderer = Mock()
    renderer.create_submenu.side_effect = lambda *a: (Mock(), Mock())
    renderer.create_menu_item.side_effect = lambda *a: Mock()
    return AnalogTray(renderer, Mock(), lambda text: text, Mock())


def keyboard():
    device = Mock()
    device.has.side_effect = lambda key: key == 'analog_service'
    api = device.analog
    api.info.return_value = {'features': ['signals']}
    api.status.return_value = {'active': False}
    return device


def test_attach_only_single_supported_keyboard(tray):
    other = Mock()
    other.has.return_value = False
    tray.bind([other])
    assert not tray.api
    tray.bind([keyboard(), keyboard()])
    assert not tray.api
    device = keyboard()
    tray.bind([other, device])
    assert tray.api is device.analog
    assert device.analog.subscribe.call_count == 1
    tray.loop.timeout_add_seconds.assert_not_called()


@pytest.mark.parametrize('mode', ['rapid', 'drive', 'stick'])
def test_modes_and_token_safe_stop(tray, mode):
    device = keyboard()
    api = device.analog
    tray.bind([device])
    api.status.return_value = {'active': True, 'mode': mode, 'session': 'A'}
    tray.start(None, mode)
    api.start.assert_called_once_with({'mode': mode, 'seconds': 600})
    tray.stop_item.set_sensitive.assert_called_with(True)
    for button in tray.starts:
        button.set_sensitive.assert_called_with(False)
    tray.start(None, mode)
    assert api.start.call_count == 1
    api.status.return_value = {'active': True, 'mode': 'rapid', 'session': 'B'}
    api.stop.return_value = False
    tray.stop(None)
    api.stop.assert_called_once_with('A')
    assert tray.session == 'B'


def test_ignore_telemetry_and_detached_callbacks(tray):
    device = keyboard()
    tray.bind([device])
    api = device.analog
    update = api.subscribe.call_args.args[0]
    state = {'active': True, 'mode': 'rapid', 'session': 'A', 'options': {'calibrate': 'A'}}
    update(state)
    tray.renderer.set_analog_label.assert_called_with('Calibration')
    tray.renderer.reset_mock()
    update(dict(state, depths={'A': 42}))
    tray.renderer.set_analog_label.assert_not_called()
    update(None)
    assert not tray.api
    api.subscribe.return_value.assert_called_once_with()
    tray.bind([keyboard()])
    update(state)
    assert not tray.session
    tray.close()
    tray.close()
    api.stop.assert_not_called()


def test_legacy_releases_slow_timer_without_stopping_session(tray):
    device = keyboard()
    device.analog.info.return_value = {}
    tray.bind([device])
    device.analog.subscribe.assert_not_called()
    assert tray.loop.timeout_add_seconds.call_args.args[0] >= 3
    tray.close()
    tray.loop.source_remove.assert_called_once_with(tray.loop.timeout_add_seconds.return_value)
    device.analog.stop.assert_not_called()


def test_disappearing_device_and_error_handling(tray):
    device = keyboard()
    device.analog.status.side_effect = RuntimeError('gone')
    tray.bind([device])
    assert not tray.api
    device.analog.subscribe.return_value.assert_called_once_with()
    tray.start(None, 'drive')
    device.analog.start.assert_not_called()


def test_failed_command_does_not_leave_stale_active_label(tray):
    device = keyboard()
    tray.bind([device])
    device.analog.start.side_effect = RuntimeError('driver busy')
    tray.start(None, 'drive')
    tray.renderer.open_dialog.assert_called_once()
    assert not tray.session


def test_hotplug_events_are_coalesced_and_cancelled(tray):
    bus = Mock()
    discover = Mock(return_value=[keyboard()])
    tray.watch(bus, discover)
    assert bus.add_signal_receiver.call_count == 3
    device_added = bus.add_signal_receiver.call_args_list[0].args[0]
    device_added()
    device_added()
    assert tray.loop.timeout_add.call_count == 1
    assert not tray.loop.timeout_add.call_args.args[1]()
    discover.assert_called_once_with()
    assert tray.api is discover.return_value[0].analog
    on_owner = bus.add_signal_receiver.call_args_list[-1].args[0]
    on_owner('org.razer', 'previous', '')
    assert not tray.api
    assert tray.loop.timeout_add.call_count == 1
    on_owner('org.razer', '', 'next')
    assert tray.loop.timeout_add.call_count == 2
    tray.close()
    tray.loop.source_remove.assert_called_once()
    bus.close.assert_called_once()


def test_summary_subscription_avoids_receiving_key_depths(tray):
    device = keyboard()
    tray.bind([device])
    subscription = device.analog.subscribe.call_args
    assert subscription.kwargs == {'summary': True}
    device.analog.status.assert_called_once_with(summary=True)
    subscription.args[0](dict(active=True, mode='rapid', session='A', calibrating=True))
    tray.renderer.set_analog_label.assert_called_with('Calibration')


def test_failed_subscription_falls_back_to_legacy_timer(tray):
    device = keyboard()
    device.analog.subscribe.side_effect = RuntimeError('No event subscription')
    tray.bind([device])
    assert tray.api is device.analog
    assert tray.loop.timeout_add_seconds.call_args.args[0] >= 3
