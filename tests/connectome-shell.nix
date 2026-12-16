{ connectomeModule }:
{ pkgs, lib, ... }:

let
  directory = "/var/lib/test-resident";
  recipe = {
    name = "First";
    agent = { name = "agent"; provider = "mock"; systemPrompt = "Echo."; };
    ownSettings = [ "agent.timezone" ];
    modules = { webui = false; workspace = true; wake = false; selfRestart = true; };
  };
  # The host's operator command exercises its real tool registry without inference.
  run = pkgs.writeText "puppet.py" ''
    import json, socket, sys

    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(45)
        client.connect("${directory}/data/ipc.sock")
        cmd = dict(type="command", command="/puppet " + sys.argv[1], corrId="test")
        client.sendall((json.dumps(cmd) + "\n").encode())
        messages = []
        for line in client.makefile():
            event = json.loads(line)
            if event.get("corrId") != "test":
                continue
            if event["type"] == "command-done":
                break
            text = event["text"].strip()
            if text.startswith("result: ") and not text.startswith("result: ERROR:"):
                print(text.removeprefix("result: "))
                sys.exit(0)
            messages.append(text)
        sys.exit("Tool failed. " + " ".join(messages))
  '';
  unauthenticated = pkgs.writeText "unauthenticated.mjs" ''
    import assert from "node:assert/strict";
    const ws = new WebSocket("ws://127.0.0.1:" + process.argv[2]);
    ws.onopen = () => ws.send(JSON.stringify({id: 1, method: "session.list", params: {}}));
    ws.onmessage = () => assert.fail("server sent session data to an unauthenticated client");
    ws.onclose = event => {
      assert.equal(event.code, 4001);
      console.log("denied");
    };
  '';
in
{
  name = "connectome-shell";
  nodes.machine = { config, ... }: {
    imports = [ connectomeModule ];
    virtualisation.memorySize = 2048;
    environment.systemPackages = [ pkgs.tree ];
    users.users.resident.isNormalUser = true;
    services.connectome = {
      enable = true;
      user = "resident";
      residentDirectory = directory;
      extraPackages = [ pkgs.hello ];
      shell.enable = true;
      shell.port = 3310;
      recipe = recipe // { mcpServers.shell = config.services.connectome.shell.server; };
    };
    specialisation.revised.configuration.services.connectome.recipe.name = lib.mkForce "Revised";
    specialisation.omitted.configuration.services.connectome = {
      shell.port = lib.mkForce 3100;
      recipe = lib.mkForce recipe;
    };
  };

  testScript = ''
    import json
    import re
    import shlex

    directory = "${directory}"
    token = directory + "/.terminal-token"
    daemon = "connectome-terminal.service"
    host = "connectome.service"

    def pid(unit):
        return machine.succeed(f"systemctl show {unit} -p MainPID --value").strip()

    def check_services(port):
        machine.wait_for_unit(daemon)
        machine.wait_for_unit(host)
        machine.wait_for_open_port(port)
        machine.wait_until_succeeds(f"test -S {directory}/data/ipc.sock")
        assert machine.succeed(f"ss -H -ltn 'sport = :{port}' | awk '{{print $4}}'").strip() == f"127.0.0.1:{port}"
        assert machine.succeed(f"stat -c '%U %a' {token}").strip() == "resident 600"
        assert machine.succeed(f"timeout 20 ${pkgs.nodejs_22}/bin/node ${unauthenticated} {port}").strip() == "denied"
        command = machine.succeed(f"systemctl show {host} -p ExecStart --value")
        path = re.search(r"/nix/store/[a-z0-9]+-connectome-recipe.json", command)
        assert path, command
        machine.fail(f"grep -qFf {token} {path.group()}")
        return json.loads(machine.succeed(f"cat {path.group()}"))

    def puppet(tool, **args):
        cmd = "${pkgs.python3}/bin/python3 ${run} " + shlex.quote(tool + " " + json.dumps(args))
        return machine.succeed("su - resident -c " + shlex.quote(cmd)).strip()

    def terminal(command):
        content = json.loads(puppet("mcpl--shell--runCommand", session="test", command=command))
        result = json.loads(content[0]["text"])
        assert result["exitCode"] == 0, result
        return result["output"].strip()

    def active_session():
        return json.loads(machine.succeed(f"cat {directory}/data/sessions.json"))["activeSessionId"]

    machine.start()
    machine.wait_for_unit("multi-user.target")
    boot = machine.succeed("readlink -f /run/current-system").strip()

    with subtest("Run Bash through the resident using a private token and custom port"):
        original = check_services(3310)
        assert original["mcpServers"]["shell"]["env"]["SESSION_SERVER_PORT"] == "3310"
        server_pid, host_pid = pid(daemon), pid(host)
        digest = machine.succeed(f"sha256sum {token}")
        assert terminal('tree --version >/dev/null && hello >/dev/null && echo "$(id -un):$PWD"') == f"resident:{directory}"
        bash_pid = terminal('mkdir work && cd work && export COLOR=ochre && echo "$$"')
        assert bash_pid.isdigit(), bash_pid

    with subtest("A recipe-only switch replaces the host and preserves the terminal"):
        machine.succeed(f"{boot}/specialisation/revised/bin/switch-to-configuration test")
        assert check_services(3310) == dict(original, name="Revised")
        assert pid(host) != host_pid
        assert pid(daemon) == server_pid
        assert terminal('echo "$$:$PWD:$COLOR"') == f"{bash_pid}:{directory}/work:ochre"

    with subtest("The resident restarts to apply its settings and keeps its session and terminal"):
        before = pid(host)
        session = active_session()
        assert session
        puppet("workspace--write", path="_settings/own.json", content=json.dumps({"agent.timezone": "Europe/Berlin"}))
        puppet("lifecycle--restart", reason="Apply my timezone")
        record = f"{directory}/data/self-restart.last.json"
        machine.wait_until_succeeds(f"test -f {record}", timeout=60)
        restart = json.loads(machine.succeed(f"cat {record}"))
        assert restart["exitCode"] == 75 and restart["pid"] == int(before), restart
        assert check_services(3310) == dict(original, name="Revised")
        assert pid(host) != before
        assert active_session() == session
        settings = puppet("settings--own")
        assert 'agent.timezone: "Europe/Berlin", from your file' in settings, settings
        assert pid(daemon) == server_pid
        assert terminal('echo "$$:$PWD:$COLOR"') == f"{bash_pid}:{directory}/work:ochre"

    with subtest("Provision the daemon without injecting a server into the recipe"):
        machine.succeed(f"{boot}/specialisation/omitted/bin/switch-to-configuration test")
        assert check_services(3100) == json.loads(r'${builtins.toJSON recipe}')
        assert machine.succeed(f"sha256sum {token}") == digest
        machine.fail(f"journalctl -u {daemon} -u {host} | grep -qFf {token}")
  '';
}
