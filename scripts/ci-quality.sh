#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Use an absolute PYTHONPATH to the OpenRazer fork's pylib and daemon trees.
set -euo pipefail

cd "$(dirname "$0")/.."
scripts/validate-json.py
scripts/validate-py.sh
scripts/validate-qss.py

# The older validator wrappers discard the validators' exit codes.
appstreamcli validate --no-net sources/*.metainfo.xml.in
desktop-file-validate sources/launchers/*.desktop

# Both generators rewrite sources. Keep generated manuals and catalogs out of
# the checkout used to test and package the committed translations.
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
git ls-files -z -- man locale data/qt sources scripts polychromatic 'polychromatic-*' |
    tar --null -T - -cf - | tar -xf - -C "$work"
cd "$work"
scripts/validate-scdoc.sh
bash -e scripts/create-locales.sh
msgcmp --use-untranslated --no-fuzzy-matching locale/polychromatic.pot locale/es.po
