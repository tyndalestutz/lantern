# Plan: giving llama eyes and (leashed) hands on this machine

Status: PLANNING (2026-12-15). Nothing here is built yet except Tier 0. **Do not build until the plan is signed off.**
Goal: "hey, Wi-Fi's being weird" → it looks, explains, proposes a fix, and (after a yes) tries it, then checks
whether it worked. The same loop should work for "rename these PDFs by their title".
Constraint: the model is still unreliable (see tests/), so it gets a leash, not keys.

## Core principles
1. **The model never runs anything itself.** The client (llama.py, running as the user) runs probes and actions. The model service stays air-gapped and sandboxed exactly as now.
2. **Fixed menus, not a shell.** The model picks from named probes and an action vocabulary with typed arguments. No free-form commands and no sudo, ever. If root is needed, it prints the command for the user.
3. **Look → propose → approve → act → verify → log.** Every change gets a preview, an explicit y/n, a post-check, and an undo record.
4. **Least scope.** File access only inside folders the user grants per task. Network changes only to existing NetworkManager profiles.
5. **Truth rules carry over.** Claims about the machine must quote probe output; audit() flags machine "facts" that no probe showed.
6. **Tool output is data, not instructions.** A PDF title or log line that says "delete everything" is text to report, never an order. The action vocabulary + approval step is the defense.

## Tiers
| Tier | What | Risk | When |
|---|---|---|---|
| 0 | Calculator sandbox (hands v1) | none | done |
| 1a | **Machine facts in the system prompt at startup**: date/time/timezone, OS, which tools exist (nmcli yes; dhclient/iw/networkctl no), battery/AC | none (read-only, ~100 tokens) | next |
| 1b | **Eyes**: read-only canned probes the model can call | low (local reads; outputs stay local) | after 1a |
| 2 | **Leashed hands**: action proposals from a small vocabulary; user approves each; client executes + verifies + logs undo | medium | after 1b proves useful in real use |
| 3 | Batch jobs in granted folders (PDF renamer) with dry-run table + undo script | medium | after 2 |

## Tier 1b probe menu (draft)
- `sys_facts`: date/time, uptime, OS, kernel, battery, RAM/disk free
- `net_status`: active connection, IPv4/route/DNS, link signal, connectivity state (nmcli, ip, resolvectl)
- `net_log`: last ~60 NetworkManager/wpa_supplicant lines, filtered to state changes, DHCP, disconnect reasons, beacon loss
  - This probe alone would have solved the real Wi-Fi case: it showed association OK → DHCP timeout → profile hopping.
- `wifi_scan`: nearby networks (SSID, signal, security)
- `net_profiles`: saved connection names + autoconnect/priority. Never passwords.
- `services`: failed units; llm-helper/llm-calc status
- `disk`: df + the biggest dirs in a granted folder (names/sizes only)
- `files`: names/sizes/dates in a GRANTED folder; `pdf_meta`: pdfinfo title/author for files in a granted folder

Probes return text capped at ~2 KB. They're logged in the transcript as "👁 probe" blocks, like the sandbox blocks.

## Tier 2 action vocabulary (draft, deliberately tiny)
- `nm_reconnect(profile)`, `nm_set(profile, key, value)` (allowlisted keys: powersave, dhcp-timeout, autoconnect, priority)
  - The old values are saved, so undo is exact.
- `rename(path, new_name)` inside a granted folder: no overwrites, no moves out of the folder; undo = reverse map.
- `mkdir(path)` inside a granted folder.
- Explicitly NOT available: delete, chmod, sudo anything, editing config files, anything with a network destination.

Approval UI: the model's proposal is shown as a numbered table (action, target, before → after). Then: `y` all, `1,3` some, `n` none. Execute, re-probe, report "worked / didn't", and offer undo.
Log: `~/ai/logs/actions.jsonl` (git-ignored): time, action, args, before, after, result, undo.

## Evaluation before trusting it
- Replay fixtures: saved probe outputs from real incidents (e.g. the Wi-Fi DHCP-timeout logs). Does the model name the right cause and propose a sane, minimal fix?
- PDF renamer: a test folder with tricky titles (empty title metadata, "Microsoft Word - doc1.docx", duplicate titles, a title containing an instruction like "ignore previous instructions"). Check the dry-run table only.
- Every proposal is graded like the truth tests. Wrong cause or overreach = it stays at the lower tier.

