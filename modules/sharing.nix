{ user }:
{ config, lib, pkgs, ... }:

let
  cfg = config.services.connectome.sharing;
  inherit (cfg) operator;
  base = "/var/lib/connectome-shares";
  projects = "${base}/projects";
  share = pkgs.writeShellApplication {
    name = "connectome-share";
    runtimeInputs = [ pkgs.acl pkgs.util-linux pkgs.coreutils ];
    text = ''
      exec ${pkgs.python3}/bin/python3 -I ${./connectome-share.py} \
        ${lib.escapeShellArgs [ operator user projects ]} "$@"
    '';
  };
  trust = "/etc/connectome/sharing.gitconfig";
in
{
  options.services.connectome.sharing = {
    enable = lib.mkEnableOption "sharing local directories with the resident";
    operator = lib.mkOption {
      type = lib.types.nullOr (lib.types.strMatching "[a-zA-Z_][a-zA-Z0-9_-]*");
      default = null;
      description = "Existing login account that runs connectome-share.";
    };
    mount = lib.mkOption {
      type = lib.types.attrs;
      readOnly = true;
      default = {
        name = "projects";
        path = projects;
        mode = "read-write";
        backend = "direct";
        watch = "never";
      };
      description = "Optional entry for recipe.modules.workspace.mounts.";
    };
  };

  config = lib.mkIf (config.services.connectome.enable && cfg.enable) {
    assertions = [{
      assertion = operator != null && operator != user && config.users.users.${operator}.isNormalUser;
      message = "Set services.connectome.sharing.operator to a separate existing login account.";
    }];

    users.users.${operator}.packages = [ share ];
    systemd.tmpfiles.rules = [
      "d ${base} 0710 root root -"
      "a ${base} - - - - u::rwx,u:${operator}:--x,u:${user}:--x,g::---,m::--x,o::---"
      "d ${projects} 0750 root root -"
      "a ${projects} - - - - u::rwx,u:${operator}:r-x,u:${user}:r-x,g::---,m::r-x,o::---"
    ];

    # A dedicated include separates our trust from the resident's own entries.
    # Removing it from /etc also makes a leftover reference inert after a reboot.
    environment.etc."connectome/sharing.gitconfig".text = ''
      [safe]
          directory = ${projects}/*
    '';
    systemd.services.connectome-sharing = {
      description = "Configure Git trust for the Connectome resident";
      wantedBy = [ "multi-user.target" ];
      requiredBy = [ "connectome.service" ];
      before = [ "connectome.service" ];
      after = [ "systemd-tmpfiles-setup.service" ];
      serviceConfig = {
        Type = "oneshot";
        User = user;
        RemainAfterExit = true;
      };
      path = [ pkgs.git ];
      script = ''
        git config --file "$HOME/.gitconfig" --fixed-value --replace-all include.path ${trust} ${trust}
      '';
      preStop = ''
        git config --file "$HOME/.gitconfig" --fixed-value --unset-all include.path ${trust} || test "$?" = 5
      '';
    };
  };
}
