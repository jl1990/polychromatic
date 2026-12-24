#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Usage: scripts/build-analog-debs.sh OUTPUT_DIR [VERSION]
# Run in a Git checkout with the dependencies in debian/control installed.
set -euo pipefail

if (( $# < 1 || $# > 2 )); then
    echo "Usage: $0 OUTPUT_DIR [VERSION]" >&2
    exit 2
fi
root=$(cd "$(dirname "$0")/.." && pwd)
out=$(realpath -m -- "$1")
cd "$root"
# The timestamp orders snapshots even when the upstream changelog lags stable.
version=${2-0.9.8+git$(git log -1 --format=%ct).analog3.g$(git rev-parse --short=8 HEAD)}
if [[ ! $version =~ ^[0-9]+([.][0-9]+)*([+][a-z0-9]+([.][a-z0-9]+)*)?$ ]]; then
    echo "Invalid snapshot version: $version" >&2
    exit 2
fi
if [[ -e "$out" && ( ! -d "$out" || -n $(ls -A -- "$out") ) ]]; then
    echo "Please use a new or empty output directory." >&2
    exit 2
fi
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
src="$work/polychromatic"
mkdir "$src"
# Include local edits, but never caches, ignored settings or the Git database.
git ls-files --cached --others --exclude-standard -z |
    tar --null -T - -cf - | tar -xf - -C "$src"
export SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)
cd "$src"
sed -i "1s/^polychromatic ([^)]*)/polychromatic ($version)/" debian/changelog

dpkg-buildpackage -us -uc -b

packages=("$work"/*.deb)
for package in "${packages[@]}"; do
    test "$(dpkg-deb -f "$package" Version)" = "$version"
done
mkdir -p -- "$out"
cp -- "${packages[@]}" "$out"
(cd "$out" && sha256sum ./*.deb > SHA256SUMS)
echo "Built polychromatic $version in $out"
