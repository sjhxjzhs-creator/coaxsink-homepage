#!/bin/bash
# coax chatroom on LightVela: backend + cloudflared quick tunnel. Idempotent-ish.
set -e
DIR=/opt/coax-chat
mkdir -p "$DIR"
curl -fsSL https://raw.githubusercontent.com/sjhxjzhs-creator/coaxsink-homepage/main/chat-server.py -o "$DIR/server.py"
if [ ! -x "$DIR/cloudflared" ]; then
  curl -fsSL https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -o "$DIR/cloudflared"
  chmod +x "$DIR/cloudflared"
fi
pkill -f "$DIR/server.py" 2>/dev/null || true
pkill -f "cloudflared tunnel" 2>/dev/null || true
sleep 1
nohup python3 "$DIR/server.py" > "$DIR/server.log" 2>&1 &
sleep 2
curl -fsS http://127.0.0.1:8787/health; echo
nohup "$DIR/cloudflared" tunnel --url http://127.0.0.1:8787 --no-autoupdate > "$DIR/tunnel.log" 2>&1 &
for i in $(seq 1 30); do
  URL=$(grep -oE 'https://[a-z0-9-]+\.trycloudflare\.com' "$DIR/tunnel.log" | head -1)
  [ -n "$URL" ] && break
  sleep 2
done
echo "========================================"
echo "CHAT_URL=$URL"
echo "把上面这一行 CHAT_URL 发给 coax"
echo "========================================"
