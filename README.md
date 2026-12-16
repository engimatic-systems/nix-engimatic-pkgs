# nix-engimatic-pkgs

Codex, Connectome Host and TUI, term-sessions-mcp, Pi, and Herdr releases packaged for **x86_64 Linux** with Nix.
This repository was formerly named `nix-codex-pkg`. The `codex` and `default`
outputs retain their existing meaning. The `pi`, `herdr-app`, and `herdr-core`
outputs provide the Pi coding agent, Herdr Desktop, and Herdr Core.

## Build and try

Requires Nix with `nix-command` and `flakes` enabled:

```sh
nix run .#connectome-tui --no-update-lock-file -- --help
nix build .#connectome-host --no-update-lock-file
./result/bin/connectome help
nix build .#pi --no-update-lock-file
./result/bin/pi --version
nix run .#pi --no-update-lock-file -- --help
nix build .#codex --no-update-lock-file
nix build .#herdr-app .#herdr-core --no-update-lock-file
nix run .#herdr-core --no-update-lock-file -- --version
nix run .#herdr-app --no-update-lock-file
nix flake check --no-update-lock-file --print-build-logs
```

Building adds an immutable package to `/nix/store`; running executes it without
installing it into your normal `PATH`. Neither operation switches NixOS.

## Packaging and verification

`codex.nix` packages Codex; `pi.nix` packages Pi. `releases/codex.json` and
`releases/pi.json` select exact versions and archive SHA-256 hashes. Both
recipes fetch only the designated official upstream release archives.
`flake.lock` separately pins Nixpkgs and the packaging tools/runtime libraries.
These packages adapt prebuilt upstream binaries.

The `connectome-host` output packages the locked `@animalabs/connectome-host`
npm release with Bun. Run `connectome-host <recipe.json> --headless` to start
a host. The package also includes the upstream `connectome` control CLI.
The installation check audits an empty data directory and runs CLI help.

