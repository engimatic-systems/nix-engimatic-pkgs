{ connectomeModule }:
{ pkgs, lib, ... }:

let
  socket = "/home/resident/resident/data/ipc.sock";
  turn = pkgs.writeText "turn.py" ''
    import socket
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(90)
        client.connect("${socket}")
        client.sendall(b'{"type":"text","content":"edit marker","from":"console"}\n')
        for line in client.makefile():
            if "turn-work-done" in line:
                break
  '';
in
{
  name = "connectome-sharing";
  nodes.machine = { config, ... }: {
    imports = [ connectomeModule ];
    virtualisation.memorySize = 2048;
    environment.systemPackages = [ pkgs.git pkgs.acl ];
    users.users.operator = {
      isNormalUser = true;
      extraGroups = [ "wheel" ];
      homeMode = "0700";
    };
    users.users.resident.isNormalUser = true;
    users.users.bystander.isNormalUser = true;
    security.sudo.wheelNeedsPassword = false;

    services.connectome = {
      enable = true;
      user = "resident";
      sharing = { enable = true; operator = "operator"; };
      recipe = {
        name = "Tools";
        agent = {
          name = "agent";
          provider = "openai-codex";
          model = "gpt-6.2-astra";
          autoContinue = false;
        };
        modules = {
          lessons = false;
          retrieval = false;
          workspace.mounts = [ config.services.connectome.sharing.mount ];
          subagents = false;
          wake = false;
          webui = false;
        };
      };
    };
    systemd.services.connectome.environment = {
      CODEX_GATE_TOKEN = "test";
      CODEX_BASE_URL = "http://127.0.0.1:8989";
    };
    systemd.services.provider = {
      wantedBy = [ "multi-user.target" ];
      serviceConfig = {
        DynamicUser = true;
        ExecStart = "${pkgs.python3}/bin/python3 ${./workspace-provider.py}";
      };
    };
    specialisation.disabled.configuration.services.connectome.sharing.enable = lib.mkForce false;
  };

  testScript = ''
    import shlex

    projects = "/var/lib/connectome-shares/projects"
    target = projects + "/checkout"
    source = "/home/operator/checkout"

    def login(user, script):
        return f"su - {user} -c " + shlex.quote("set -eu; umask 077; " + script)

    def operator(script):
        return machine.succeed(login("operator", script)).strip()

    def resident(script):
        return machine.succeed(login("resident", script), timeout=180).strip()

    def check_access():
        machine.wait_for_unit("multi-user.target")
        machine.wait_for_unit("connectome.service")
        machine.wait_until_succeeds("test -S ${socket}")
        for path in ["/var/lib/connectome-shares", projects]:
            assert machine.succeed(f"stat -c %U {path}").strip() == "root"
            machine.fail(login("bystander", f"test -x {path}"))
            for account in ["operator", "resident"]:
                machine.succeed(login(account, f"test -x {path} && ! test -w {path}"))
        for run in [operator, resident]:
            run(f"test -r {projects} && ! test -r /var/lib/connectome-shares")
        assert projects + "/*" in resident("git config --get-all safe.directory").splitlines()
        for account in ["operator", "bystander"]:
            machine.fail(login(account, f"git config --get-all safe.directory | grep -F '{projects}/*'"))
        for account in ["resident", "bystander"]:
            machine.fail(login(account, "command -v connectome-share"))

    def permissions():
        return machine.succeed(f"getfacl -cp {source}/existing {source}/marker")

    def pid():
        return machine.succeed("systemctl show connectome -p MainPID --value").strip()

    machine.start(allow_reboot=True)
    with subtest("The running resident edits an existing checkout"):
        check_access()
        resident("git config --global user.name Independent; git config --global --add safe.directory /other")
        operator("git init -q checkout; cd checkout; git config user.name Test; "
                 "git config user.email test@example.org; mkdir existing; echo original > marker; "
                 "git add .; git commit -qm first")
        original_pid = pid()
        operator("connectome-share checkout")
        machine.wait_for_open_port(8989)
        resident("${pkgs.python3}/bin/python3 ${turn}")
        assert pid() == original_pid
        assert operator("cat checkout/marker") == "revised"

    with subtest("Alternate commits under umask 077 and repeat the share"):
        resident(f"cd {target}; git switch -qc topic; mkdir existing/r; echo from-r > existing/r/file; "
                 "git add .; git commit -qm second")
        operator("cd checkout; echo from-op >> existing/r/file; mkdir existing/o; "
                 "echo from-op > existing/o/file; git add .; git commit -qm third")
        resident(f"cd {target}; echo from-r >> existing/o/file; git commit -qam fourth")
        operator("connectome-share checkout")
        assert operator("connectome-share --list") == "checkout\t" + source
        assert operator("git -C checkout log --format=%s") == "fourth\nthird\nsecond\nfirst"
        head = operator("git -C checkout rev-parse HEAD")
        acl = permissions()
        operator("connectome-share --unshare checkout")
        machine.fail(f"test -e {target}")
        assert permissions() == acl
        assert operator("cat checkout/marker") == "revised"

    with subtest("Reboot with an active share, then explicitly restore it"):
        operator("connectome-share checkout")
        machine.reboot()
        check_access()
        machine.fail(f"mountpoint -q {target}")
        assert machine.succeed(f"stat -c '%U %a' {target}").strip() == "root 755"
        assert not operator(f"ls -A {target}")
        assert not operator("connectome-share --list")
        operator("connectome-share checkout")
        assert resident(f"git -C {target} rev-parse HEAD") == head
        assert not resident(f"git -C {target} status --short")
        resident(f"test -w {target}/existing/o/file")

    with subtest("Disable sharing after unmounting and preserve independent settings"):
        operator("connectome-share --unshare checkout")
        machine.succeed("/run/current-system/specialisation/disabled/bin/switch-to-configuration test")
        machine.fail(login("operator", "command -v connectome-share"))
        machine.fail("test -e /etc/connectome/sharing.gitconfig")
        assert resident("git config --get-all safe.directory") == "/other"
        assert resident("git config --get user.name") == "Independent"
        assert permissions() == acl
  '';
}
