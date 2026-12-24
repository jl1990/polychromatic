#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Change this baseline only after integrating and testing a new upstream commit.
set -euo pipefail

baseline=2720328887fdb67135dc62a753846ce03b1f6bda
repository=https://github.com/polychromatic/polychromatic
ref=refs/heads/master

# Stay outside any checkout, with no inherited Git credentials or URL rewrites.
cd /
if ! reply=$(env -i PATH="$PATH" GIT_CONFIG_NOSYSTEM=1 GIT_CONFIG_GLOBAL=/dev/null \
    GIT_HTTP_USER_AGENT=agent-client GIT_TERMINAL_PROMPT=0 \
    timeout 35s git ls-remote --exit-code --refs "$repository.git" "$ref"); then
    echo 'Could not query upstream.' >&2
    exit 1
fi

tip=${reply%%$'\t'*}
if [[ ! $tip =~ ^[0-9a-f]{40}$ || $reply != "$tip"$'\t'"$ref" ]]; then
    echo 'Unexpected upstream response.' >&2
    exit 1
fi

if [[ ${1:-} = --url ]]; then
    if [[ $tip != "$baseline" ]]; then
        echo "$repository/compare/$baseline...$tip"
    fi
elif [[ $tip = "$baseline" ]]; then
    echo "The polychromatic upstream base is up to date at \`$tip\`."
else
    echo "Upstream differs from the polychromatic base. [Review changes]($repository/compare/$baseline...$tip)."
fi
