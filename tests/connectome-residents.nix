{ connectomeModule, connectome-host }:
{ pkgs, ... }:

let
  workspace = "/home/connectome/resident";
  host = "${connectome-host}/lib/connectome/node_modules/@animalabs/connectome-host";
  # The upstream send command uses an install record to locate the IPC socket.
  install = pkgs.writeTextDir "install.json" (builtins.toJSON {
    v = 1;
    dataDir = "${workspace}/data";
    extraState = [ ];
  });
  send = pkgs.writeText "send.ts" ''
    import { main } from "${host}/src/cli/connectome.ts";
    process.exit(await main("${install}", ["send", ...process.argv.slice(2)]));
  '';
in
{
  name = "connectome-residents";
  nodes.machine = {
    imports = [ connectomeModule ];
    virtualisation.memorySize = 2048;
    users.users.operator = {
      isNormalUser = true;
      home = "/srv/operator";
    };
    services.connectome.residents = {
      connectome.extraPackages = [ pkgs.hello ];
      other = {
        user = "operator";
        autoStart = false;
        recipeFile = "/srv/operator/manual recipe.json";
        extraPackages = [ pkgs.hello ];
      };
    };
  };
  testScript = ''
    import json

    unit = "connectome.service"
    workspace = "${workspace}"
    recipe = workspace + "/recipe.json"
    data = workspace + "/data"
    machine.start()
    machine.wait_for_unit("multi-user.target")

    with subtest("Boot skips the missing recipe and provisions private directories"):
        machine.succeed("id connectome")
        for path in ["/home/connectome", workspace]:
            assert machine.succeed(f"stat -c '%U %a' {path}").strip() == "connectome 700"
        machine.succeed(f"test ! -e {recipe} && test ! -e {data}")
        machine.succeed(f"systemctl show {unit} -p ConditionResult --value | grep -x no")
        machine.succeed(f"journalctl -b -u {unit} | grep -F 'ConditionPathExists={recipe}'")
        machine.succeed("su - connectome -c 'command -v connectome-host && command -v connectome && hello'")

    with subtest("An existing account keeps its login environment and manual startup"):
        other = "connectome-other.service"
        machine.succeed(f"systemctl cat {other}")
        machine.fail(f"systemctl is-enabled {other}")
        machine.fail("su - operator -c 'command -v hello || command -v connectome-host'")
        assert machine.succeed("stat -c '%U %a' /srv/operator/resident").strip() == "operator 700"
        machine.succeed(f"systemctl show {other} -p Environment | grep -F '${pkgs.hello}/bin'")
        machine.succeed("echo broken > '/srv/operator/manual recipe.json'")
        machine.execute(f"systemctl start {other}")
        machine.wait_until_succeeds(f"systemctl is-failed {other}")
        machine.succeed(f"journalctl -u {other} | grep -F 'Failed to load recipe from /srv/operator/manual recipe.json'")

    def check_host(message):
        machine.wait_for_unit(unit)
        machine.wait_until_succeeds(f"test -S {data}/ipc.sock")
        pid = machine.succeed(f"systemctl show {unit} -p MainPID --value").strip()
        assert machine.succeed(f"stat -c %U /proc/{pid}").strip() == "connectome"
        assert machine.succeed(f"readlink /proc/{pid}/cwd").strip() == workspace
        reply = machine.succeed(
            f"su - connectome -c '${connectome-host.bun}/bin/bun ${send} {message}'", timeout=90
        )
        # The mock echoes the rendered prompt, which can begin with a clock event.
        assert reply.startswith("[Echo]"), reply
        session = json.loads(machine.succeed(f"cat {data}/sessions.json"))["activeSessionId"]
        assert session
        print(f"Host {pid} answered in session {session}: {reply.strip()}")
        return session

    with subtest("Install the bundled mock recipe at runtime and send a message"):
        machine.succeed(f"su - connectome -c 'cp ${host}/recipes/mock-test.json {recipe}'")
        machine.succeed(f"systemctl start {unit}")
        session = check_host("before-restart")
        machine.succeed(f"su - connectome -c 'echo remembered > {workspace}/note'")

    with subtest("Restart and recover the same active session and workspace file"):
        machine.succeed(f"systemctl restart {unit}")
        assert check_host("after-restart") == session
        machine.succeed(f"su - connectome -c 'grep -x remembered {workspace}/note'")
  '';
}
