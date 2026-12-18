#!/usr/bin/env bash
#
# Print the tracked shell scripts (NUL-separated) for shfmt and shellcheck,
# minus the paths in .formatignore.
# Matches the shfmt/shellcheck includes of treefmt-nix, for use without Nix.
set -euo pipefail

root_dir=$(git rev-parse --show-toplevel)
cd "$root_dir"

pathspecs=('*.sh' '*.bash' '*.envrc' '*.envrc.*' '.githooks/*')
while IFS= read -r pattern || [[ -n $pattern ]]; do
    pattern=${pattern%$'\r'}
    [[ -z $pattern || $pattern == \#* ]] && continue
    pathspecs+=(":(exclude,glob)$pattern")
done <.formatignore

git ls-files -z -- "${pathspecs[@]}"
