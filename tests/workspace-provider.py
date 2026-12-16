"""Serve two Responses tool calls locally so the real resident edits the checkout."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

marker = "projects/checkout/marker"
calls = iter([
    ("read", {"path": marker}),
    ("edit", {"path": marker, "oldString": "original", "newString": "revised"}),
])


class Provider(BaseHTTPRequestHandler):
    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        call = next(calls, None) if req.get("tools") else None
        if call:
            action, args = call
            name = next(t["name"] for t in req["tools"] if t["name"].endswith("workspace--" + action))
            item = dict(type="function_call", name=name, arguments=json.dumps(args), call_id=action)
        else:
            item = dict(type="message", role="assistant", content=[dict(type="output_text", text="done")])
        response = dict(id="response", status="completed", output=[item], model="gpt-6.2-astra",
                        usage=dict(input_tokens=10, output_tokens=10, total_tokens=20))
        event = dict(type="response.completed", response=response)
        body = ("data: " + json.dumps(event) + "\n\n").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    HTTPServer(("127.0.0.1", 8989), Provider).serve_forever()