The [term-sessions-mcp](https://github.com/antra-tess/terminal-sessions-mcp)
package provides `session-server` and its stdio client `terminal-sessions-mcp`.
It builds the native PTY binding with Node 22 and starts terminals with
Nix's interactive Bash. The headless package skips the Chromium download.
It removes the server token from new terminal environments and omits query
strings from rejected request logs.

Run `nix build .#term-sessions-mcp --no-link -L` to build it with its offline
installation check. The check starts a temporary authenticated loopback
server, opens a Bash terminal over MCP and verifies that a second command
sees the first command's working directory and exported variable.

The `connectome-tui` output exposes the default package from a tagged release of
[engimatic-systems/connectome-tui](https://github.com/engimatic-systems/connectome-tui).
To bump it, change the tag in `inputs.connectome-tui.url`, run
`nix flake update connectome-tui`, and run
`nix run .#connectome-tui --no-update-lock-file -- --help`. The catalog can bump
its `connectome-host` package independently. The TUI repository owns its stock
host pin and the terminal compatibility checks.

Codex retains its helpers, bundled tools, resources, and shell completions.
Its checks verify the CLI version, helper startup, ripgrep, bubblewrap,
package metadata, and completions.

Pi preserves the complete standalone release under `libexec/pi`, including
themes, HTML export assets, image WASM, documentation, examples, and its native
clipboard addon. The wrapper supplies Bash, ripgrep, and fd and sets
`PI_PACKAGE_DIR`. ELF dependencies are patched for Nix; stripping is disabled
to preserve the standalone executable's embedded payload. Checks verify CLI
startup/version, metadata, required resources, and native addon loading.

Pi's version checks and install telemetry default off; updates belong to this
flake. Users can explicitly override `PI_SKIP_VERSION_CHECK` or `PI_TELEMETRY`.
`PI_OFFLINE=1` additionally disables startup network operations when desired.

Installation checks run offline without credentials or model requests. They
do not establish authenticated model access, graphical clipboard operation,
or the suitability of every extension. Authentication, sessions, settings,
and project tools remain user-local. A fresh Pi session can use `/login`.

Herdr Core provides both `herdr-core` and `hc`. Its offline check verifies
both versions, runs a command against an isolated temporary Core server,
checks that the server identifies the installation as Nix-managed, and
stops the server.

Herdr Desktop supplies the ELF runtime libraries, a desktop launcher, and
its icon. The launcher puts the flake's pinned Core first on its PATH, so
`nix run .#herdr-app` can find it without a separate Core installation.
An explicit `core` setting in the app still takes precedence. A graphical
session and the host's graphics drivers are required to open the window.
The package check covers headless CLI startup, desktop integration files,
and the Core version required by the pinned app manifest.

Both Herdr packages install upstream license notices. Desktop's self-updater
looks for the icon next to the executable. The package installs the icon
in the desktop icon tree, which disables app self-updates. Core recognizes
the Nix store and reports that Nix manages the installation. Update both
packages through the flake pins.

## Consume from NixOS

Add an input to your existing flake:

```nix
inputs.engimatic-pkgs.url = "github:engimatic-systems/nix-engimatic-pkgs";
```

Accept `engimatic-pkgs` in `outputs`, then select packages in a host module:

```nix
({ pkgs, ... }: {
  environment.systemPackages = [
    engimatic-pkgs.packages.${pkgs.stdenv.hostPlatform.system}.codex
    engimatic-pkgs.packages.${pkgs.stdenv.hostPlatform.system}.pi
    engimatic-pkgs.packages.${pkgs.stdenv.hostPlatform.system}.herdr-app
    engimatic-pkgs.packages.${pkgs.stdenv.hostPlatform.system}.herdr-core
  ];
})
```

Packages use this repository's locked Nixpkgs independently of the host's OS
selection. Only `x86_64-linux` is currently supported. Existing consumers can
keep the local input name `codex-pkg` while updating its repository URL.

The consumer's lock records an exact package-repository revision. To adopt
updates, run `nix flake update engimatic-pkgs` in the consuming repository,
review that lock change, build, and follow the host's normal deployment path.
A package PR merge alone changes no consumer lock or running host. Check
`command -v pi` / `pi --version` and the corresponding Codex commands after
deployment for older npm installs or shims taking precedence.

### Headless Connectome resident

Import the module and declare one resident per machine. For example, to run
an offline mock agent with a private home:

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

**Migrating from named residents.** Move the selected
`services.connectome.residents.<name>` settings to `services.connectome`
and set `enable = true`. Replace `recipeFile` with `recipe`. To keep the
recipe in a separate JSON file, use
`recipe = builtins.fromJSON (builtins.readFile ./recipe.json);`.
There is no runtime recipe fallback. Keep the same user and
`residentDirectory` when migrating an existing conversation.

Nix writes the recipe as JSON in the world-readable Nix store. Keep
credentials out of the declaration and supply them to the resident at
runtime. Connectome validates the recipe. Use absolute paths for files the
host resolves relative to the recipe, which now lives in the store.

The default service creates the `connectome` account with a private home.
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

Test a recipe switch and session continuity in a disposable VM with
`nix build .#checks.x86_64-linux.connectome-residents --no-link -L`.

### Give the resident a persistent shell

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

### Share a local checkout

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

As the operator, with the resident already running, use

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
to the source may still allow access. Reboot clears active mounts. You can
repeat the same command at login to restore a share or repair permissions.
**Unshare active checkouts before disabling sharing.** Disabling removes
the command and the module’s Git trust and leaves existing mounts alone.

Run the full sharing, reboot and disable test with
`nix build .#checks.x86_64-linux.connectome-sharing --no-link -L`.

## Update and recover

The **Propose release updates** workflow runs daily at 09:23 UTC or manually
from the Actions page on the default branch. GitHub schedules are best-effort;
a manual run provides the same behavior. It uses the repository's built-in
`GITHUB_TOKEN`; no separate bot account, personal token, or GitHub App is needed.

Keep organization/repository token defaults read-only and enable **Allow GitHub
Actions to create and approve pull requests**. Only the PR-writing job requests
`contents: write` and `pull-requests: write`. It never approves or merges PRs.

The read-only discovery job queries GitHub releases for Codex and Pi, and
the independent app and core manifests on `releases.herdr.dev` for Herdr.
It checks the expected version and archive URL, downloads the archive
without extracting or running it, and compares its SHA-256 against the
GitHub asset digest or the Herdr manifest's platform digest. Missing digests/assets, prereleases, downgrades, digest mismatches, and
changed bytes for the currently selected release fail for manual investigation.

The separate writer leaves a package alone while it has any open update PR,
even if a newer upstream release becomes available. It recognizes same-repository
PR branches named `automation/update-<package>-<version>`; reserve that prefix
for this workflow. Other packages can still receive proposals.

When no update PR is open, the writer validates the version/hash proposal again
and creates a fresh versioned branch from the checked default-branch commit.
It writes only `releases/<package>.json` and opens a PR with upstream links and
digest evidence. It never refreshes, rebases, or overwrites an existing proposal.
Neither job builds or executes the proposed binaries, and no candidate code is
checked out by the writer. Actions are pinned to commits.

A Herdr Desktop proposal records the upstream minimum Core version in its
pin. Discovery and the PR body identify an unmet Core prerequisite against
the base pins. The package check rejects the pair until the Core pin is
updated. Merge the required Core update first and rerun the Desktop PR
checks against the updated base.

**Human approval before CI is intentional.** PRs created with
`GITHUB_TOKEN` cause the `pull_request` checks to wait for approval. Select
**Approve workflows to run** on the PR, inspect the offline checks and upstream
release notes, then separately decide whether to merge. Do not replace the
token or add workflow dispatch to bypass this gate. See
[GitHub's workflow-trigger contract](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/trigger-a-workflow#triggering-a-workflow-from-a-workflow).
A matching hash establishes byte identity, not upstream safety.

For a read-only local check (Python 3.10+ and authenticated `gh`):

```sh
python3 scripts/update_releases.py check all
python3 scripts/update_releases.py check pi
python3 scripts/update_releases.py check herdr-app
python3 scripts/update_releases.py check herdr-core
python3 -m unittest discover -s tests -v
```

This prints proposed metadata and verifies downloads without changing files or
creating PRs. You can copy a reviewed selection into `releases/<package>.json`
and run the builds above for a manual update. No-op runs still verify the
currently selected release digest. Repeating a pending proposal leaves its
branch, title, body, and CI approval state untouched.

If main moved during discovery, rerun. If publication is interrupted or the
versioned branch already exists without an open PR, the workflow stops. Inspect
that branch and either finish the PR manually or delete it after preserving any
needed work, then rerun. There is no automatic recovery or branch cleanup.

Merge or close the current PR before requesting another proposal for that
package. A retained branch for an older version does not block a newer release;
retrying the same version requires deleting its branch first. Closing a PR is
not a durable release exclusion. Disable the update workflow while investigating
a release you do not want to adopt.

Restore the previous metadata commit to undo a package selection. Consumers
must separately restore their prior dependency lock and deploy the previous
host generation to roll back an installed update.

CI builds and checks the packages but publishes no binary cache. Nixpkgs
dependencies may come from the normal NixOS cache; custom package outputs are
built from the pinned official archives on each consumer unless an explicitly
trusted cache is configured.
