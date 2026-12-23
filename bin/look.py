"""llama "eyes": read-only access to this machine (see ~/ai/docs/local-access-plan.md).

Two ways the model can look:
  shell  -> one bash line run in the llm-look sandbox (read-only filesystem, no network, no D-Bus,
            no display, no privilege gain, signals/ptrace blocked). Installed by ~/ai/look/install.sh.
  probe  -> a named, reviewed set of fixed read-only commands that need the live system
            (network state, services, session, display...). Run here, as the user, no shell.

Everything that comes back passes scrub() (secret VALUES never reach the model or the screen) and is
size-capped for the model. The model never writes tool output: the client inserts it.
"""
import os, re, shutil, socket, stat, subprocess, time
from pathlib import Path

HOME = Path.home()
SOCK = "/run/llm-look.sock"
MODEL_CAP = 4000          # chars of output the model sees per run (head + tail)
RUN_TIMEOUT = 25
LOGDIR = HOME / "ai" / "logs"

# ---------------------------------------------------------------- scrubber
# Only specific SHAPES of secrets. No generic "looks random" rule: hashes, UUIDs, git SHAs, base64
# images and LaTeX must pass through untouched (see ~/ai/look/test_scrub.py).
_PEM = re.compile(r"-----BEGIN ([A-Z0-9 ]*PRIVATE KEY)-----.*?(-----END \1-----|\Z)", re.S)
_TOKENS = [
    ("github token", r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"),
    ("api key", r"(?<![A-Za-z0-9])sk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}"),
    ("huggingface token", r"\bhf_[A-Za-z0-9]{30,}"),
    ("slack token", r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    ("aws key id", r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("google api key", r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ("gitlab token", r"\bglpat-[A-Za-z0-9_-]{20,}"),
    ("jwt", r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
]
_TOKENS = [(k, re.compile(p)) for k, p in _TOKENS]
_URLCRED = re.compile(r"\b([a-z][a-z0-9+.-]*://)([^\s:/@]+):([^\s@/]+)@", re.I)
_SECRETKEY = (r"(?:password|passwd|pwd|passphrase|secret|token|api[_-]?key|apikey|private[_-]?key|"
              r"auth[_-]?token|access[_-]?key|client[_-]?secret|psk)")
_ASSIGN = re.compile(
    r"""(?imx)
    (?P<pre> ["']?[\w.-]*""" + _SECRETKEY + r"""[\w.-]*["']? \s* (?:(?<![=!<>])=(?!=)|:(?!:)) \s* )
    (?: (?P<q>["'])(?P<qv>[^"'\n]*)(?P=q) | (?P<bv>[^\s"'#,;]+) )""")
_PLACEHOLDER = re.compile(r"^(|none|null|nil|true|false|yes|no|\*+|x{3,}|<.*|\{\{.*\}\}|changeme|"
                          r"your[_-].*|example.*|redacted|\[redacted.*)$", re.I)

def _looks_like_code(v):
    # values that are code, not secrets: calls, attribute chains, lookups, variables, templates
    return bool(re.search(r"[()\[\]{}]|^\$|^%|^&|^@", v) or re.fullmatch(r"[A-Za-z_][\w]*(\.[A-Za-z_]\w*)+", v)
                or v in ("self", "None", "True", "False") or (re.fullmatch(r"[A-Za-z_]\w*", v) and len(v) < 8))

def scrub(text):
    """Replace secret values with visible [REDACTED: kind] markers. Returns (text, n_redactions)."""
    n = 0
    def sub(rx, repl, s):
        nonlocal n
        s2, k = rx.subn(repl, s); n += k; return s2
    text = sub(_PEM, lambda m: f"[REDACTED: {m.group(1).lower()}]", text)
    for kind, rx in _TOKENS:
        text = sub(rx, f"[REDACTED: {kind}]", text)
    text = sub(_URLCRED, lambda m: f"{m.group(1)}{m.group(2)}:[REDACTED]@", text)
    def assign(m):
        nonlocal n
        v = m.group("qv") if m.group("q") else m.group("bv")
        if v is None or _PLACEHOLDER.match(v.strip()) or (not m.group("q") and _looks_like_code(v)):
            return m.group(0)
        if "[REDACTED" in v:
            return m.group(0)
        n += 1
        q = m.group("q") or ""
        return f"{m.group('pre')}{q}[REDACTED: secret value]{q}"
    text = _ASSIGN.sub(assign, text)
    return text, n

# ---------------------------------------------------------------- caps / collapsing
def cap_for_model(out, cap=MODEL_CAP):
    if len(out) <= cap:
        return out
    head, tail = out[: int(cap * 0.65)], out[-int(cap * 0.3):]
    skipped = out[len(head): len(out) - len(tail)].count("\n")
    return (f"{head}\n[… {skipped} lines / {len(out) - len(head) - len(tail)} chars omitted. "
            f"Narrow the command (grep, head, -maxdepth) to see them.]\n{tail}")

def collapse(out, keep=5):
    """The one 'short form' used for /save and for older turns: first `keep` lines + a count."""
    lines = out.splitlines()
    if len(lines) <= keep:
        return out
    return "\n".join(lines[:keep]) + f"\n[… {len(lines) - keep} more lines omitted]"

# ---------------------------------------------------------------- shell (sandboxed)
def shell_ok():
    try:
        return stat.S_ISSOCK(os.stat(SOCK).st_mode) and os.access(SOCK, os.R_OK | os.W_OK)
    except OSError:
        return False

HIDDEN = re.compile(r"(\.ssh\b|\.gnupg|keyrings|\.password-store|\.mozilla|google-chrome|\.config/chromium|BraveSoftware|"
                    r"microsoft-edge|snap/(firefox|chromium|brave|vivaldi|thunderbird)|\.config/(vivaldi|opera)|\.thunderbird|"
                    r"\.git-credentials|\.netrc|\.config/gh\b|\.docker\b|\.aws\b|\.kube\b|gcloud|\.azure|\.npmrc|\.pypirc|"
                    r"rclone|\.credentials\.json|Bitwarden|/etc/llm|system-connections|/etc/g?shadow|ssh_host_|places\.sqlite|"
                    r"logins\.json|key4\.db|cookies\.sqlite)")

def hidden_hit(text):
    """The hidden-by-design path a command/code mentions, or None."""
    m = HIDDEN.search(text or "")
    return m.group(0) if m else None

def run_shell(cmd):
    """Send one bash line to the llm-look sandbox. Returns the (unscrubbed) output text."""
    if not shell_ok():
        return "(read-only shell not installed: run `sudo bash ~/ai/look/install.sh`)"
    # errors are results: never let the model throw them away (it kept hiding its own mistakes)
    cmd = re.sub(r"(?<![\w&])2>\s*/dev/null", "2>&1", cmd)
    cmd = re.sub(r"&>\s*/dev/null", "2>&1", cmd)
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(RUN_TIMEOUT + 5)
        s.connect(SOCK)
        s.sendall(cmd.encode()); s.shutdown(socket.SHUT_WR)
        buf = b""
        while chunk := s.recv(65536):
            buf += chunk
        s.close()
        out = buf.decode(errors="replace")
    except OSError as e:
        return f"(read-only shell unavailable: {e})"
    if "[sandbox] " in out and "use probe" in out:
        _log_miss("stub", cmd)
    return out.strip() or "(no output)"

# ---------------------------------------------------------------- probes (live system, fixed argv)
NAME = re.compile(r"^[A-Za-z0-9_.@:+][A-Za-z0-9_.@:+-]{0,63}$")      # unit/interface-like, no leading dash
TERM = re.compile(r"^[\w .@:+-]{1,60}$")

def _run(argv, timeout=10):
    if not shutil.which(argv[0]):
        return f"$ {' '.join(argv)}\n(not installed)"
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout,
                           env={**os.environ, "LC_ALL": "C.UTF-8", "SYSTEMD_PAGER": "", "PAGER": "cat",
                                "NO_COLOR": "1"}, stdin=subprocess.DEVNULL)
        out = (p.stdout + (p.stderr if p.stderr.strip() else "")).rstrip()
        rc = f"  [exit {p.returncode}]" if p.returncode else ""
        return f"$ {' '.join(argv)}{rc}\n{out or '(no output)'}"
    except subprocess.TimeoutExpired:
        return f"$ {' '.join(argv)}\n(timed out after {timeout}s)"

def _session_env():
    keys = ("XDG_CURRENT_DESKTOP", "XDG_SESSION_TYPE", "XDG_SESSION_DESKTOP", "DESKTOP_SESSION",
            "GDMSESSION", "DISPLAY", "WAYLAND_DISPLAY", "GDK_BACKEND", "QT_QPA_PLATFORM", "XDG_SESSION_ID")
    return "session environment (from llama's own process):\n" + "\n".join(
        f"{k}={os.environ.get(k, '(unset)')}" for k in keys)

TOOLS_TO_CHECK = ("nmcli ip ss journalctl systemctl gsettings gnome-shell xrandr upower sensors lspci lsusb "
                  "lsblk pdfinfo pdftotext tracker3 plocate locate dhclient iw iwconfig networkctl ifconfig "
                  "netstat docker snap flatpak apt dpkg git gh ssh python3 bluetoothctl wpctl pactl "
                  "powerprofilesctl timedatectl smartctl").split()

def _battery():
    bats = sorted(Path("/sys/class/power_supply").glob("BAT*"))
    if not bats:
        return "battery: none"
    b = bats[0]
    rd = lambda f: (b / f).read_text().strip() if (b / f).exists() else "?"
    ac = any((p / "online").exists() and (p / "online").read_text().strip() == "1"
             for p in Path("/sys/class/power_supply").glob("A*"))
    return f"battery: {rd('capacity')}% {rd('status').lower()}, AC {'plugged in' if ac else 'unplugged'}"

def _snapshot(_=None):
    osr = {}
    try:
        for l in Path("/etc/os-release").read_text().splitlines():
            if "=" in l:
                k, v = l.split("=", 1); osr[k] = v.strip('"')
    except OSError:
        pass
    shell = subprocess.run(["gnome-shell", "--version"], capture_output=True, text=True).stdout.strip() \
        if shutil.which("gnome-shell") else "(no gnome-shell)"
    mem = Path("/proc/meminfo").read_text().split("\n")
    mi = {l.split(":")[0]: int(l.split()[1]) for l in mem if l.strip()}
    du = shutil.disk_usage("/")
    have = [t for t in TOOLS_TO_CHECK if shutil.which(t)]
    missing = [t for t in TOOLS_TO_CHECK if not shutil.which(t)]
    return "\n".join([
        f"time: {time.strftime('%Y-%m-%d %H:%M:%S %Z (UTC%z), %A')}",
        f"os: {osr.get('PRETTY_NAME', '?')} · kernel {os.uname().release} · host arch {os.uname().machine}",
        f"desktop: {os.environ.get('XDG_CURRENT_DESKTOP', '?')} · session {os.environ.get('XDG_SESSION_TYPE', '?')} · {shell}",
        _battery(),
        f"memory: {mi.get('MemAvailable', 0) / 1048576:.1f} GiB available of {mi.get('MemTotal', 0) / 1048576:.1f} GiB",
        f"disk /: {du.free / 1e9:.0f} GB free of {du.total / 1e9:.0f} GB",
        f"commands present: {' '.join(have)}",
        f"commands NOT installed: {' '.join(missing) or '(none)'}",
    ])

def _secrets_meta(_=None):
    """Key/credential METADATA only. Never opens a private key, token or password file for reading."""
    out = []
    ssh = HOME / ".ssh"
    if ssh.is_dir():
        st = ssh.stat()
        out.append(f"~/.ssh exists, mode {stat.filemode(st.st_mode)} ({oct(st.st_mode & 0o777)}), "
                   f"owner {'you' if st.st_uid == os.getuid() else st.st_uid}")
        for f in sorted(ssh.iterdir()):
            s = f.stat()
            kind = "public key" if f.suffix == ".pub" else ("config" if f.name in ("config", "known_hosts",
                    "known_hosts.old", "authorized_keys") else "PRIVATE (contents never read)")
            line = f"  {f.name:<24} {stat.filemode(s.st_mode)} {oct(s.st_mode & 0o777)}  {kind}"
            if f.suffix == ".pub" and shutil.which("ssh-keygen"):
                fp = subprocess.run(["ssh-keygen", "-l", "-f", str(f)], capture_output=True, text=True).stdout.strip()
                line += f"\n      fingerprint: {fp}"
            out.append(line)
        cfg = ssh / "config"
        if cfg.is_file():       # not secret: which hosts use which key files
            keep = [l.strip() for l in cfg.read_text(errors="replace").splitlines()
                    if l.strip().lower().startswith(("host ", "hostname", "user ", "identityfile", "identitiesonly", "port "))]
            out.append("~/.ssh/config (host/key lines):\n    " + ("\n    ".join(keep[:40]) or "(no host entries)"))
        kh = ssh / "known_hosts"
        if kh.is_file():
            lines = [l for l in kh.read_text(errors="replace").splitlines() if l and not l.startswith("#")]
            hashed = sum(1 for l in lines if l.startswith("|1|"))
            names = sorted({l.split()[0] for l in lines if not l.startswith("|1|")})
            out.append(f"~/.ssh/known_hosts: {len(lines)} entries ({hashed} hashed)" +
                       (f"; hosts: {', '.join(names[:20])}" if names else ""))
        out.append("NOTE: whether a key is registered on GitHub/GitLab can't be checked offline "
                   "(the user can run `ssh -T git@github.com` themselves).")
    else:
        out.append("~/.ssh: does not exist")
    if shutil.which("ssh-add"):
        r = subprocess.run(["ssh-add", "-l"], capture_output=True, text=True, timeout=5)
        out.append("keys loaded in ssh-agent: " + ((r.stdout or r.stderr).strip() or "(none)"))
    if shutil.which("git"):
        h = subprocess.run(["git", "config", "--global", "--get-all", "credential.helper"], capture_output=True, text=True).stdout.strip()
        out.append(f"git credential helper: {h or '(none configured)'}")
        for k in ("user.name", "user.email", "user.signingkey", "gpg.format", "commit.gpgsign"):
            v = subprocess.run(["git", "config", "--global", "--get", k], capture_output=True, text=True).stdout.strip()
            if v:
                out.append(f"git {k}: {v}")
    ghh = HOME / ".config" / "gh" / "hosts.yml"
    if ghh.exists():
        # read ONLY host names and user names; token lines are never kept
        hosts = [l.rstrip(":") for l in ghh.read_text().splitlines() if l and not l[0].isspace()]
        users = [l.split(":", 1)[1].strip() for l in ghh.read_text().splitlines() if l.strip().startswith("user:")]
        out.append(f"gh CLI: stored login for {', '.join(hosts) or '?'} (user {', '.join(sorted(set(users))) or '?'}); "
                   f"hosts.yml mode {oct(ghh.stat().st_mode & 0o777)}")
    else:
        out.append("gh CLI: no hosts.yml (no stored login, or it lives in the system keyring)")
    for p in (".git-credentials", ".netrc", ".gnupg", ".password-store", ".local/share/keyrings", ".aws", ".docker/config.json"):
        q = HOME / p
        if q.exists():
            out.append(f"{'~/' + p}: present, mode {oct(q.stat().st_mode & 0o777)}")
    if shutil.which("gpg"):
        r = subprocess.run(["gpg", "--list-secret-keys", "--keyid-format", "long"], capture_output=True, text=True, timeout=5)
        out.append("gpg secret keys (ids only):\n" + (r.stdout.strip() or "(none)"))
    return "\n".join(out)

def _lines(*argvs):
    return lambda arg=None: "\n\n".join(_run(a) for a in argvs)

def _net_log(arg=None):
    mins = int(arg) if arg and str(arg).isdigit() else 30
    r = _run(["journalctl", "-u", "NetworkManager", "-u", "wpa_supplicant", "--since", f"-{mins}min",
              "-o", "short-iso", "--no-pager"], timeout=15)
    keep = re.compile(r"state change|CTRL-EVENT|dhcp|DHCP|reason|Activation|connectivity|fail|error|warn|"
                      r"lease|associat|deauth|roam|beacon", re.I)
    lines = r.splitlines()
    kept = [lines[0]] + [l for l in lines[1:] if keep.search(l)]
    return "\n".join(kept[-120:]) + f"\n[{len(lines) - 1} log lines in the last {mins} min; {len(kept) - 1} relevant shown (max 120)]"

def _services(arg=None):
    if arg:
        return "\n\n".join([_run(["systemctl", "status", arg, "--no-pager", "-n", "15"]),
                            _run(["systemctl", "--user", "status", arg, "--no-pager", "-n", "15"])])
    return _lines(["systemctl", "--failed", "--no-pager"], ["systemctl", "--user", "--failed", "--no-pager"],
                  ["systemctl", "list-timers", "--no-pager"])()

def _find_indexed(arg=None):
    if not arg:
        return "probe find_indexed needs a search term"
    return _run(["tracker3", "search", "--limit=40", arg], timeout=15)

def _llm_stack(_=None):
    return _lines(["systemctl", "status", "llm-helper", "llm-airgap", "llm-calc.socket", "llm-look.socket",
                   "--no-pager", "-n", "0"])()

PROBES = {
    "snapshot": (_snapshot, "time/date/timezone, OS, desktop + session type, battery, memory, disk, which commands exist"),
    "net": (_lines(["nmcli", "general", "status"], ["nmcli", "device", "status"],
                   ["nmcli", "-f", "NAME,TYPE,DEVICE", "connection", "show", "--active"],
                   ["ip", "-brief", "address"], ["ip", "route"], ["resolvectl", "dns"],
                   ["nmcli", "networking", "connectivity"]),
            "live network state: devices, active connection, IPs, routes, DNS, connectivity"),
    "wifi": (_lines(["nmcli", "-f", "IN-USE,BSSID,SSID,CHAN,RATE,SIGNAL,SECURITY", "device", "wifi", "list", "--rescan", "no"],
                    ["nmcli", "-f", "NAME,TYPE,AUTOCONNECT,AUTOCONNECT-PRIORITY", "connection", "show"]),
             "Wi-Fi networks in range + all saved connection profiles (names/autoconnect/priority; never passwords)"),
    "ports": (_lines(["ss", "-tulpn"]), "listening TCP/UDP ports and which of the user's programs own them"),
    "net_log": (_net_log, "recent NetworkManager / Wi-Fi / DHCP log lines; arg = minutes back (default 30)"),
    "procs": (lambda a=None: "\n\n".join("\n".join(_run(argv).splitlines()[:27]) for argv in (
                  ["ps", "-eo", "pid,user,%cpu,%mem,etime,comm", "--sort=-%cpu"],
                  ["ps", "-eo", "pid,user,%mem,rss,comm", "--sort=-%mem"])) +
                  f"\n[top 25 of {len(os.listdir('/proc'))} /proc entries; use shell `ps`/`pgrep` for more]",
              "top 25 processes by CPU and by memory"),
    "services": (_services, "failed system/user services and timers; arg = a unit name for its status"),
    "session": (lambda a=None: _session_env() + "\n\n" + _lines(
                    ["loginctl", "show-session", os.environ.get("XDG_SESSION_ID", "auto"), "-p", "Type", "-p", "Desktop",
                     "-p", "Remote", "-p", "State", "-p", "Class"],
                    ["gnome-shell", "--version"], ["gnome-extensions", "list", "--enabled"])(),
                "desktop session: GNOME version, X11 vs Wayland, session env, enabled extensions"),
    "display": (_lines(["xrandr", "--query"], ["glxinfo", "-B"],
                       ["gsettings", "get", "org.gnome.desktop.interface", "text-scaling-factor"],
                       ["gsettings", "get", "org.gnome.mutter", "experimental-features"]),
                "monitors, resolutions, GPU/renderer, scaling"),
    "power": (_lines(["upower", "-d"], ["powerprofilesctl", "get"]), "battery/AC details and power profile"),
    "audio": (_lines(["wpctl", "status"], ["pactl", "info"]), "audio server, devices, defaults"),
    "bluetooth": (_lines(["bluetoothctl", "show"], ["bluetoothctl", "devices", "Paired"]), "bluetooth adapter and paired devices"),
    "time": (_lines(["timedatectl", "status"]), "clock, time zone, NTP sync"),
    "packages_live": (_lines(["snap", "list"], ["flatpak", "list", "--columns=application,version"]), "snaps and flatpaks"),
    "containers": (_lines(["docker", "ps", "-a"], ["docker", "images"]), "docker containers and images"),
    "printers": (_lines(["lpstat", "-p", "-d"]), "printers"),
    "find_indexed": (_find_indexed, "search GNOME's file index (tracker3); arg = search term"),
    "secrets_meta": (_secrets_meta, "SSH/GPG/git/gh key and credential METADATA (names, permissions, fingerprints); never values"),
    "llm_stack": (_llm_stack, "status of llama's own services (model server, airgap, sandboxes)"),
}
ARG_RULE = {"net_log": re.compile(r"^\d{1,4}$"), "services": NAME, "find_indexed": TERM}

def run_probe(name, arg=None):
    if name not in PROBES:
        return f"(no probe named {name!r}. Available: {', '.join(PROBES)})"
    if arg in ("", None):
        arg = None
    elif name not in ARG_RULE or not ARG_RULE[name].match(str(arg)):
        return f"(probe {name} doesn't take that argument: {arg!r})"
    try:
        return PROBES[name][0](arg)
    except Exception as e:      # a probe must never crash the chat
        return f"(probe {name} failed: {type(e).__name__}: {e})"

def _log_miss(kind, what):
    try:
        LOGDIR.mkdir(parents=True, exist_ok=True)
        with open(LOGDIR / "probe-misses.log", "a") as f:
            f.write(f"{time.strftime('%F %T')}\t{kind}\t{what[:300]}\n")
        os.chmod(LOGDIR / "probe-misses.log", 0o600)
    except OSError:
        pass

def log_miss(what):
    _log_miss("needs-user", what)

# ---------------------------------------------------------------- tool definitions for the model
def tool_defs(shell_available):
    defs = [{"type": "function", "function": {
        "name": "probe",
        "description": ("Read LIVE system state that needs a running service (network, Wi-Fi, processes, services, "
                        "desktop session, display, power, audio, bluetooth, clock, containers, key metadata). "
                        "Read-only, fixed commands. Probes: " +
                        "; ".join(f"{k}: {v[1]}" for k, v in PROBES.items())),
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string", "enum": list(PROBES)},
            "arg": {"type": "string", "description": "optional: unit name (services), minutes (net_log), search term (find_indexed)"}},
            "required": ["name"]}}}]
    if shell_available:
        defs.insert(0, {"type": "function", "function": {
            "name": "shell",
            "description": ("Run ONE bash command line (pipes OK) in a READ-ONLY sandbox on this machine as the user: "
                            "it can read files (home, /etc, /var/log, /proc, /sys, journals, package db, configs, PDFs via "
                            "pdftotext) but CANNOT write anything (except a throwaway /tmp), has NO network, NO D-Bus, NO display. "
                            "Inside it, live-state commands (ip, ss, nmcli, systemctl, loginctl, xrandr...) are stubbed: use "
                            "the probe tool for those. Secret files (~/.ssh private keys, keyrings, browser profiles, "
                            "credential stores) are invisible. 20 s limit. Prefer narrow commands (grep, head, find -maxdepth). "
                            "To find the user's files by topic use `hunt WORD [WORD...] [--in DIR]`: searches names AND "
                            "contents of their files, ranked, skipping caches/code noise (one look instead of five). "
                            "Error messages are always shown (2>/dev/null is turned into 2>&1)."),
            "parameters": {"type": "object", "properties": {"command": {"type": "string", "description": "bash command line"}},
                           "required": ["command"]}}})
    return defs

EYES_PROMPT = """
EYES: you can look at THIS machine (read-only): `probe` for live state, {shell}
- The user's machine is offline-private: looking is allowed and encouraged when the question is about this
  computer (setup, configs, files, network, "is X configured right", "where did I save Y").
- NEVER state what a command shows unless you ran it in this answer and it appears in the tool output. Quote
  the relevant lines. If you didn't check, say "I haven't checked" or check. Never invent command output,
  paths, versions, IPs, file names or settings.
- Errors are results: report "not installed", "permission denied", "[sandbox] ... use probe" honestly.
  Never discard errors (no `2>/dev/null`): they tell you what is blocked or missing.
- Empty output is NOT proof that something doesn't exist. If a look was blocked, cut by the budget, hidden
  (secret folders are invisible by design), or done in the python CALCULATOR (which can't see this machine),
  that item is UNCHECKED: say "not checked" and why. Never conclude "not found" from it.
- For multi-part questions, label each part: checked (quote the evidence) or not checked.
- Reuse before re-running: output you already have (this turn or earlier) often answers the question
  (e.g. probe net already contains `nmcli device status`). Quote it and say when it was taken.
- Pass on caveats a probe states (e.g. "can't be checked offline"); don't upgrade "looks set up" to "works".
- Hunting for the USER's files: start with `hunt` and several related words (a note about a furnace filter
  might say "filter", "hvac", "MERV", "16x25" and never "furnace"). Open the best candidates (cat/head) and
  check they actually contain the answer: a file NAMED right can be empty of it. Show candidates with dates.
- HIDDEN BY DESIGN (you will see nothing, or "No such file", for these): browser profiles and bookmarks
  (~/snap/firefox, ~/.mozilla, chrome/chromium), ~/.ssh, ~/.gnupg, keyrings, password stores, cloud/CLI
  credentials (.aws, .config/gh, .docker, .kube, .netrc, .git-credentials). For questions about them say
  "couldn't check: hidden from me on purpose" (secrets_meta gives safe metadata for keys) and don't hunt
  for other ways in.
- Labels: checked = you saw evidence; couldn't check = blocked/hidden/denied; not checked = you ran out of
  looks or didn't try. "Searched X, found nothing" is checked, with where you searched.
- Don't inflate log events: a beacon loss or signal change is not a disconnect unless the log says so.
- Budget: at most 8 looks (shell + probe) per question. If not done by then, report what you found and ask
  whether to keep looking.
- Secret VALUES (private keys, tokens, passwords) are never available, by design. For "are my keys set up",
  use probe secrets_meta (metadata only). Never try to get around this.
- If you need something you can't run (root-only, or a live-state command no probe covers), say so and give
  the exact read-only command for the user to run themselves.
- Changing anything (settings, files, connections) is NOT possible yet: propose the change as a command for
  the user, clearly marked as a change.
"""
