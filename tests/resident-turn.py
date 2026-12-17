"""Send one turn to an idle test resident and wait for its reply to finish."""
import json
import socket
import sys

path, message = sys.argv[1:]
with socket.socket(socket.AF_UNIX) as client:
    client.settimeout(90)
    client.connect(path)
    request = {"type": "text", "content": message, "from": "console"}
    client.sendall((json.dumps(request) + "\n").encode())
    for line in client.makefile():
        event = json.loads(line)
        if event["type"] == "inference:speech":
            print(event["content"])
        if event["type"] == "lifecycle" and event.get("phase") == "turn-work-done":
            break
    else:
        sys.exit("Resident disconnected before the turn finished")
