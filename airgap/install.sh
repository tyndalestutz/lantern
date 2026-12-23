#!/usr/bin/env bash
# Rudimentary LLM airgap installer. Run once:  sudo bash ~/ai/airgap/install.sh
# Safe to re-run (it updates files and restarts the service).
set -euo pipefail

[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
OWNER="${SUDO_USER:?run via sudo from your normal account}"
SRC="$(cd "$(dirname "$0")" && pwd)"
AI="$(dirname "$SRC")"
MODEL="${MODEL:-$AI/models/Qwen_Qwen3.5-4B-Q4_K_M.gguf}"
PORT=8411

echo "== 1. service user 'llm' (no login, no home access)"
id llm &>/dev/null || useradd --system --home-dir /srv/llm --no-create-home --shell /usr/sbin/nologin llm

echo "== 2. binaries -> /opt/llm/bin, model -> /srv/llm/models"
install -d -m 755 /opt/llm/bin /srv/llm/models /etc/llm
install -m 755 "$AI/llama.cpp/build-static/bin/llama-server" "$AI/llama.cpp/build-static/bin/llama-cli" /opt/llm/bin/
DEST="/srv/llm/models/$(basename "$MODEL")"
if [[ -f "$MODEL" && "$(realpath "$MODEL")" != "$DEST" ]]; then  # move, don't copy (big models would double disk use)
    mv -f "$MODEL" "$DEST"; chown root:root "$DEST"; chmod 644 "$DEST"
fi
[[ -f "$DEST" ]] || { echo "model not found: $MODEL"; exit 1; }
ln -sfn "/srv/llm/models/$(basename "$MODEL")" /srv/llm/models/helper.gguf

echo "== 3. API key (readable by llm + $OWNER only)"
[[ -s /etc/llm/api-key ]] || head -c 32 /dev/urandom | base64 | tr -d '/+=' > /etc/llm/api-key
chown llm:"$OWNER" /etc/llm/api-key; chmod 440 /etc/llm/api-key

echo "== 4. firewall + service units"
install -m 644 "$SRC/airgap.nft" /etc/llm/airgap.nft
install -m 644 "$SRC/llm-airgap.service" "$SRC/llm-helper.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable llm-airgap.service llm-helper.service
systemctl restart llm-airgap.service
systemctl restart llm-helper.service

echo "== 5. tests (each line should say PASS)"
# sbx = same network/file sandbox the server runs under
sbx() { systemd-run --wait --pipe --quiet -p User=llm -p IPAddressDeny=any -p IPAddressAllow=localhost \
          -p "RestrictAddressFamilies=AF_INET AF_INET6" -p ProtectHome=yes "$@"; }
# t NAME CMD...: PASS if the command FAILS (i.e. it was blocked)
t() { local name=$1; shift; if "$@" </dev/null &>/dev/null; then echo "FAIL  $name"; else echo "PASS  $name"; fi; }
sbx true </dev/null &>/dev/null && echo "ok    test sandbox itself works (so PASSes below are real)" || echo "FAIL  test sandbox broken; PASSes below mean nothing"
t "llm user (firewall only) can't reach internet by IP" runuser -u llm -- curl -s -m 5 http://1.1.1.1
t "llm user (firewall only) can't reach a website"      runuser -u llm -- curl -s -m 5 https://example.com
t "sandboxed: no DNS lookups"                           sbx getent hosts example.com
t "sandboxed: no internet"                              sbx curl -s -m 5 http://1.1.1.1
t "sandboxed: can't read /home/$OWNER"                  sbx ls "/home/$OWNER"
for i in $(seq 1 60); do curl -s -m 2 "http://127.0.0.1:$PORT/health" | grep -q ok && break; sleep 1; done
if curl -s -m 2 "http://127.0.0.1:$PORT/health" | grep -q ok; then echo "PASS  server is up on 127.0.0.1:$PORT"; else echo "FAIL  server not healthy: journalctl -u llm-helper -n 50"; fi
echo "blocked packets so far:"; nft list chain inet llm_airgap output | grep -E 'counter'
echo "done. chat with:  ~/ai/bin/ask"
