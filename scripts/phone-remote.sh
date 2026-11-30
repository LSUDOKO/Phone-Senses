#!/usr/bin/env bash
# Run on the phone, in Termux, from the Phone-Senses folder:
#   bash scripts/phone-remote.sh                  # read-only tools
#   bash scripts/phone-remote.sh --allow-actions  # also SMS send, call, photo, OTP reveal
# Starts the phone helper and the MCP server on 127.0.0.1, opens a Cloudflare quick tunnel
# (no account needed) and prints the connector URL for claude.ai, the Claude apps or Claude Code.
# Ctrl+C stops everything. The tunnel URL changes on every start.
# Ports: HELPER_PORT (default 8765) and MCP_PORT (default 8766).
set -euo pipefail
cd "$(dirname "$0")/.."
HELPER_PORT=${HELPER_PORT:-8765}
MCP_PORT=${MCP_PORT:-8766}
command -v cloudflared >/dev/null || { echo "Install cloudflared first: pkg install cloudflared"; exit 1; }
[ -s "$HOME/.phone-senses/secret" ] || python phone_helper/helper.py --pair
command -v termux-wake-lock >/dev/null && termux-wake-lock || true

log=$(mktemp)
trap 'kill $(jobs -p) 2>/dev/null; rm -f "$log"; command -v termux-wake-unlock >/dev/null && termux-wake-unlock' EXIT
parts=2
if python -c "import sys,urllib.request; urllib.request.urlopen(sys.argv[1], timeout=2)" \
     "http://127.0.0.1:$HELPER_PORT/v1/ping" 2>/dev/null; then
  echo "Using the phone helper already running on port $HELPER_PORT."
else
  python phone_helper/helper.py ${PS_HELPER_ARGS:-} --host 127.0.0.1 --port "$HELPER_PORT" >/dev/null &
  parts=3
fi
PHONE_SENSES_URL=http://127.0.0.1:$HELPER_PORT PHONE_SENSES_SECRET="$HOME/.phone-senses/secret" \
  python mcp_server/server.py --http --host 127.0.0.1 --port "$MCP_PORT" "$@" >/dev/null &
cloudflared tunnel --no-autoupdate --url "http://127.0.0.1:$MCP_PORT" >"$log" 2>&1 &

echo "Starting the tunnel..."
url=""
for _ in $(seq 60); do
  url=$(grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' "$log" | head -1 || true)
  [ -n "$url" ] && [ -s "$HOME/.phone-senses/mcp-key" ] && break
  [ "$(jobs -rp | wc -l)" -eq "$parts" ] || { echo "A part stopped early (port in use? try HELPER_PORT=/MCP_PORT=)."; exit 1; }
  sleep 1
done
[ -n "$url" ] || { echo "The tunnel did not start:"; tail -5 "$log"; exit 1; }
echo
echo "Connector URL (anyone with it can read your phone, keep it secret):"
echo "  $url/mcp/$(cat "$HOME/.phone-senses/mcp-key")"
echo
echo "Running. Ctrl+C to stop."
wait
