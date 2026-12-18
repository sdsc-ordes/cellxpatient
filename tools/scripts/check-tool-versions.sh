#!/usr/bin/env bash
# shellcheck disable=SC1091
#
# Check that the formatters and linters used without Nix (uv, npx) have the
# same versions as the ones treefmt uses with Nix. Run it after updating
# tools/nix/flake.lock, pyproject.toml or the prettier version in format.sh.
set -euo pipefail

root_dir=$(git rev-parse --show-toplevel)
cd "$root_dir"

. "tools/ci/general.sh"
if ! command -v "nix" &>/dev/null; then
    ci::print_warning "Nix not installed, aborting." >&2
    exit 0
fi

status=0
verbose=true
[[ ${1:-} == "--quiet" ]] && verbose=false

# Usage: compare <tool> <version with Nix> <version without Nix> <what to update>
compare() {
    if [[ $2 == "$3" ]]; then
        if $verbose; then
            echo "$1 version is congruent in Nix and non Nix dev environment (v$2)"
        fi
    else
        echo "::error::$1 differs: Nix has '$2', without Nix it is '$3'. Update $4."
        status=1
    fi
}

nix_version() { nix eval --raw "$root_dir/tools/nix#$1.version"; }
style() { uv run --quiet --only-group style "$@"; }

compare ruff \
    "$(nix_version ruff)" \
    "$(style ruff --version | awk '{print $2}')" \
    "ruff in pyproject.toml"

# shfmt prints "v3.15.0"; shfmt-py has its own numbering (4.3.0 ships shfmt 3.15.0).
compare shfmt \
    "$(nix_version shfmt)" \
    "$(style shfmt --version | sed 's/^v//')" \
    "shfmt-py in pyproject.toml"

# The shellcheck binary prints several lines, one of them "version: 0.12.0".
compare shellcheck \
    "$(nix_version shellcheck)" \
    "$(style shellcheck --version | sed -n 's/^version: //p')" \
    "shellcheck-py in pyproject.toml"

compare prettier \
    "$(nix_version prettier)" \
    "$(sed -n 's/^prettier_version="\(.*\)"$/\1/p' tools/scripts/format.sh)" \
    "prettier_version in tools/scripts/format.sh"

exit "$status"
