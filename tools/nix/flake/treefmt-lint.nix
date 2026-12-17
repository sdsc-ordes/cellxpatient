# Linters run through treefmt, so they get the same file selection and excludes
# as the formatters. Called by tools/scripts/lint.sh when Nix is available.
{ pkgs, ... }:
{
  imports = [ ./treefmt-common.nix ];

  # Shell.
  programs.shellcheck.enable = true;

  # Python
  programs.ruff-check.enable = true;
}
