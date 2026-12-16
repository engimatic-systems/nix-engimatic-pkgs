# Configure Connectome on NixOS

The [NixOS module](../modules/connectome.nix) runs one headless resident
per machine. NixOS provides the account, service and optional local tools.
The recipe selects the capabilities the resident can use.

## Declare a resident

[Add the flake input](../README.md#consume-from-nixos), then import the
module and supply a recipe. This example runs a mock agent offline.

```nix
{
  imports = [ engimatic-pkgs.nixosModules.connectome ];
  services.connectome = {
    enable = true;
    recipe = {
      name = "Local test";
      agent = { name = "agent"; provider = "mock"; systemPrompt = "Echo."; };
      modules.webui = false;
    };
  };
}
```

To keep the recipe in a separate file, replace the inline assignment
with `recipe = builtins.fromJSON (builtins.readFile ./recipe.json);`.

Nix writes the recipe as JSON in the world-readable Nix store. Keep
credentials out of the declaration and supply them to the resident at
runtime. Connectome validates the recipe. Use absolute paths for files the
host resolves relative to the recipe file.

## Run the service

The service creates the `connectome` account with a private home by default.
Set `user` to select an existing account. Set `createUser = true` to have
the module manage that named account as well. The host, control CLI and
`extraPackages` are on the service PATH and in a managed account’s login
environment. An existing account keeps its own login packages.

`connectome.service` runs in `residentDirectory`, which defaults to
the selected account’s home plus `/resident`. Its writable `DATA_DIR` is
the `data` subdirectory. A NixOS switch that changes the recipe restarts
the running service with the new JSON and the same data. For manual
startup set `autoStart = false` and run `systemctl start connectome.service`.
Inspect startup errors with `journalctl -u connectome.service`.

Test a recipe switch and session continuity in a disposable VM with
`nix build .#checks.x86_64-linux.connectome-resident --no-link -L`.

## Delegate settings and restarts

The recipe controls which settings the resident can change and whether it
can restart the host. This example lets it set and apply its time zone.

```nix
services.connectome.recipe.ownSettings = [ "agent.timezone" ];
services.connectome.recipe.modules.selfRestart = true;
```

The resident writes its choices to `_settings/own.json` in the workspace
and calls `lifecycle--restart`. Once idle, the host exits with status 75.
The unit always restarts on that status and leaves other exit handling
unchanged. The new process reads the settings and resumes the active session.

## Give the resident a persistent shell

Add these two settings to the resident above, with `config` as a module
argument. Shell access defaults to off and works independently of local
project sharing.

```nix
services.connectome.shell.enable = true;
services.connectome.recipe.mcpServers.shell = config.services.connectome.shell.server;
```

The first line provisions a dedicated `connectome-terminal.service` under
the resident's Unix account. The second adds its MCP client to the recipe.
You can omit the second line to run the daemon without adding a client.
The daemon listens on `127.0.0.1`. Set `services.connectome.shell.port` to
change the default port of 3100 for both processes.

On first start the daemon creates a private `.terminal-token` file in
`residentDirectory`. Both processes read it at runtime. Keep it out of the
recipe and version control. A missing file is regenerated when the daemon
starts. An invalid token stops startup.

New interactive Bash terminals start in `residentDirectory`. Their PATH
includes `extraPackages` and the current system packages. For example, the
resident can enter a development environment with `nix develop` and reuse it
after a recipe-only switch. Restarting the resident replaces the client.
Restarting the terminal daemon or rebooting ends the sessions.

**The shell can access everything the resident account can**, including
its credentials and files outside workspace mounts. A terminal inside a
shared checkout can keep the mount busy. Leave that directory in the
terminal before retrying `connectome-share --unshare`.

Run `nix build .#checks.x86_64-linux.connectome-shell --no-link -L` to
exercise the shell across a recipe switch and a resident-requested restart
in a disposable NixOS guest.

## Share a local checkout

For an operator and a resident on the same machine, add the following
settings to the example above. Take `config` as a module argument.
Replace `alice` with an existing login account distinct from the resident.

```nix
services.connectome = {
  sharing = { enable = true; operator = "alice"; };
  recipe.modules.workspace.mounts = [
    { name = "input"; path = "./input"; mode = "read-only"; }
    { name = "products"; path = "./output"; mode = "read-write"; }
    config.services.connectome.sharing.mount
  ];
};
```

The recipe stays under your control. An explicit list replaces Connectome’s
implicit `input` and `products`, so the example keeps both. If you already
declare mounts, append the last entry to your list. It exposes
`/var/lib/connectome-shares/projects` as `projects` with a direct read-write
backend and `watch = "never"`. You can enable sharing and omit the mount.

Once the resident is running, run these commands as the operator.

```sh
connectome-share ~/src/example
connectome-share --list
connectome-share --unshare example
```

The path defaults to the current directory. Use `--as NAME` to override its
basename. The command runs as the operator and invokes `sudo` for mount and
cleanup operations. The machine supplies sudo policy. Only the operator
and resident get access through the root-owned projects directory. The
module adds an include to the resident’s writable `~/.gitconfig` to trust
Git repositories under `projects/*`. Install Git separately where needed.

Share only trusted checkouts. Both accounts can change files and Git
metadata, including hooks. Keep the source stable while sharing. The
command grants access and default ACLs throughout the checkout, skips
symlinks and rejects nested mounts and hard links to files outside the
tree. Use a filesystem with POSIX ACL support.

Unsharing removes the bind mount. Edits and ACLs remain, so another path
to the source may still allow access. Reboot clears active mounts and
leaves empty mount points behind. Repeat the share command at login to
restore a share or repair permissions.

**Unshare active checkouts before disabling sharing.** Disabling removes
the command and the module’s Git trust and leaves existing mounts alone.

Run the full sharing, reboot and disable test with
`nix build .#checks.x86_64-linux.connectome-sharing --no-link -L`.
