#!/usr/bin/env bash
# shellcheck disable=SC1091
#
# Formatting.
#
# With Nix: treefmt with the formatters from tools/nix/treefmt.nix (the reference, used in CI).
# Without Nix: the same formatters where possible, pinned by uv.lock (ruff, shfmt)
# and by the version below (prettier). Nix files are not formatted.
set -euo pipefail

prettier_version="3.9.10"

root_dir=$(git rev-parse --show-toplevel)
. "$root_dir/tools/ci/general.sh"

if command -v nix >/dev/null; then
    nix run --accept-flake-config "$root_dir/tools/nix#treefmt" -- "$@"
else
    ci::print_warning "Nix not found: formatting Python using ruff, shell using shfmt and docs with prettier."
    cd "$root_dir"

    uv run --only-group style ruff format

    # Same flags as programs.shfmt in tools/nix/treefmt.nix.
    tools/scripts/shell-files.sh | xargs -0 --no-run-if-empty uv run --only-group style shfmt -w -i 4

    # Passing --ignore-path replaces prettier's defaults, so .gitignore is listed again.
    npx --yes "prettier@$prettier_version" --write --ignore-unknown \
        --ignore-path .gitignore --ignore-path .formatignore .
fi
