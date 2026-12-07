{
  description = "Official tool releases packaged for Nix by Engimatic Systems";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  outputs =
    { self, nixpkgs }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      codex = pkgs.callPackage ./codex.nix { };
      connectome-host = pkgs.callPackage ./connectome-host { };
      connectomeModule = import ./modules/connectome.nix { inherit connectome-host; };
      pi = pkgs.callPackage ./pi.nix { };
      herdr-core = pkgs.callPackage ./herdr-core.nix { };
      herdr-app = pkgs.callPackage ./herdr-app.nix { inherit herdr-core; };
    in
    {
      nixosModules.connectome = connectomeModule;

      packages.${system} = {
        inherit codex connectome-host pi herdr-app herdr-core;
        default = codex;
      };

      # Building the package runs its offline installation checks.
      checks.${system} = {
        inherit codex connectome-host pi herdr-app herdr-core;
        connectome-residents = pkgs.testers.runNixOSTest (import ./tests/connectome-residents.nix {
          inherit connectomeModule connectome-host;
        });
        updater = pkgs.runCommand "release-updater-checks" { nativeBuildInputs = [ pkgs.python3 ]; } ''
          export PYTHONDONTWRITEBYTECODE=1
          cp -r ${./scripts} scripts
          cp -r ${./tests} tests
          python -m unittest discover -s tests -v
          touch "$out"
        '';
      };
    };
}