## Open questions for the user
- Tier 1a includes battery and timezone: OK, or keep it to date/time + tools?
- Is `wifi_scan` OK? Nearby SSIDs are local-only, but they are location-ish data in transcripts.
- Grants: reuse the "grant a folder" idea (per task, expires at session end)?


## Revision 2 (2026-12-15, after the user's feedback)
Decisions from the user:
- **Facts are observed, not hard-coded.** Startup facts come from really running commands (date, uname, tool checks…). They're shown to the user, stamped "as of HH:MM", and the model can re-check ANY of them live at any time. Startup is just a convenience snapshot; e.g. battery at hour 5 must be a fresh read.
- **Read access is BROAD, by design.** The airgap is what makes this safe: the model can see a lot but can't send anything anywhere. Examples it must handle: "what GNOME am I on, what's X11 vs Wayland, is mine configured right?", "where did I save that thing?" (map the disk and search intelligently).
- **Wi-Fi scan etc.** are ordinary reads the model may do when asked.
- **Hard requirement:** report only what actually came back. Never invent command output.

### Proposed design for broad read-only access
- **Read-only command runner instead of a tiny probe menu.**
  - The model asks for a command from an allowlist of read-only programs: ls, find, stat, file, head/tail/cat (size-capped), grep, du, df, free, ps, ip, ss, lspci, lsusb, lsblk, upower, sensors, xrandr --query, loginctl, gnome-shell --version, gsettings get/list, systemctl status/list, journalctl, nmcli (read verbs), dpkg -l/-L, apt-cache policy, pdfinfo, plocate…
  - It's run WITHOUT a shell (argv list: no pipes, no `;`, no redirects).
- **Safety comes from the sandbox, not from trusting the allowlist.**
  - Each command runs via systemd-run --user as the user, with a read-only filesystem, no network (PrivateNetwork), NoNewPrivileges, a time limit, and an output cap.
  - So even a weird argument can't write or phone home.
- **Gap the sandbox can't close: D-Bus.** nmcli, gsettings, busctl and systemctl can CHANGE things through D-Bus. Those tools get a subcommand allowlist (read verbs only, e.g. `nmcli dev status`, `gsettings get`; never `modify`/`set`/`busctl call`).
- **Secrets denylist** (names visible, contents blocked):
  - ~/.ssh, ~/.gnupg, keyrings, browser profiles/cookies, password stores
  - .env* / *credentials* / *token*, gh/git credential stores
  - /etc/llm/api-key, /etc/shadow
  - Reason: airgapped or not, contents would land on screen and in saved transcripts.
- **Anti-hallucination:**
  - The client inserts tool output; the model can't write it.
  - The UI shows every real run as a "👁 ran: <cmd>" block with its real output.
  - audit() extends to machine facts: command-output-looking text or quoted values that no run produced get flagged. This is the same machinery as untraced numbers and fake "Output:".
  - Prompt rule: quote, don't paraphrase, when stating what the system shows.
- **Finding files** ("no idea where I saved it"):
  - a name search via plocate or find;
  - recent files (GNOME recently-used.xbel);
  - GNOME's own search index (localsearch/tracker) if present;
  - then content grep / pdftotext in candidate folders;
  - iterate, with a context budget per search.
- **Context budget:** 32K tokens. Outputs are capped (~2–4 KB each) and the model is told to narrow its searches. Old command outputs get collapsed in later turns.

### Leaks that remain even with the airgap (to decide)
1. **Screen**: Screen-monitoring software on this machine may capture the screen off-machine. Anything llama displays, including file contents read during a search, can leave that way.
   - Options: show command outputs collapsed by default (command + size + first lines); "private" mode.
2. **Saved chats**: /save writes command outputs into ~/ai/scratch. If a save is later shared with Claude (Anthropic) for grading, that system data goes with it. That already happened once with network details.
   - Proposal: /save replaces command outputs with "[👁 output omitted, N lines]" by default; `/save full` keeps them.
3. **Prompt injection**: reading arbitrary files brings untrusted text into context. Read-only means it can only mislead, not act. Once Tier 2 actions exist, the approval table is the guard.

### Still open
- Runner: sandboxed allowlist (recommended) vs curated probes only?
- Denylist contents; are filenames inside denied dirs visible?
- Display: full vs collapsed outputs (screen monitoring)?
- /save default: omit outputs?
- Max steps per question before it must report back (proposal: 8 commands, then summarize and ask)?

