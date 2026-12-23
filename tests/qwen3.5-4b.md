# Qwen3.5-4B (helper) test notes

## Test 1: easy bash (port 8411), 2026-12-15. Grade: C+
- Right: lsof/netstat find the PID + USER; warns about `kill -9`.
- Missed: no `sudo` on lookup (the server runs as `llm`, so it'd show nothing); netstat over `ss`; `kill -9` listed before graceful `kill`; never checked for a systemd service (`systemctl status <PID>`, then `systemctl stop`).
- Ideal: `sudo ss -ltnp 'sport = :8411'`, then `systemctl status <PID>`, then `sudo systemctl stop llm-helper`.

## Small talk: self-knowledge. Unreliable
- Doesn't know it's Qwen (the system prompt never says so).
- Invented reasons ("hard-coded for privacy… across devices"). It does remember within a session; it just has no saved history.
- Claimed a 128k–200k token context. Real: 8192 tokens (~6k words), and ~2.5 min to read a full 8k on this CPU.
- Correct: can't read files or export chat (no tools).

## Takeaways
- Never trust what the model says about itself. Put the facts in the system prompt.
- Good as a command dictionary; needs supervision on safety ordering and privileges.

## Tuning round 1, 2026-12-15
- Swapped abstract rules for a COMMAND IDIOMS cheat-sheet in ~/ai/bin/ask. Port-5432 variant passed 2/2 (~30 s, non-thinking).
- Lesson: a 4B learns from exact examples, not abstract rules. Rules alone gave unstable answers (once an awk pipeline that pulled the IP instead of the PID).
- Thinking mode (`llama -t`, `/think`): good answer at 79 s on a real question, but runaway on a trivial one (1400+ thinking tokens, >5 min, never finished). Fix: server --reasoning-budget 1024.
- Server had 4 parallel slots, so concurrent requests split the CPU. Set --parallel 1 (one user).
- Self-assessment ("what are you good at"): restates the facts from its prompt plus boilerplate ("optimized for 4090/M-series", "advanced math"). Ignore; tests are the truth.

## Test 1 rerun by the user (after tuning): PASS (A-)
- sudo ss with a port filter, ps owner, systemctl status, sudo systemctl stop, graceful kill → kill -0 → kill -9. Cheat-sheet driven.
- Didn't notice 8411 is its own service (it knows that fact). Minor.

## Test 2: disk/memory from piped output. WALL (D → C+ after tuning)
- User run (before tuning): read the numbers right (72%, 120/177G, 25G avail) and ignored snap loops. Called / the "boot partition". Advice was bad: `sudo rm -rf` inside ~, invented ~/.cache/docker, `sudo find ~/Downloads -mtime +30 -delete` with no preview, missed apt clean / journal / old snaps, never noticed 1.1G of cache+Downloads is trivial next to 120G used.
- Added cleanup idioms + DISK/CLEANUP RULES to the prompt. Synthetic retest, non-thinking: still `rm -rf ~/Downloads/*`, still "cache is biggest consumer" (2.1G of 201G), leaked "the prompt says", used `du | tail` (gives smallest). Thinking (-t): safer (preview, du scan, journal vacuum) but misread memory (free vs available) and swap.
- Verdict: judgment over data with many rules is past what 4B does reliably. Keep the 4B for command lookup. Later: (a) hands pre-compute (a diskcheck tool emits a ranked summary), (b) route judgment tasks to the 35B.

## Test 3: PDF-rename script (thinking on). FAIL (F): looks right, does nothing
Verified in a scratch dir:
- `find … | while read -r -d ''` without `-print0`: the loop never runs. Silent no-op.
- `pdfinfo --version "$file"`: wrong flag, so it never reads the title (would skip everything anyway).
- `grep -A1 "Title:" | tail -1` grabs the line AFTER Title (wrong field). Right: `pdfinfo "$f" | sed -n 's/^Title:[[:space:]]*//p'`.
- `tr -cd '…_-./'`: reversed range, so tr errors out.
- getopts ":a:" never parses `--apply`, and under set -u a missing folder argument crashes, so dry-run with no args fails.
- Recursive version moves files from subfolders into the top folder (flattens the tree). The collision check only looks in the top folder; no `mv -n`; misses *.PDF.
- Follow-up kept the requirements but repeated every bug. Its "most likely failure" (pdfinfo missing) was wrong: it's installed, and the real failure is the silent no-op.
- Good: structure, quoting, `mv --`, the confirm prompt, and the intent of the collision check.
Lesson: a 4B writes code that looks plausible but doesn't run. Any model's scripts must be executed in a sandbox before trust (future: the hands run them on test fixtures).

## Overall (4B)
T1 pass (with cheat-sheet) · T2 wall (judgment) · T3 fail (working code). Role: quick command lookup only. User leans toward defaulting to the 35B for everything except quick questions.

## Rails added (2026-12-15), only active when the model name has "4B"
- Prompt scope: commands/one-liners in scope. Piped output = review-only (inspect commands). Scripts, bulk changes, security, math = fixed "beyond what I do reliably" reply.
- Client-enforced (the model can't skip these): a warning banner on piped input; the review rules restated at the END of the user message (the system prompt alone was ignored); a post-answer scan flags >8 code lines or destructive commands (rm -r/-f, -delete, dd, mkfs, kill -9…).
- Results: command question answered normally; script request declined (reply printed twice, cosmetic); disk review gave inspection only, plus the caveat. Before restating the rules at the end it still said `rm -rf ~/.cache/*`, and the scan caught it.
