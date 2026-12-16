{ user, escapePercent, term-sessions-mcp }:
{ config, lib, pkgs, ... }:

let
  resident = config.services.connectome;
  cfg = resident.shell;
  token = lib.escapeShellArg "${resident.residentDirectory}/.terminal-token";
  endpoint = {
    SESSION_SERVER_HOST = "127.0.0.1";
    SESSION_SERVER_PORT = toString cfg.port;
  };

  # Read the token only in the two processes that need it. An empty token
  # would silently disable authentication in session-server.
  authenticate = ''
    set -eu
    unset SESSION_SERVER_URL
    SESSION_SERVER_TOKEN=$(<${token})
    if ! [[ $SESSION_SERVER_TOKEN =~ ^[0-9a-f]{64}$ ]]; then
      echo "Invalid Connectome terminal token" >&2
      exit 1
    fi
    export SESSION_SERVER_TOKEN
  '';
  client = pkgs.writeShellScript "terminal-sessions-mcp" ''
    ${authenticate}
    exec ${term-sessions-mcp}/bin/terminal-sessions-mcp
  '';
in
{
  options.services.connectome.shell = {
    enable = lib.mkEnableOption "a private terminal daemon for the resident";
    port = lib.mkOption {
      type = lib.types.ints.between 1 65535;
      default = 3100;
      description = "Loopback port for the terminal daemon.";
    };
    server = lib.mkOption {
      type = lib.types.attrs;
      readOnly = true;
      default = {
        command = "${client}";
        env = endpoint;
      };
      description = "Optional entry for recipe.mcpServers.shell, using the resident’s terminal token at runtime.";
    };
  };

  config = lib.mkIf (resident.enable && cfg.enable) {
    # The daemon owns the PTYs. Restarting the host only replaces its client.
    systemd.services.connectome-terminal = {
      description = "Persistent terminals for the Connectome resident";
      after = [ "systemd-tmpfiles-setup.service" ];
      before = [ "connectome.service" ];
      requiredBy = [ "connectome.service" ];
      wantedBy = lib.optional resident.autoStart "multi-user.target";
      serviceConfig = {
        User = user;
        WorkingDirectory = escapePercent resident.residentDirectory;
        UMask = "0077";
        Restart = "on-failure";
      };
      preStart = ''
        if [[ ! -e ${token} ]]; then
          tmp=$(${pkgs.coreutils}/bin/mktemp .terminal-token.XXXXXXXX)
          trap 'rm -f "$tmp"' EXIT
          ${pkgs.openssl}/bin/openssl rand -hex 32 > "$tmp"
          mv -T "$tmp" ${token}
        fi
      '';
      script = ''
        # Load the NixOS profile before adding extraPackages, so interactive
        # Bash won't reset PATH when it sources /etc/profile in each PTY.
        . /etc/set-environment
        ${lib.optionalString (resident.extraPackages != [ ]) "export PATH=${lib.makeBinPath resident.extraPackages}:$PATH"}
        export SESSION_SERVER_PORT=${endpoint.SESSION_SERVER_PORT}
        ${authenticate}
        exec ${term-sessions-mcp}/bin/session-server --headless --host ${endpoint.SESSION_SERVER_HOST}
      '';
    };
  };
}
