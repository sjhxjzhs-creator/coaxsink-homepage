#!/usr/bin/env python3
"""coax chatroom backend: stdlib only. POST /send, GET /events (SSE), /history, /health."""
import json, os, queue, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8787"))
DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "messages.jsonl")
lock = threading.Lock()
clients = set()
history = []

if os.path.exists(DATA):
    for line in open(DATA, encoding="utf-8"):
        try: history.append(json.loads(line))
        except Exception: pass
    history = history[-200:]

def broadcast(msg):
    with lock:
        history.append(msg); del history[:-200]
        with open(DATA, "a", encoding="utf-8") as f:
            f.write(json.dumps(msg, ensure_ascii=False) + "\n")
        dead = []
        for q in clients:
            try: q.put_nowait(msg)
            except Exception: dead.append(q)
        for q in dead: clients.discard(q)

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Access-Control-Allow-Methods", "GET,POST,OPTIONS")
    def do_OPTIONS(self):
        self.send_response(204); self.cors(); self.end_headers()
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.cors()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers()
        self.wfile.write(body)
    def do_GET(self):
        if self.path == "/health":
            with lock: n = len(clients)
            return self.send_json({"ok": True, "online": n, "messages": len(history)})
        if self.path == "/history":
            with lock: return self.send_json({"messages": history[-100:]})
        if self.path == "/events":
            q = queue.Queue(maxsize=100)
            with lock: clients.add(q); online = len(clients)
            try:
                self.send_response(200); self.cors()
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("X-Accel-Buffering", "no")
                self.end_headers()
                self.wfile.write(f"event: online\ndata: {online}\n\n".encode()); self.wfile.flush()
                while True:
                    try:
                        msg = q.get(timeout=25)
                        self.wfile.write(("data: " + json.dumps(msg, ensure_ascii=False) + "\n\n").encode())
                    except queue.Empty:
                        self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
            except Exception:
                pass
            finally:
                with lock: clients.discard(q)
            return
        self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        if self.path != "/send":
            return self.send_json({"error": "not found"}, 404)
        try:
            length = min(int(self.headers.get("Content-Length", 0)), 8192)
            data = json.loads(self.rfile.read(length) or b"{}")
            nick = str(data.get("nick", "")).strip()[:16] or "匿名"
            text = str(data.get("text", "")).strip()[:500]
            if not text: raise ValueError("empty")
        except Exception:
            return self.send_json({"error": "bad request"}, 400)
        msg = {"id": uuid.uuid4().hex, "nick": nick, "text": text, "ts": int(time.time() * 1000)}
        broadcast(msg)
        self.send_json({"ok": True, "id": msg["id"]})

if __name__ == "__main__":
    print(f"coax chat server on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