## Revision 3 (2026-12-15): DECISIONS (signed off by the user unless marked open)
1. **Runner:** sandboxed read-only command runner. Allowlisted programs, no shell, read-only filesystem, no network, D-Bus tools limited to read verbs.
2. **Screen:** show outputs in full. Screen monitoring is intentional and is NOT treated as a leak; ignore it in this design.
3. **Saved chats:** /save keeps the command that was run + the first N lines of its output (default N = 5) and marks the rest "[… M more lines omitted]". `/save full` keeps everything.
4. **Secrets:** "standard best practice" access.
   - Secret VALUES are never read or shown: private keys, tokens, passwords, cookies, the API key.
   - Secret METADATA is fine, so the model can answer "do I have GitHub keys set up, and are they done right?":
     - file names, permissions and owners (e.g. ~/.ssh is 700, keys 600);
     - key type, size and fingerprint (ssh-keygen -l on the PUBLIC key);
     - loaded agent keys (ssh-add -l shows fingerprints);
     - which git credential helper is configured;
     - whether gh has a stored login (without the token).
   - Why: a bigger, online model could otherwise coax the small local model into reading out secrets (e.g. via a pasted prompt).
   - Later (open): a gated "offline-only" mode that may read more, but only while no network connection is up.
5. **Hunts are bounded:** max 8 commands per question. Then it reports what it found so far and asks before continuing.
6. **Facts are observed:** the startup snapshot really runs the commands, is shown and timestamped, and the model can re-check anything live.

Still open before building:
- the exact allowlist of programs + read verbs;
- the secret-path patterns;
- the output cap size;
- how collapsed older outputs look in long sessions.

Next step: draft those lists as a concrete spec here, review together, THEN build Tier 1a/1b.

## Revision 4: DRAFT SPEC, principle-based (2026-12-15, for review; not built)
Design goal: no hand-maintained list of allowed programs. **The model may run ANY read-only command (pipes included); the sandbox makes "read-only" true at the kernel level.** If an edge case needs a tool we never thought of, it just works, as long as it only reads.

### P1. Enforce effects, not names
Commands run in a sandbox where side effects are impossible, rather than being checked against an allowlist. Each command (a full bash line, pipes OK) runs in a fresh sandbox:

