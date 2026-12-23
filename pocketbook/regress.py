#!/usr/bin/env python3
"""Regression sheet for the pocket book. usage: python3 -I regress.py [-x]
Each question lists acceptable page names ("NONE" = should say not in my book)."""
import re, subprocess, sys, time, os

HERE = os.path.dirname(os.path.realpath(__file__))
TESTS = [
    ("how do I see which ports are open and listening", {"ss", "netstat", "lsof"}),
    ("kill every process named firefox", {"pkill", "killall"}),
    ("extract a tar.gz file", {"tar"}),
    ("find files bigger than 100MB under my home folder", {"find"}),
    ("how much space does a folder use", {"du", "ncdu", "dust", "gdu"}),
    ("how much free memory do I have", {"free", "vmstat"}),
    ("follow the logs of a systemd service live", {"journalctl"}),
    ("make a script executable", {"chmod"}),
    ("search for a word in all files in a folder recursively", {"grep", "rg", "ag", "ack"}),
    ("restart the local model server", {"llm-helper"}),
    ("what is my IP address", {"ip", "ip-address", "hostname", "ifconfig"}),
    ("count the lines in a file", {"wc"}),
    ("create a symbolic link", {"ln"}),
    ("which process is using the most CPU", {"top", "htop", "ps", "btop", "atop"}),
    ("zip up a folder", {"zip", "7z", "7za"}),
    ("show error messages from the current boot", {"journalctl", "dmesg"}),
    ("how do I make a sourdough starter", {"NONE"}),
    ("what's the capital of France", {"NONE"}),
]

flags = sys.argv[1:]
ok = 0; t0 = time.time()
for q, good in TESTS:
    out = subprocess.run([os.path.join(HERE, "pb"), *flags, q], capture_output=True, text=True).stdout
    out = re.sub(r"\x1b\[\d+m", "", out)
    m = re.search(r"\((?:tldr/\w+|custom)/([^)]+)\)", out)
    got = "NONE" if "Not in my book" in out else (m.group(1) if m else "?")
    flagged = "⚠" in out
    passed = got in good
    ok += passed
    print(f"{'PASS' if passed else 'FAIL'} {'(fixed by verifier)' if flagged else '':20} {got:12} <- {q}")
print(f"\n{ok}/{len(TESTS)} passed  ({time.time() - t0:.0f}s, flags={flags or 'none'})")
