{ inputs, ... }:
{
  perSystem =
    { pkgs, ... }:
    let
      treefmtFormat = inputs.treefmt-nix.lib.evalModule pkgs ./treefmt.nix;
      treefmtLint = inputs.treefmt-nix.lib.evalModule pkgs ./treefmt-lint.nix;

      treefmt = treefmtFormat.config.build.wrapper;
      treefmt-lint = treefmtLint.config.build.wrapper;
    in
    {
      packages.treefmt = treefmt;
      formatter = treefmt;

      packages.treefmt-lint = treefmt-lint;
    };
}
