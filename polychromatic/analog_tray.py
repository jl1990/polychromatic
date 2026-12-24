# SPDX-License-Identifier: GPL-3.0-or-later
"""Analog quick actions. The OpenRazer service owns the session and all input."""

from contextlib import suppress


class AnalogTray:
    """One menu for the single keyboard supported by the mapper."""

    def __init__(self, renderer, root, translate, loop):
        self.renderer, self._, self.loop = renderer, translate, loop
        self.api = self.bus = self.unsubscribe = None
        self.poll_timer = self.reload_timer = None
        self.session = ''
        self.display = None
        _ = translate
        self.names = {'stick': _('Joystick'), 'drive': _('Driving'), 'rapid': _('Rapid Trigger')}
        menu, self.item = renderer.create_submenu(_('Analog modes'), True)
        self.item.set_no_show_all(True)
        self.item.hide()
        renderer.add_menu_item(root, self.item)
        renderer.create_menu_item(menu, _('Defaults · 10 minutes'), False)
        self.starts = [renderer.create_menu_item(menu, title, False, self.start, mode)
                       for mode, title in self.names.items()]
        renderer.create_seperator(menu)
        self.stop_item = renderer.create_menu_item(menu, _('Stop session'), False, self.stop)
        renderer.create_menu_item(menu, _('Left Ctrl + left Alt + Esc to stop'), False)

    def watch(self, bus, discover):
        """Refresh device references on hotplug or daemon replacement."""
        self.bus = bus
        self.discover = discover
        for signal in ('device_added', 'device_removed'):
            bus.add_signal_receiver(self._schedule, signal_name=signal, dbus_interface='razer.devices',
                                    path='/org/razer', bus_name='org.razer')
        bus.add_signal_receiver(self._owner_changed, signal_name='NameOwnerChanged',
                                dbus_interface='org.freedesktop.DBus', arg0='org.razer',
                                bus_name='org.freedesktop.DBus', path='/org/freedesktop/DBus')

    def _owner_changed(self, name, previous, current):
        self._detach()
        self._cancel_reload()
        if current:
            self._schedule()

    def _schedule(self):
        if self.bus and not self.reload_timer:
            self.reload_timer = self.loop.timeout_add(500, self._reload)

    def _cancel_reload(self):
        if self.reload_timer:
            self.loop.source_remove(self.reload_timer)
            self.reload_timer = None

    def _reload(self):
        self.reload_timer = None
        try:
            self.bind(self.discover())
        except Exception:
            # The daemon can disappear between device_added and discovery.
            self._detach()
        return False

    def bind(self, devices):
        self._detach()
        try:
            supported = [d for d in devices if d and d.has('analog_service')]
            if len(supported) != 1:
                return
            api = self.api = supported[0].analog
            if 'signals' in api.info().get('features', ()) and hasattr(api, 'subscribe'):
                # This menu never needs individual depths, timings or key identities.
                with suppress(Exception):
                    self.unsubscribe = api.subscribe(lambda state: self._update(api, state), summary=True)
            if not self.unsubscribe:
                # Also support the older preview and unavailable signal transport.
                self.poll_timer = self.loop.timeout_add_seconds(3, self._refresh)
            self._refresh()
        except Exception:
            self._detach()

    def _refresh(self):
        if self.api:
            try:
                state = self.api.status(summary=True) if self.unsubscribe else self.api.status()
                self._update(self.api, state)
            except Exception:
                self._detach()
        return self.api is not None

    def _update(self, api, state):
        if api is not self.api:
            return
        if state is None:
            self._detach()
            return
        active = state['active']
        self.session = state['session'] if active else ''
        calibration = state.get('calibrating') or bool(state.get('options', {}).get('calibrate'))
        display = active, state.get('mode'), calibration
        if self.display == display:
            return  # Ignore depth and statistics notifications.
        self.display = display
        label = self._('Typing')
        if active:
            label = self._('Calibration') if calibration else self.names.get(state['mode'], self._('Analog modes'))
        self.item.set_label(self._('Analog modes · {0}').format(label))
        self.item.show()
        self.renderer.set_analog_label(label if active else '')
        self.stop_item.set_sensitive(active)
        for button in self.starts:
            button.set_sensitive(not active)

    def start(self, item, mode):
        if self.api and not self.session:
            self._command(self.api.start, {'mode': mode, 'seconds': 600})

    def stop(self, item):
        if self.api and self.session:
            self._command(self.api.stop, self.session)

    def _command(self, method, argument):
        try:
            method(argument)
        except Exception:
            self.renderer.open_dialog(self._('Analog session failed'),
                                      self._('Check the OpenRazer service and reconnect the keyboard.'))
        self._refresh()

    def _detach(self):
        self.api = self.display = None
        self.session = ''
        self.item.hide()
        self.renderer.set_analog_label('')
        if self.unsubscribe:
            with suppress(Exception):
                self.unsubscribe()
            self.unsubscribe = None
        if self.poll_timer:
            self.loop.source_remove(self.poll_timer)
            self.poll_timer = None

    def close(self):
        """Release only tray resources. A running session survives tray exit."""
        self._cancel_reload()
        self._detach()
        if self.bus:
            self.bus.close()
            self.bus = None
