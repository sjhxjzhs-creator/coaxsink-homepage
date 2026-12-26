#!/usr/bin/env python3
"""coax chatroom backend: stdlib only. POST /send, GET /events (SSE), /history, /health."""
import base64, hashlib, json, mimetypes, os, queue, re, threading, time, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8787"))
CHAT_TOKEN = "1b8c4666863e5a67fa4644c8588c0b9fda10ebebca4a6d43bef6fcb3817493e1"  # sha256 of room password, set by Kai
BASE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(BASE, "messages.jsonl")
MEDIA = os.path.join(BASE, "media")
os.makedirs(MEDIA, exist_ok=True)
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
    def authed(self):
        if self.headers.get("X-Chat-Token") == CHAT_TOKEN: return True
        return ("t=" + CHAT_TOKEN) in self.path
    def cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Chat-Token")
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
        if self.path.startswith("/history"):
            if not self.authed(): return self.send_json({"error": "unauthorized"}, 401)
            with lock: return self.send_json({"messages": history[-100:]})
        if self.path.startswith("/events"):
            if not self.authed(): return self.send_json({"error": "unauthorized"}, 401)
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
        if self.path.startswith("/media/"):
            if not self.authed(): return self.send_json({"error": "unauthorized"}, 401)
            name = os.path.basename(self.path[7:].split("?")[0])
            fp = os.path.join(MEDIA, name)
            if not name or not os.path.isfile(fp):
                return self.send_json({"error": "not found"}, 404)
            size = os.path.getsize(fp)
            ctype = mimetypes.guess_type(fp)[0] or "application/octet-stream"
            start, end = 0, size - 1
            rng = self.headers.get("Range", "")
            m = re.match(r"bytes=(\d+)-(\d*)", rng or "")
            if m:
                start = int(m.group(1))
                if m.group(2): end = min(int(m.group(2)), size - 1)
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            else:
                self.send_response(200)
            self.cors()
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(end - start + 1))
            self.end_headers()
            with open(fp, "rb") as f:
                f.seek(start)
                remaining = end - start + 1
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk: break
                    self.wfile.write(chunk); remaining -= len(chunk)
            return
        self.send_json({"error": "not found"}, 404)
    def do_POST(self):
        if self.path == "/auth":
            try:
                length = min(int(self.headers.get("Content-Length", 0)), 4096)
                data = json.loads(self.rfile.read(length) or b"{}")
                ok = hashlib.sha256(("coax-chat:" + str(data.get("password", ""))).encode()).hexdigest() == CHAT_TOKEN
            except Exception:
                ok = False
            if ok: return self.send_json({"ok": True, "token": CHAT_TOKEN})
            return self.send_json({"error": "wrong password"}, 401)
        if not self.authed():
            return self.send_json({"error": "unauthorized"}, 401)
        if self.path == "/upload":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length > 1400 * 1024 * 1024: raise ValueError("too big")
                data = json.loads(self.rfile.read(length) or b"{}")
                nick = str(data.get("nick", "")).strip()[:16] or "匿名"
                mime = str(data.get("mime", ""))
                kind = mime.split("/")[0]
                if kind not in ("image", "video", "audio"): raise ValueError("bad mime")
                raw = base64.b64decode(str(data.get("data", "")), validate=True)
                if not raw or len(raw) > 1024 * 1024 * 1024: raise ValueError("bad size")
                ext = mimetypes.guess_extension(mime) or ""
                if ext == ".jpe": ext = ".jpg"
                fname = uuid.uuid4().hex + ext
                with open(os.path.join(MEDIA, fname), "wb") as f: f.write(raw)
            except Exception as e:
                return self.send_json({"error": str(e)}, 400)
            msg = {"id": uuid.uuid4().hex, "nick": nick, "text": "",
                   "media": "/media/" + fname, "kind": kind,
                   "name": str(data.get("name", ""))[:80],
                   "ts": int(time.time() * 1000)}
            broadcast(msg)
            return self.send_json({"ok": True, "id": msg["id"]})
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
