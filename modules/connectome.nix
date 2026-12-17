{ connectome-host, term-sessions-mcp }:
{ config, lib, pkgs, utils, ... }:

let
  inherit (lib) mkOption types;
  cfg = config.services.connectome;
  user = if cfg.user == null then "connectome" else cfg.user;
  account = config.users.users.${user};
  packages = [ connectome-host ] ++ cfg.extraPackages;
  json = pkgs.formats.json { };
  recipe = json.generate "connectome-recipe.json" cfg.recipe;
  escapePercent = lib.replaceStrings [ "%" ] [ "%%" ];
in
{
  imports = [
    (import ./sharing.nix { inherit user; })
    (import ./shell.nix { inherit user escapePercent term-sessions-mcp; })
  ];

  options.services.connectome = {
    enable = lib.mkEnableOption "a headless Connectome resident";
    user = mkOption {
      type = types.nullOr types.str;
      default = null;
      description = "Existing Unix account. By default the module creates connectome.";
    };
    createUser = mkOption {
      type = types.bool;
      default = cfg.user == null;
      defaultText = lib.literalExpression "config.services.connectome.user == null";
      description = "Manage the account, its private home and its login packages.";
    };
    residentDirectory = mkOption {
      type = types.strMatching "/.*";
      default = "${account.home}/resident";
      defaultText = "The selected user's configured home plus /resident";
      description = "Private working directory containing the resident's data directory.";
    };
    recipe = mkOption {
      type = json.type;
      default = null;
      description = ''
        Connectome recipe serialized to a store file. Supply credentials at
        runtime. The host validates the contents and keeps state in DATA_DIR.
      '';
    };
    extraPackages = mkOption {
      type = types.listOf types.package;
      default = [ ];
      description = "Packages available to the service and to its managed login account.";
    };
    autoStart = mkOption {
      type = types.bool;
      default = true;
      description = "Start the resident at boot.";
    };
  };

  config = lib.mkIf cfg.enable {
    assertions = [{
      assertion = cfg.recipe != null;
      message = "Set services.connectome.recipe when enabling Connectome.";
    }];

    users.users.${user} = lib.mkIf cfg.createUser {
      isNormalUser = true;
      homeMode = "0700";
      inherit packages;
    };

    systemd.tmpfiles.settings.connectome."${escapePercent cfg.residentDirectory}".d = {
      mode = "0700";
      inherit user;
      group = account.group;
    };

    systemd.services.connectome = {
      description = "Connectome resident";
      wantedBy = lib.optional cfg.autoStart "multi-user.target";
      after = [ "network-online.target" "systemd-tmpfiles-setup.service" ];
      wants = [ "network-online.target" ];
      path = packages;
      environment.DATA_DIR = "${cfg.residentDirectory}/data";
      serviceConfig = {
        User = user;
        WorkingDirectory = escapePercent cfg.residentDirectory;
        UMask = "0077";
        # Connectome exits with EX_TEMPFAIL after a lifecycle--restart request.
        RestartForceExitStatus = "75";
        ExecStart = utils.escapeSystemdExecArgs [
          "${connectome-host}/bin/connectome-host" recipe "--headless"
        ];
      };
    };
  };
}
