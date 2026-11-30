# Phone Senses helper (runs on your phone)

A small Python HTTP server that runs inside **Termux** on your Android phone. It wraps a fixed
set of `termux-*` commands (from Termux:API) behind an HMAC-signed JSON API. Standard library only.
No shell is used, and every endpoint runs a fixed command with validated input.

## Install (in Termux)
```bash
pkg update && pkg upgrade -y
pkg install -y python termux-api openssl-tool
pip install phone-senses
phone-senses-helper --pair                # prints the pairing line once
```
Then run it with `phone-senses-helper` in place of `python phone_helper/helper.py` below.

**Or from source, in one command:** `setup.sh` installs Python, Termux:API and openssl, runs `--pair`, registers a
Termux:Boot start script and starts the helper:
```bash
pkg update && pkg upgrade -y && pkg install -y git
git clone https://github.com/LSUDOKO/Phone-Senses.git
cd Phone-Senses
bash phone_helper/setup.sh                # or: bash phone_helper/setup.sh <Tailscale 100.x IP>
```
Either way, `--pair` prints **one pairing line** once:

```
ps1|https://192.168.1.20:8765|<secret>|<certificate SHA-256>
```
Paste the whole line into the Hermes plugin setting **helper_token**. With openssl installed, `--pair`
also makes a self-signed certificate and the helper serves HTTPS; the plugin pins exactly that
certificate. Without openssl the line starts with `http://` (use Tailscale then).

## Run
```bash
termux-wake-lock                                          # keep running with the screen off
python phone_helper/helper.py --host 0.0.0.0 --port 8765  # or --host <your Tailscale 100.x IP>
```
The pairing line already holds the address; set **helper_url** only to override it.
Check from the laptop: `curl -k https://<phone-ip>:8765/v1/ping` prints `{"ok": true}`.

While it runs, the helper shows an ongoing notification "Phone Senses helper running".
Stop it with Ctrl+C in Termux.

## Try it on a laptop (no phone)
```bash
python phone_helper/helper.py --pair --secret-file /tmp/ps-secret
python phone_helper/helper.py --mock --secret-file /tmp/ps-secret --port 8765
```
`--mock` serves synthetic data from `mock_data/` (fake names, +91 9000000xxx numbers).

## Options
| Flag | Default | Meaning |
|---|---|---|
| `--host` | `127.0.0.1` | Address to listen on |
| `--port` | `8765` | Port |
| `--pair` | | Create a new pairing secret and certificate (rotating the old ones), print the pairing line and exit. Use with `--host` to put a Tailscale IP in the line |
| `--no-tls` | | Serve plain HTTP even if a certificate exists (with `--pair`: make no certificate) |
| `--mock` | | Serve fixture data instead of running Termux:API |
| `--secret-file` | `~/.phone-senses/secret` | Where the pairing secret is stored (mode 600) |

## Troubleshooting
| Symptom | Fix |
|---|---|
| A command times out right after install | Open the Termux:API app once, or force-stop it in Android Settings > Apps > Termux:API |
| Speaking or ringing never makes a sound | Text-to-speech can jam after an interrupted call: force-stop Termux:API (as above) |
| Notifications come back empty | Turn on Notification access for Termux:API |
| Location times out | Allow location "all the time" for Termux:API (Android 10+ needs background location) |
| Clipboard reads come back empty | Android only lets the foreground app read the clipboard: keep Termux open on screen |

## Security
- Requests must be signed: `X-PS-Timestamp`, `X-PS-Nonce`, `X-PS-Signature`
  (HMAC-SHA256 over method, path with query, timestamp, nonce and body hash). The secret is never sent.
- Clock skew over 60 s, reused nonces and bad signatures are rejected.
- 10 requests per second overall; SMS sending and calls limited to 5 per minute.
- The log shows method, path and status only. It never logs message text or numbers.
- Use it **only on your own phone**.
