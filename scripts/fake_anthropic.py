"""A stand-in for the Messages API so load and crash tests exercise the real SDK client without a key.

Answers after DELAY_S (default 1.5) seconds; FAIL_RATE of requests get a 529. PORT defaults to 9100."""
import json
import os
import random
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from app.model import understand_by_rules  # noqa: E402
from app.text import order_refs  # noqa: E402

DELAY, FAIL = float(os.environ.get("DELAY_S", "1.5")), float(os.environ.get("FAIL_RATE", "0"))


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        time.sleep(DELAY * random.uniform(0.7, 1.3))
        if random.random() < FAIL:
            code, out = 529, {"type": "error", "error": {"type": "overloaded_error", "message": "overloaded"}}
        else:
            text = json.loads(body["messages"][0]["content"])["new_message"]
            u = understand_by_rules(text)
            u.order_id = next(iter(order_refs(text)), None)
            if "unworn" in text:
                u.refund_reason, u.condition_confirmed = "changed_mind", True
            code, out = 200, {
                "id": "msg_fake", "type": "message", "role": "assistant", "model": body["model"],
                "content": [{"type": "text", "text": u.model_dump_json()}], "stop_reason": "end_turn",
                "stop_sequence": None, "usage": {"input_tokens": 1500, "output_tokens": 120}}
        data = json.dumps(out).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    ThreadingHTTPServer.request_queue_size = 128
    ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("PORT", 9100))), H).serve_forever()
