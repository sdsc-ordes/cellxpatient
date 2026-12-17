# Formatters only: everything here rewrites files and is safe to run anytime.
# Linters live in treefmt-lint.nix and tools/scripts/lint.sh.
{ pkgs, ... }:
{
  imports = [ ./treefmt-common.nix ];

  # Markdown, JSON, YAML, etc.
  programs.prettier.enable = true;

  # Python
  programs.ruff-format.enable = true;

  # Shell.
  programs.shfmt = {
    enable = true;
    indent_size = 4;
  };

  # Nix.
  programs.nixfmt.enable = true;
}
