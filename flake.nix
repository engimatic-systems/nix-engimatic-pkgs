{
  description = "Official tool releases packaged for Nix by Engimatic Systems";

  inputs.nixpkgs.url = "github:NixOS/nixpkgs/nixos-26.05";

  inputs.connectome-tui.url = "github:engimatic-systems/connectome-tui/v0.1.0";

  outputs =
    { self, nixpkgs, connectome-tui }:
    let
      system = "x86_64-linux";
      pkgs = import nixpkgs { inherit system; };
      codex = pkgs.callPackage ./codex.nix { };
      connectome-host = pkgs.callPackage ./connectome-host { };
      term-sessions-mcp = pkgs.callPackage ./term-sessions-mcp { };
      connectomeModule = import ./modules/connectome.nix { inherit connectome-host term-sessions-mcp; };
      pi = pkgs.callPackage ./pi.nix { };
      herdr-core = pkgs.callPackage ./herdr-core.nix { };
      herdr-app = pkgs.callPackage ./herdr-app.nix { inherit herdr-core; };
    in
    {
      nixosModules.connectome = connectomeModule;

      packages.${system} = {
        inherit codex connectome-host term-sessions-mcp pi herdr-app herdr-core;
        connectome-tui = connectome-tui.packages.${system}.default;
        default = codex;
      };

      # Building the package runs its offline installation checks.
      checks.${system} = {
        inherit codex connectome-host term-sessions-mcp pi herdr-app herdr-core;
        inherit (self.packages.${system}) connectome-tui;
        connectome-residents = pkgs.testers.runNixOSTest (import ./tests/connectome-residents.nix {
          inherit connectomeModule connectome-host;
        });
        connectome-sharing = pkgs.testers.runNixOSTest (import ./tests/connectome-sharing.nix {
          inherit connectomeModule;
        });
        connectome-shell = pkgs.testers.runNixOSTest (import ./tests/connectome-shell.nix {
          inherit connectomeModule;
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
