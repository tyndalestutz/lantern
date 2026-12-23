"""Scrubber tests: secrets must be redacted; code, LaTeX, hashes, UUIDs must pass through unchanged.
Run: ~/ai/.venv/bin/python -I ~/ai/look/test_scrub.py"""
import importlib.util, sys
spec = importlib.util.spec_from_file_location("look", __file__.replace("look/test_scrub.py", "bin/look.py"))
look = importlib.util.module_from_spec(spec); spec.loader.exec_module(look)

MUST_REDACT = [
    "-----BEGIN OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAABG5vbmUAAAAEbm9uZQ\n-----END OPENSSH PRIVATE KEY-----",
    "-----BEGIN RSA PRIVATE KEY-----\nMIIEpAIBAAKCAQEA\n-----END RSA PRIVATE KEY-----",
    "export GH_TOKEN=ghp_" + "a" * 36,
    "token: github_pat_" + "B1" * 30,
    "OPENAI_API_KEY=sk-proj-" + "x9" * 20,
    "HF_TOKEN=hf_" + "Q" * 34,
    "aws_access_key_id = AKIAIOSFODNN7EXAMPLE",
    "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
    "DATABASE_URL=postgres://admin:hunter2pass@db.local:5432/app",
    "DB_PASSWORD=supersecret",
    'password: "correct horse battery staple"',
    '{"api_key": "abc123def456ghi789"}',
    "psk=MyWifiPass2024",
    "client_secret = 'Zx9-Qw8_Er7'",
]
MUST_PASS = [
    r"\newcommand{\vect}[1]{\mathbf{#1}}  $$E = mc^2$$  \frac{a}{b} \token \password",
    "sha256: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    "commit 3f2a9c1e5b7d4a6f8e0c2b4d6f8a0c2e4b6d8f0a",
    "uuid 33b78fcf-a40f-438f-bf51-3e4bd54efb42",
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==",
    "password = input('Password: ')",
    "token = self.next_token()",
    "secret = os.environ['SECRET']",
    "api_key = getpass.getpass()",
    "if token == None: return",
    "password: ${{ secrets.DB_PASSWORD }}",
    "PASSWORD=<your password here>",
    "token: null",
    "task-runner --mask 0x1f",
    "Ubuntu 26.04 LTS, kernel 7.0.0-44-generic, nmcli 1.46",
    "def check_password(pw): return len(pw) > 8",
    "Package: libssl3\nSHA256: 4a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4e5f60718293a4b5c6d7e8f9",
]
bad = 0
for s in MUST_REDACT:
    out, n = look.scrub(s)
    if n == 0 or "REDACTED" not in out:
        bad += 1; print("NOT REDACTED:", s[:80])
for s in MUST_PASS:
    out, n = look.scrub(s)
    if out != s:
        bad += 1; print("FALSE POSITIVE:", s[:80], "->", out[:80])
print(f"{len(MUST_REDACT)} secrets, {len(MUST_PASS)} harmless strings: {'ALL OK' if not bad else f'{bad} FAILED'}")
sys.exit(1 if bad else 0)
