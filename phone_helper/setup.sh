#!/usr/bin/env bash
# One-command Phone Senses setup in Termux. Run from the repo folder:
#
#     bash phone_helper/setup.sh              # Wi-Fi: the pairing line uses the phone's Wi-Fi address
#     bash phone_helper/setup.sh 100.x.y.z    # Tailscale: put the phone's Tailscale IP in the pairing line
#
# It installs Python, Termux:API and openssl (for HTTPS), creates the pairing secret and certificate,
# prints ONE line to paste into Hermes, registers a Termux:Boot start script, and starts the helper.
set -euo pipefail

cd "$(dirname "$0")/.."
REPO="$PWD"
HOST="${1:-0.0.0.0}"

pkg install -y python termux-api openssl-tool

python phone_helper/helper.py --pair --host "$HOST"

# Start again after a reboot (needs the Termux:Boot app from F-Droid; harmless without it).
mkdir -p "$HOME/.termux/boot" "$HOME/.phone-senses"
cat > "$HOME/.termux/boot/phone-senses" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
cd "$REPO" && exec python phone_helper/helper.py --host 0.0.0.0 >> "$HOME/.phone-senses/helper.log" 2>&1
EOF
chmod 700 "$HOME/.termux/boot/phone-senses"

echo
echo "Paste the ps1|... line above into Hermes: Settings > Plugins > Phone Senses > helper_token."
echo "Starting the helper now (Ctrl+C stops it; it also starts on boot with Termux:Boot)."
termux-wake-lock || true
exec python phone_helper/helper.py --host 0.0.0.0
