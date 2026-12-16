{ connectomeModule, connectome-host }:
{ pkgs, lib, ... }:

let
  workspace = "/home/connectome/resident";
  host = "${connectome-host}/lib/connectome/node_modules/@animalabs/connectome-host";
  recipe = {
    name = "First";
    agent = { name = "agent"; provider = "mock"; systemPrompt = "Echo."; };
    modules = {
      lessons = false;
      retrieval = false;
      subagents = false;
      wake = false;
      workspace = false;
      webui = false;
    };
  };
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
  history = pkgs.writeText "history.py" ''
    import json, socket
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(60)
        client.connect("${workspace}/data/ipc.sock")
        client.sendall(b'{"type":"command","command":"/history","corrId":"check"}\n')
        for line in client.makefile():
            event = json.loads(line)
            if event.get("corrId") == "check":
                if event["type"] == "command-done":
                    break
                print(event["text"])
  '';
in
{
  name = "connectome-residents";
  nodes.machine = {
    imports = [ connectomeModule ];
    virtualisation.memorySize = 2048;
    services.connectome = {
      enable = true;
      inherit recipe;
      extraPackages = [ pkgs.hello ];
    };
    specialisation.revised.configuration.services.connectome.recipe =
      lib.mkForce (recipe // { name = "Second"; });
  };
  testScript = ''
    import json
    import re

    unit = "connectome.service"
    workspace = "${workspace}"
    data = workspace + "/data"
    expected = json.loads(r'${builtins.toJSON recipe}')
    machine.start()
    machine.wait_for_unit("multi-user.target")
    machine.fail("systemctl cat connectome-terminal.service")

    def check_host(name, message):
        machine.wait_for_unit(unit)
        machine.wait_until_succeeds(f"test -S {data}/ipc.sock")
        pid = machine.succeed(f"systemctl show {unit} -p MainPID --value").strip()
        assert machine.succeed(f"stat -c %U /proc/{pid}").strip() == "connectome"
        assert machine.succeed(f"readlink /proc/{pid}/cwd").strip() == workspace
        command = machine.succeed(f"systemctl show {unit} -p ExecStart --value")
        path = re.search(r"/nix/store/[a-z0-9]+-connectome-recipe.json", command)
        assert path, command
        assert json.loads(machine.succeed(f"cat {path.group()}")) == dict(expected, name=name)
        reply = machine.succeed(
            f"su - connectome -c '${connectome-host.bun}/bin/bun ${send} {message}'", timeout=180
        )
        assert reply.startswith("[Echo]"), reply
        session = json.loads(machine.succeed(f"cat {data}/sessions.json"))["activeSessionId"]
        assert session
        return pid, session

    with subtest("Boot the declared recipe with a private resident directory"):
        for path in ["/home/connectome", workspace]:
            assert machine.succeed(f"stat -c '%U %a' {path}").strip() == "connectome 700"
        machine.succeed("su - connectome -c 'command -v connectome-host && command -v connectome && hello'")
        pid, session = check_host("First", "remember-apricots")

    with subtest("Switch recipes and read the previous turn from the restarted host"):
        machine.succeed("/run/current-system/specialisation/revised/bin/switch-to-configuration test")
        new_pid, new_session = check_host("Second", "after-switch")
        assert new_pid != pid
        assert new_session == session
        turns = machine.succeed("su - connectome -c '${pkgs.python3}/bin/python ${history}'")
        assert "remember-apricots" in turns and "after-switch" in turns, turns
  '';
}
