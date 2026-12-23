#!/usr/bin/python3 -I
"""One read-only sandboxed bash command per connection (systemd socket activation, Accept=yes).
stdin = the command line, stdout = combined output + "[exit N]". The read-only-ness is enforced by the
unit (llm-look@.service), not by this script; this script only adds limits and a clean environment."""
import os, resource, subprocess, sys

cmd = sys.stdin.buffer.read(16384).decode(errors="replace").strip()
if not cmd:
    sys.exit(0)
home = os.path.expanduser("~")
env = {"HOME": home, "USER": os.environ.get("USER", ""), "LOGNAME": os.environ.get("USER", ""),
       "PATH": "/opt/llm/look/stubs:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
       "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8", "TERM": "dumb", "PAGER": "cat", "SYSTEMD_PAGER": "",
       "NO_COLOR": "1", "TMPDIR": "/tmp"}

def limits():
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    resource.setrlimit(resource.RLIMIT_FSIZE, (64 << 20, 64 << 20))   # /tmp scratch only, 64 MB per file

CAP = 512 * 1024
# Output goes to a file in the sandbox's private /tmp. On timeout we just report and exit: systemd then
# kills everything left in this unit's cgroup (the unit forbids kill() so the command can't signal the
# user's other programs; that also means we don't signal our own children).
import tempfile
try:
    with tempfile.TemporaryFile() as f:
        p = subprocess.Popen(["/bin/bash", "--noprofile", "--norc", "-c", cmd], cwd=home, env=env,
                             stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, preexec_fn=limits)
        try:
            rc = p.wait(timeout=20)
            tail = f"[exit {rc}]"
        except subprocess.TimeoutExpired:
            tail = "[stopped: 20 s time limit]"
        f.seek(0)
        out = f.read(CAP + 1)
    if len(out) > CAP:
        out = out[:CAP] + b"\n[output truncated at 512 KB]"
    sys.stdout.buffer.write(out.rstrip() + f"\n{tail}\n".encode())
    sys.stdout.flush()
    os._exit(0)
except Exception as e:
    print(f"[runner error: {type(e).__name__}: {e}]")
