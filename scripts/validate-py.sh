#!/usr/bin/env bash
#
# Use pylint to validate Python files for errors.
#

# When running in CI, use virtual environment
if [[ -d venv ]]; then
    source venv/bin/activate
fi

# Resolve backends/openrazer.py inside Polychromatic, not as the OpenRazer client.
pylint --source-roots=. --errors-only \
    --disable="relative-beyond-top-level" \
    --disable="no-name-in-module" \
    --disable="possibly-used-before-assignment" \
    polychromatic-cli \
    polychromatic-controller \
    polychromatic-helper \
    polychromatic-tray-applet \
    polychromatic/*/*.py \
    polychromatic/*.py
exit "${?}"
