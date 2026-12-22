# Settings shared by the format (treefmt.nix) and lint (treefmt-lint.nix) configs.
{ lib, ... }:
let
  # One glob per line; blank lines and `#` comments are skipped.
  # The file must be tracked by git, or the flake won't see it.
  excludes = lib.filter (line: line != "" && !lib.hasPrefix "#" line) (
    lib.splitString "\n" (builtins.readFile ../../../.formatignore)
  );
in
{
  # Used to find the project root
  projectRootFile = ".git/config";

  settings.global.excludes = excludes;
}
