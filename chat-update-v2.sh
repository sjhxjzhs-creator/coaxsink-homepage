#!/bin/bash
set -e
DIR=/opt/coax-chat
curl -fsSL https://raw.githubusercontent.com/sjhxjzhs-creator/coaxsink-homepage/main/chat-server-v2.py -o "$DIR/server.py"
pkill -f "$DIR/server.py" 2>/dev/null || true
sleep 1
nohup python3 "$DIR/server.py" > "$DIR/server.log" 2>&1 &
sleep 2
curl -fsS http://127.0.0.1:8787/health; echo
echo "UPDATE_OK tunnel kept"
