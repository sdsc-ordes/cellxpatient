#!/usr/bin/env bash
# shellcheck disable=SC1091
#
# Linting: Python (ruff check --fix), shell scripts (shellcheck) and the frontend (eslint --fix).
#
# Works with or without Nix and versions are pinned in lockfiles
set -euo pipefail

root_dir=$(git rev-parse --show-toplevel)
. "$root_dir/tools/ci/general.sh"
cd "$root_dir"

# Run every linter, even if an earlier one fails, so one run shows all problems.
status=0

if command -v nix >/dev/null; then
    # --no-cache: always check every file, not only the ones changed since the last run.
    nix run --accept-flake-config "$root_dir/tools/nix#treefmt-lint" -- --no-cache "$@" || status=1
else
    # Shell linting
    tools/scripts/shell-files.sh | xargs -0 --no-run-if-empty uv run --only-group style shellcheck || status=1

    # Python linting, avoid downloading full project dep
    uv run --only-group style ruff check --fix || status=1
fi

# Frontend linting
(cd frontend && npm run lint -- --fix) || status=1

exit "$status"
