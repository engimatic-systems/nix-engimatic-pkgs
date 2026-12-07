{ connectome-host }:
{ config, lib, utils, ... }:

let
  inherit (lib) mkOption types;
  users = config.users.users;
  unitName = name: if name == "connectome" then name else "connectome-${name}";
  account = name: resident: if resident.user == null then unitName name else resident.user;
  packages = resident: [ connectome-host ] ++ resident.extraPackages;
  escapePercent = lib.replaceStrings [ "%" ] [ "%%" ];
  residentType = types.submodule ({ name, config, ... }: {
    options = {
      user = mkOption {
        type = types.nullOr types.str;
        default = null;
        description = "Unix account to run as. The default uses the unit name.";
      };
      createUser = mkOption {
        type = types.bool;
        default = config.user == null;
        defaultText = lib.literalExpression "user == null";
        description = "Manage the account, its private home and its login packages.";
      };
      residentDirectory = mkOption {
        type = types.strMatching "/.*";
        default = "${users.${account name config}.home}/resident";
        defaultText = "The selected user's configured home plus /resident";
        description = "Private working directory containing this resident's data directory.";
      };
      recipeFile = mkOption {
        type = types.strMatching "/.*";
        default = "${config.residentDirectory}/recipe.json";
        defaultText = "recipe.json in the resident directory";
        description = "Absolute runtime path to the Connectome recipe.";
      };
      extraPackages = mkOption {
        type = types.listOf types.package;
        default = [ ];
        description = "Packages available to the service and to its managed login account.";
      };
      autoStart = mkOption {
        type = types.bool;
        default = true;
        description = "Start this resident at boot when its recipe exists.";
      };
    };
  });
  residents = config.services.connectome.residents;
  managed = lib.filterAttrs (_: resident: resident.createUser) residents;
in
{
  options.services.connectome.residents = mkOption {
    type = types.attrsOf residentType;
    default = { };
    description = "Named headless Connectome residents. Each recipe configures its own listener.";
  };

  config = {
    assertions = [{
      assertion = lib.allUnique (map (resident: resident.residentDirectory) (lib.attrValues residents));
      message = "Each Connectome resident must have its own residentDirectory.";
    }];
    users.users = lib.mapAttrs' (name: resident:
      lib.nameValuePair (account name resident) {
        isNormalUser = true;
        homeMode = "0700";
        packages = packages resident;
      }
    ) managed;

    systemd.tmpfiles.settings = lib.mapAttrs' (name: resident:
      let user = account name resident; in
      lib.nameValuePair (unitName name) {
        "${escapePercent resident.residentDirectory}".d = {
          mode = "0700";
          inherit user;
          group = users.${user}.group;
        };
      }
    ) residents;

    systemd.services = lib.mapAttrs' (name: resident:
      lib.nameValuePair (unitName name) {
        description = "Connectome resident ${name}";
        wantedBy = lib.optional resident.autoStart "multi-user.target";
        after = [ "network-online.target" "systemd-tmpfiles-setup.service" ];
        wants = [ "network-online.target" ];
        path = packages resident;
        environment.DATA_DIR = "${resident.residentDirectory}/data";
        unitConfig.ConditionPathExists = escapePercent resident.recipeFile;
        serviceConfig = {
          User = account name resident;
          WorkingDirectory = escapePercent resident.residentDirectory;
          UMask = "0077";
          ExecStart = utils.escapeSystemdExecArgs [
            "${connectome-host}/bin/connectome-host" resident.recipeFile "--headless"
          ];
        };
      }
    ) residents;
  };
}
