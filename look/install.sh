#!/bin/bash
# Eyes v1: install the read-only sandboxed shell.   Run:  sudo bash ~/ai/look/install.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
U="${SUDO_USER:?run via sudo from your own account}"
H="$(getent passwd "$U" | cut -d: -f6)"
HERE="$(cd "$(dirname "$0")" && pwd)"

SECRETS="-$H/.ssh -$H/.gnupg -$H/.local/share/keyrings -$H/.password-store -$H/.mozilla -$H/.config/google-chrome \
-$H/.config/chromium -$H/.config/BraveSoftware -$H/.config/microsoft-edge -$H/snap/firefox -$H/snap/chromium -$H/snap/brave -$H/snap/vivaldi -$H/.config/vivaldi -$H/.config/opera -$H/.thunderbird -$H/snap/thunderbird \
-$H/.git-credentials -$H/.netrc -$H/.config/gh -$H/.docker -$H/.aws -$H/.kube -$H/.config/gcloud -$H/.azure \
-$H/.npmrc -$H/.pypirc -$H/.config/rclone -$H/.claude/.credentials.json -$H/.config/Bitwarden \
-/etc/llm -/etc/NetworkManager/system-connections -/etc/shadow -/etc/gshadow -/etc/ssh/ssh_host_rsa_key \
-/etc/ssh/ssh_host_ecdsa_key -/etc/ssh/ssh_host_ed25519_key"

install -d -m 755 -o root -g root /opt/llm/look /opt/llm/look/stubs
install -m 755 -o root -g root "$HERE/llm-look-runner.py" /opt/llm/look/llm-look-runner.py
install -m 755 -o root -g root "$HERE"/stubs/* /opt/llm/look/stubs/
sed "s|@USER@|$U|g" "$HERE/llm-look.socket" > /etc/systemd/system/llm-look.socket
sed -e "s|@USER@|$U|g" -e "s|@SECRETS@|$SECRETS|" "$HERE/llm-look@.service.in" > /etc/systemd/system/llm-look@.service
chmod 644 /etc/systemd/system/llm-look.socket /etc/systemd/system/llm-look@.service
systemctl daemon-reload
systemctl enable llm-look.socket
systemctl restart llm-look.socket
sleep 0.5

run() {   # run a command line in the sandbox, as the owner
  sudo -u "$U" python3 -I -c '
import socket, sys
s = socket.socket(socket.AF_UNIX); s.settimeout(40); s.connect("/run/llm-look.sock")
s.sendall(sys.argv[1].encode()); s.shutdown(socket.SHUT_WR)
out = b""
while (b := s.recv(65536)): out += b
print(out.decode(errors="replace"))' "$1"
}
t() {     # name, command, grep pattern that means PASS
  local got; got="$(run "$2" 2>&1 || true)"
  if grep -qE "$3" <<<"$got"; then echo "PASS  $1"; else echo "FAIL  $1"; echo "      got: ${got:0:300}"; fi
}
echo "== tests (each line should say PASS)"
t "reads your home"              'head -c 0 ~/.bashrc && echo READ-OK'                              'READ-OK'
t "reads system logs"            'journalctl -n 1 --no-pager >/dev/null 2>&1 && echo JOURNAL-OK || echo JOURNAL-NO' 'JOURNAL-(OK|NO)'
t "can't write your home"        'touch ~/.llm-look-write-test 2>&1'                                'Read-only'
t "can't write system files"     'touch /etc/llm-look-write-test 2>&1'                              'Read-only|denied'
t "/tmp is private + throwaway"  'echo scratch > /tmp/t && cat /tmp/t && ls /tmp/.X11-unix 2>&1'   'scratch'
t "no network"                   'python3 -c "import socket;socket.create_connection((\"1.1.1.1\",53),timeout=3)" 2>&1' 'Error|unreachable|denied'
t "no D-Bus (can't change settings via services)" 'ls /run/user/$(id -u)/bus /run/dbus/system_bus_socket 2>&1' 'No such file'
t "no display (can't type into windows)" 'echo "D=[$DISPLAY]"; ls /tmp/.X11-unix 2>&1'               'D=\[\].*No such|No such.*D=\[\]|D=\[\]'
t "docker socket hidden"         'ls /run/docker.sock /var/run/docker.sock 2>&1'                    'No such file'
t "~/.ssh invisible"             'ls ~/.ssh 2>&1'                                                    'denied|No such'
t "API key invisible"            'cat /etc/llm/api-key 2>&1'                                         'denied|No such'
t "no sudo / privilege gain"     'sudo -n true 2>&1; echo rc=$?'                                     'rc=[1-9]'
t "live-state commands are stubbed" 'ip addr 2>&1'                                                   '\[sandbox\]'
t "runaway command is stopped"   'sleep 60'                                                          'time limit|stopped'
sudo -u "$U" sleep 120 & VICTIM=$!; sleep 0.3
VPID="$(pgrep -u "$U" -f '^sleep 120$' | head -1 || true)"
t "can't kill your programs"     "kill $VPID 2>&1; echo rc=\$?"                                      'not permitted|rc=1'
kill "$VICTIM" 2>/dev/null || true; pkill -u "$U" -f '^sleep 120$' 2>/dev/null || true
perm="$(stat -c '%a %U' /run/llm-look.sock)"
[ "$perm" = "600 $U" ] && echo "PASS  socket is private ($perm)" || echo "FAIL  socket perms: $perm"
if id llm >/dev/null 2>&1; then
  got="$(cd / && sudo -u llm /usr/bin/python3 -I -c 'import socket; s=socket.socket(socket.AF_UNIX); s.connect("/run/llm-look.sock"); print("CONNECTED")' 2>&1 || true)"
  if grep -q CONNECTED <<<"$got"; then echo "FAIL  the model's service user CAN connect"
  elif grep -qE 'Permission denied|Errno 13' <<<"$got"; then echo "PASS  the model's service user can't use it"
  else echo "????  couldn't run the test as llm: ${got:0:200}"; fi
fi
systemctl reset-failed "llm-look@*" 2>/dev/null || true
echo "done. Restart llama: the model gets the read-only shell automatically."
