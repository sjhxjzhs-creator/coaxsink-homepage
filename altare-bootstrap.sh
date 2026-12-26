#!/usr/bin/env bash
# coax Altare bootstrap — paste once in the Altare console web terminal.
# Installs basic tools + an hourly sentinel that watches Kai's homepage
# and this machine's health, rendering /opt/coax/www/status.html (port 8080).
# No proxy/node use. Safe to re-run.
set -u
export DEBIAN_FRONTEND=noninteractive

echo "== [1/5] install basic tools =="
apt-get update -qq && apt-get install -y -qq curl wget python3 git htop nano ca-certificates tzdata >/dev/null 2>&1
echo "tools: $(python3 --version 2>&1), curl $(curl --version | head -1 | awk '{print $2}')"

echo "== [2/5] timezone + dirs =="
ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime 2>/dev/null || true
mkdir -p /opt/coax/www /opt/coax/logs

echo "== [3/5] sentinel script =="
cat > /opt/coax/sentinel.py <<'PYEOF'
import json, os, ssl, socket, subprocess, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta

CST = timezone(timedelta(hours=8))
LOG = "/opt/coax/logs/sentinel.jsonl"
PAGE = "/opt/coax/www/status.html"

def check_http(url, timeout=10):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "coax-sentinel/1.0"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return {"url": url, "ok": True, "status": r.status}
    except urllib.error.HTTPError as e:
        return {"url": url, "ok": e.code < 500, "status": e.code}
    except Exception as e:
        return {"url": url, "ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}

def check_tls(host, timeout=10):
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((host, 443), timeout=timeout) as s:
            with ctx.wrap_socket(s, server_hostname=host) as ss:
                cert = ss.getpeercert()
        return {"host": host, "ok": True, "not_after": cert.get("notAfter", "")}
    except Exception as e:
        return {"host": host, "ok": False, "error": type(e).__name__ + ": " + str(e)[:120]}

def sh(cmd):
    try:
        return subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=15).stdout.strip()
    except Exception:
        return ""

now = datetime.now(CST)
checks = [
    check_http("http://coaxsink.localhost.cc/"),
    check_http("https://coaxsink.localhost.cc/"),
    check_http("https://archil.com/holiday-hackathon"),
]
tls = check_tls("coaxsink.localhost.cc")
machine = {
    "hostname": socket.gethostname(),
    "uptime": sh("uptime -p"),
    "load": sh("cut -d' ' -f1-3 /proc/loadavg"),
    "mem": sh("free -h | awk 'NR==2{print $3\" / \"$2}'"),
    "disk": sh("df -h / | awk 'NR==2{print $3\" / \"$2\" (\"$5\")\"}'"),
}
record = {"at": now.isoformat(), "checks": checks, "tls": tls, "machine": machine}
with open(LOG, "a") as f:
    f.write(json.dumps(record, ensure_ascii=False) + "\n")

def row(c):
    mark = "OK" if c.get("ok") else "FAIL"
    detail = ("HTTP " + str(c["status"])) if "status" in c else c.get("error", "")
    color = "#2e7d32" if c.get("ok") else "#c62828"
    return f'<tr><td>{c["url"]}</td><td style="color:{color};font-weight:700">{mark}</td><td>{detail}</td></tr>'

tls_detail = ("valid until " + tls["not_after"]) if tls.get("ok") else tls.get("error", "")
tls_color = "#2e7d32" if tls.get("ok") else "#c62828"
rows = "\n".join(row(c) for c in checks)
html = f"""<!doctype html><html lang="zh"><head><meta charset="utf-8">
<title>coax sentinel · ubuntu-sg</title>
<style>body{{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#222}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ddd;padding:8px;text-align:left}}
.meta{{color:#666;font-size:14px}}</style></head><body>
<h1>🍯 coax sentinel</h1>
<p class="meta">ubuntu-sg (Altare Always Free · 4 GiB / 125% CPU / 15 GiB) · last check {now.strftime('%Y-%m-%d %H:%M:%S')} CST · hourly</p>
<table><tr><th>target</th><th>state</th><th>detail</th></tr>
{rows}
<tr><td>TLS coaxsink.localhost.cc</td><td style="color:{tls_color};font-weight:700">{'OK' if tls.get('ok') else 'FAIL'}</td><td>{tls_detail}</td></tr>
</table>
<p class="meta">host {machine['hostname']} · {machine['uptime']} · load {machine['load']} · mem {machine['mem']} · disk {machine['disk']}</p>
</body></html>"""
with open(PAGE, "w") as f:
    f.write(html)
print("sentinel ok:", now.isoformat(), "| tls:", tls.get("ok"), "| http checks:", [c.get("ok") for c in checks])
PYEOF

echo "== [4/5] systemd units =="
cat > /etc/systemd/system/coax-sentinel.service <<'EOF'
[Unit]
Description=coax hourly sentinel check
After=network-online.target
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 /opt/coax/sentinel.py
EOF
cat > /etc/systemd/system/coax-sentinel.timer <<'EOF'
[Unit]
Description=Run coax sentinel hourly
[Timer]
OnBootSec=2min
OnUnitActiveSec=1h
Persistent=true
[Install]
WantedBy=timers.target
EOF
cat > /etc/systemd/system/coax-www.service <<'EOF'
[Unit]
Description=coax status page on :8080
After=network-online.target
[Service]
ExecStart=/usr/bin/python3 -m http.server 8080 --directory /opt/coax/www
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable --now coax-sentinel.timer coax-www.service >/dev/null 2>&1

echo "== [5/5] first run + verify =="
python3 /opt/coax/sentinel.py
sleep 1
echo "--- localhost:8080 ---"
curl -s -o /dev/null -w "status page HTTP %{http_code}\n" http://127.0.0.1:8080/status.html
echo "--- listening ports ---"
ss -tlnp 2>/dev/null | head -12
echo "--- timers ---"
systemctl list-timers coax-sentinel.timer --no-pager 2>/dev/null | head -4
echo "== DONE: screenshot these last lines back to coax =="