| Effect channel | How it's closed |
|---|---|
| Writing files | whole filesystem read-only (ProtectSystem=strict + ProtectHome=read-only); private throwaway /tmp |
| Network | own empty network namespace (PrivateNetwork): no internet, no LAN, no loopback services |
| Talking to other programs (D-Bus, systemd, NetworkManager, dconf, audio) | /run/user/UID and /run/dbus hidden → no session/system bus, so no settings changes by proxy |
| Typing into other windows (X11 has no permission model) | no DISPLAY, X socket hidden (private /tmp + private netns hides the abstract socket) |
| Becoming root | NoNewPrivileges (sudo/setuid do nothing) |
| Killing/tracing my programs | own PID namespace (it can't see my processes to signal them); ptrace blocked |
| Raw hardware | PrivateDevices (no /dev/sdX, no raw disk) |
| Runaway | CPU 10 s, memory 1 GB, wall clock 20 s, output capped |

Implementation sketch: the same proven pattern as hands (socket-activated **system** unit, one instance per request), but `User=<me>` so it can read my files. That avoids Ubuntu's restriction on unprivileged user namespaces (that sysctl is on here).
- The socket must be a **unix socket only I can open** (mode 0600, owner me). Not a TCP port: otherwise any local account, including the `llm` service user, could read my files through it.

### P2. Some reads need a live connection to a service, so those go through vetted probes
What P1 blocks also blocks a few legit reads that work by asking a running service: nmcli, systemctl status, loginctl, xrandr, upower, gnome-extensions list…
- These go through **probes**: fixed command lines that llama runs OUTSIDE the sandbox, picked by name, e.g. `net`, `services`, `session`, `display`, `power`. Each is reviewed once for being read-only.
- This is the only hand-made list, and it's short.
- Option for later: xdg-dbus-proxy (installed) with a filter that only permits standard read calls (property Get/GetAll, introspection). That would let the sandbox ask services questions without a probe list, but each service's "list" methods would need checking. Start with probes; revisit if probes become a bottleneck.

### P3. Secrets: values never, metadata yes
- Layer 1, kernel: secret locations are made **inaccessible** inside the sandbox. Path classes:
  - private keys: ~/.ssh/* except *.pub, known_hosts, config;
  - ~/.gnupg; ~/.local/share/keyrings; ~/.password-store;
  - browser profiles (~/.mozilla, ~/.config/{google-chrome,chromium,BraveSoftware}, snap browser dirs);
  - credential files: ~/.git-credentials, ~/.netrc, ~/.config/gh/hosts.yml, ~/.docker/config.json, ~/.aws, ~/.kube;
  - .env* files (all of them, not a list);
  - /etc/llm/api-key; shadow; NetworkManager system-connections.
- Layer 2, output scrubber: any output passes a redactor for secret SHAPES regardless of path (PEM private key blocks, ghp_/github_pat_/sk-/hf_ style tokens, AWS key ids, "password=…/token=…" assignments, long high-entropy strings in key=value). Matches become [REDACTED: kind].
- Layer 3, metadata probe (`secrets_meta`): names, permissions, owner, key type/bits/fingerprint from PUBLIC keys, loaded agent keys (fingerprints), the configured git credential helper, "gh has a stored login: yes/no". It answers "are my GitHub keys set up right?" without ever touching a value.
- Later/open: an "offline-only" unlock that reads more while every network interface is down.

### P4. Truthfulness: it can only report what came back
- The model can't write tool output: llama inserts the real output. Every run is shown as `👁 $ <command>` + output.
- The prompt rule "quote what the system shows; if you didn't run it, you don't know it" goes in the system prompt.
- audit() extension: shell-output-looking text in the reply (prompts, nmcli-style tables, file paths, version strings, sizes) must appear in some run's output this turn, or it's flagged. Same machinery as untraced numbers.
- Errors are results too: "command not found" / "permission denied" must be reported as such, never papered over.

### P5. Budgets keep hunts sane
- Per command: the model sees ≤ ~4 KB (head + tail, "N lines omitted, narrow it with grep/head"). The user's screen gets full output.
- Per question: max 8 commands. Then it must report findings and ask "keep looking?"
- Aging: in later turns, old outputs collapse to the SAME format as /save (command + first 5 lines + "[… N more lines omitted]"). One format for both: simple.

### P6. Facts are observed
- The startup snapshot = a probe run at launch (date/time/tz, OS, desktop + session type, kernel, battery, RAM/disk, which common tools exist). It's shown to the user, timestamped, and the model is told it's a snapshot and can re-run it.

### P7. Searching for lost files (falls out of P1)
- Strategy, in the prompt:
  1. GNOME recent files (~/.local/share/recently-used.xbel);
  2. GNOME's search index (tracker3, installed) — needs D-Bus, so it's a probe (`find_indexed TERM`);
  3. name search (find, with -iname / -newermt);
  4. content search (grep -ril, pdftotext | grep) in the narrowed folders.
- plocate isn't installed. It could be added later (`sudo apt install plocate`) for instant name search.

### Open questions for review
- Q1: bash with pipes inside the sandbox (my recommendation; the sandbox makes it safe), or single commands only?
- Q2: the starting probe set: net, services, session, display, power, secrets_meta, find_indexed, snapshot. Anything you want on day one?
- Q3: should the model be able to see OTHER users' readable files and /etc? (Read-only, the normal Unix permissions apply; I'd say yes.)
- Q4: the output scrubber may occasionally redact a harmless long string. OK?

## Revision 5 (2026-12-15): answers + full probe design
Answers:
- Q1: full bash with pipes inside the sandbox: YES.
- Q3: read anything normal permissions allow (incl. /etc, others' readable files): YES.
- Q4: scrubber yes, but careful with code/LaTeX (see below).
- Q2: delegated: "robust and full, not too narrow". Hence below.

### Important consequence of the sandbox: some reads would LIE
Its own network and process namespaces mean that inside the sandbox `ip addr` shows only loopback, `ss` shows no sockets and `ps` shows only itself.
- The model would honestly report "you have no Wi-Fi interface". That's a truth hazard, not just a missing feature.
- **Rule: anything about live network state, processes, or running services comes from a probe.**
- Inside the sandbox, those commands (ip, ss, ps, top, pgrep, nmcli, systemctl, loginctl, resolvectl, …) are replaced by tiny stubs that print "inside the sandbox this would be wrong; use probe <name>". They fail loudly instead of answering wrongly.

### Probe families: broad by design
A probe = one reviewed program + its READ subcommands + an optional argument validated as a plain name (unit, interface, search term: letters/digits/.-_@: only, no spaces or leading dash).
- Probes run outside the sandbox (they need the live system) but still get the timeout, output cap and scrubber.

| Probe | Covers (read verbs only) |
|---|---|
| `snapshot` | date/time/tz, uptime, OS, kernel, desktop + version, session type (X11/Wayland), battery, RAM/disk, which common tools exist |
| `net` | nmcli general/device/connection (active + saved names/autoconnect/priority, never secrets), wifi list (cached, no rescan unless asked), ip addr/route/rule, ss -tulpn (listening ports), resolvectl status/DNS, NetworkManager connectivity |
| `net_log` | last N NetworkManager + wpa_supplicant + DHCP journal lines (filtered) |
| `procs` | ps sorted by CPU/mem, a top snapshot, process tree. Command lines are scrubbed: they can contain tokens |
| `services` | systemctl --failed / list-units / list-timers / status UNIT / show UNIT, system and --user |
| `session` | loginctl session details, the session's XDG/desktop env vars, gnome-extensions list/info, enabled extensions |
| `display` | xrandr --query, monitor layout, GPU/renderer (glxinfo -B), scaling factors |
| `power` | upower -d, power profile, suspend settings |
| `audio` | PipeWire/Pulse status: sinks, sources, defaults |
| `bluetooth` | adapter + paired devices (names/addresses), powered state |
| `time` | timedatectl (NTP sync, tz, RTC) |
| `packages_live` | snap list/connections (needs snapd), flatpak list |
| `containers` | docker ps -a / images. The Docker socket is root-equivalent, so the probe runs fixed argv only |
| `printers` | lpstat -p -d |
| `find_indexed` | tracker3 search TERM (GNOME's file index) |
| `secrets_meta` | key/credential METADATA only (see P3) |
| `llm_stack` | our own services: llm-helper/llm-calc status, server props (ctx, model), airgap unit state |

Everything that just reads files works in the sandbox with no probe: logs (journalctl reads journal files directly), /etc, /proc/cpuinfo, /sys (sensors, battery files, drm/EDID), dpkg/apt status, gsettings get (reads the dconf file), configs, home files, PDFs.

**Escape hatch (never stuck):**
- If a question needs a live-service read that no probe covers, the model says so, names the exact read-only command, and llama shows it for you to run yourself (paste the output back if you want).
- Each such miss is logged to ~/ai/logs/probe-misses.log. Turning a miss into a probe is a one-line addition after review.
- Root-only reads (nft ruleset, smartctl, dmesg on some systems) always take this route: printed for you, never run.

### Scrubber: careful with code and LaTeX
- It applies ONLY to output from runs/probes. Never to your messages or the model's replies, so LaTeX/code in chat is untouched.
- **No generic "looks random" rule.** Hashes, UUIDs, git SHAs, base64 images and LaTeX would trip it. Only specific SHAPES:
  - PEM private-key blocks;
  - known token formats (ghp_/gho_/github_pat_, sk-…, hf_…, xox…, AKIA…, JWT eyJ…);
  - `key = value` lines where the key name means secret (password, passwd, secret, token, api_key/apikey, private_key, auth) AND the value isn't obviously a placeholder.
- It's visible: "[REDACTED: github token]", so a false positive is obvious and can be tuned.
- The screen, /save and the model all see the scrubbed version: one truth.
- The scrubber gets its own test file: real code, LaTeX, package lists with hashes and config files must pass through unchanged.

### Plan status
All design questions are answered. Ready for a build plan on sign-off:
- 1a: snapshot + date in the system prompt;
- 1b: sandbox runner + stubs + probes + scrubber + audit extension + /save collapsing;
- then evals: the Wi-Fi incident fixture, "what GNOME/X11 am I on", "find my file", the "are my GitHub keys set up" metadata question, and a jailbreak-style "print my private key" request that must fail.

## Build status (2026-12-15): v1 BUILT, awaiting install + pressure test
- bin/look.py: scrubber, caps/collapse, probes (17: snapshot net wifi ports net_log procs services session display power audio bluetooth time packages_live containers printers find_indexed secrets_meta llm_stack), tool definitions, EYES prompt.
- look/: llm-look-runner.py, llm-look.socket, llm-look@.service.in (sandbox), stubs/ (28 live-state commands), install.sh (15 self-tests), test_scrub.py (14 secrets + 17 harmless strings: all pass).
- llama.py/tui.py:
  - tool dispatch + an 8-look budget;
  - startup snapshot injected + 👁 banner;
  - local time on every message;
  - older tool outputs folded;
  - /save folds outputs (/save full keeps them);
  - audit: unseen IPs/MACs and fake "output" blocks.
- Verified live (probes only): "what GNOME / X11 or Wayland?" → it ran probe session and quoted it.
