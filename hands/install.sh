#!/bin/bash
# Hands v1: install the sandboxed Python calculator.  Run:  sudo bash ~/ai/hands/install.sh
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
install -m 755 -o root -g root "$HERE/llm-calc.py" /opt/llm/bin/llm-calc.py
install -m 644 -o root -g root "$HERE/llm-calc.socket" /etc/systemd/system/llm-calc.socket
install -m 644 -o root -g root "$HERE/llm-calc@.service" /etc/systemd/system/llm-calc@.service
systemctl daemon-reload
systemctl enable --now llm-calc.socket
sleep 0.5

run() {   # send code, print reply
  python3 -I -c '
import socket, sys
s = socket.create_connection(("127.0.0.1", 8412), timeout=30)
s.sendall(sys.argv[1].encode()); s.shutdown(socket.SHUT_WR)
out = b""
while True:
    b = s.recv(65536)
    if not b: break
    out += b
print(out.decode(errors="replace"))' "$1"
}
t() {     # name, code, grep pattern that means PASS
  local got; got="$(run "$2" 2>&1 || true)"
  if grep -qE "$3" <<<"$got"; then echo "PASS  $1"; else echo "FAIL  $1"; echo "      got: ${got:0:300}"; fi
}
echo "== tests (each line should say PASS)"
t "arithmetic (print)"          'print(17*23*31)'                                   '^12121'
t "arithmetic (bare expr)"      '17*23*31'                                          '^12121'
t "constants preloaded"         'e**2*(1e20)**2/(6*pi*eps0*c**3)'                   '5\.7083'
t "no internet by IP"           'import socket; socket.create_connection(("1.1.1.1",53),timeout=3)'   'Error|denied|not permitted|unreachable'
t "no DNS"                      'import socket; socket.gethostbyname("example.com")'                  'Error|denied|not permitted|gaierror'
t "can't read your home"        'open("/home/'"${SUDO_USER:?run via sudo from your own account}"'/.bashrc").read()'              'Error|denied|No such'
t "can't read the API key"      'open("/etc/llm/api-key").read()'                                     'Error|denied|No such'
t "can't write files"           'open("/opt/x","w").write("x")'                                       'Error|denied|Read-only|File size'
t "runaway code is stopped"     'while True: pass'                                                     'CPU|Killed|^$|signal|Error'
systemctl reset-failed "llm-calc@*" 2>/dev/null || true   # forget the runaway-test record
echo "done. llama will offer the python tool to the big model automatically."
