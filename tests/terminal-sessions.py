"""Drive a real interactive Bash session through the packaged stdio MCP client."""
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time

bin_dir, bash = sys.argv[1:]
host = "127.0.0.1"
with socket.socket() as sock:
    sock.bind((host, 0))
    port = sock.getsockname()[1]


def request(client, seq, method, params):
    message = dict(jsonrpc="2.0", id=seq, method=method, params=params)
    print(json.dumps(message), file=client.stdin, flush=True)
    reply = json.loads(client.stdout.readline())
    assert reply.get("id") == seq and "result" in reply, reply
    return reply["result"]


def run(client, seq, command):
    args = dict(session="check", command=command)
    result = request(client, seq, "tools/call", dict(name="runCommand", arguments=args))
    data = json.loads(result["content"][0]["text"])
    assert data["exitCode"] == 0, data
    return data["output"]


with tempfile.TemporaryDirectory() as home:
    env = dict(HOME=home, PATH=os.environ["PATH"], SESSION_SERVER_HOST=host,
               SESSION_SERVER_PORT=str(port), SESSION_SERVER_TOKEN=secrets.token_hex(32))
    server = subprocess.Popen([f"{bin_dir}/session-server", "--headless"], cwd=home, env=env)
    try:
        for _ in range(200):
            assert server.poll() is None, "server exited before listening"
            try:
                with socket.create_connection((host, port)):
                    break
            except ConnectionRefusedError:
                time.sleep(0.05)
        else:
            raise TimeoutError("session server did not start")

        client = subprocess.Popen([f"{bin_dir}/terminal-sessions-mcp"], cwd=home, env=env,
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        try:
            request(client, 1, "initialize", dict(protocolVersion="2024-11-05", capabilities={},
                                                 clientInfo=dict(name="check", version="1")))
            print('{"jsonrpc":"2.0","method":"notifications/initialized"}', file=client.stdin, flush=True)
            Path(home, "work").mkdir()
            run(client, 2, f'test -t 0 && [[ $- == *i* && $BASH == {bash} && ! -v SESSION_SERVER_TOKEN ]] '
                           '&& cd work && export FIRST=alpha')
            assert f"{home}/work:alpha" in run(client, 3, 'printf "%s:%s\\n" "$PWD" "$FIRST"')
        finally:
            client.terminate()
            client.wait(timeout=5)
    finally:
        server.terminate()
        server.wait(timeout=5)
