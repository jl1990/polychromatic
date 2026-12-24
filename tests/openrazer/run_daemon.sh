#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Run only against the requested checkout, on a private session bus.
set -euo pipefail
src=$(realpath "${1:-${OPENRAZER_SRC:?Specify an OpenRazer checkout}}")
cd "$(dirname "$0")/../.."
test -f "$src/scripts/create_fake_device.py"
export PYTHONPATH="$PWD:$src/pylib:$src/daemon"
umask 077
work=$(mktemp -d)
trap 'chmod -R u+w "$work"; rm -rf -- "$work"' EXIT
export HOME="$work" XDG_CONFIG_HOME="$work/config" XDG_CACHE_HOME="$work/cache"
export XDG_DATA_HOME="$work/data" XDG_RUNTIME_DIR="$work/run" XDG_STATE_HOME="$work/state"
mkdir "$work"/{devices,logs,run,config,cache,data,state}
mkdir "$XDG_CONFIG_HOME/openrazer"
cp "$src/daemon/resources/razer.conf" "$XDG_CONFIG_HOME/openrazer/razer.conf"

dbus-run-session -- bash -eu -s -- "$src" "$work" <<'SESSION'
src=$1
work=$2
python3 -u "$src/scripts/create_fake_device.py" --dest "$work/devices" --non-interactive --all > "$work/devices.log" &
fleet=$!
trap 'kill "$fleet" ${daemon:+"$daemon"} 2>/dev/null || true; wait || true' EXIT
for i in {1..200}; do
    kill -0 "$fleet"
    grep -q 'Device test directory:' "$work/devices.log" && break
    sleep .1
done
grep -q 'Device test directory:' "$work/devices.log"
python3 "$src/daemon/run_openrazer_daemon.py" -F --run-dir "$work/run" --log-dir "$work/logs" --test-dir "$work/devices" &
daemon=$!
for i in {1..200}; do
    kill -0 "$daemon"
    if dbus-send --session --print-reply --dest=org.freedesktop.DBus /org/freedesktop/DBus org.freedesktop.DBus.NameHasOwner string:org.razer | grep -q "boolean true"; then
        OPENRAZER_TEST_DEVICES="$work/devices" python3 tests/openrazer/openrazer_test.py
        exit
    fi
    sleep .1
done
echo 'Timed out waiting for the simulated daemon' >&2
exit 1
SESSION
