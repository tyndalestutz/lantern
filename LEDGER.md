# Agent Ledger

For Claude/agents. Read first; append to Log after each session.

## Goal
Offline AI stack on this laptop:
1. **Bash helper**: small, always-on, air-gapped Linux assistant. Gets input only through pipes/files and never fetches.
2. **Reasoner**: local coding + math-derivation model.
3. **Local library ("offline internet")**: Gutenberg, Wikipedia, math/physics/radio/how-to refs, searchable by the models (local RAG).
4. **Watchdog (later)**: lightweight net-traffic monitor that alerts on suspicious or user-specified traffic (e.g. anything to OpenAI/Anthropic). Long-term: guard against misaligned AI on this machine.

## Constraints
- HW: Ryzen 7 PRO 5850U (8C/16T, AVX2), 30 GB DDR4, Vega 8 iGPU, CPU-only inference. ~57 GB disk free (library will need more: plan external storage).
- Storage plan: model weights on nvme0n1p6 (ext4, same NVMe, ~38 GB free, currently auto-mounted under /media; needs an fstab entry). Library + indexes on root (~57 GB free). The Windows NTFS partition (230 GB) could be shrunk later if needed.
- Air gap is OS-enforced (net namespace / firejail / systemd PrivateNetwork), not trusted to the model.
- Model suggests, user executes (initially).
- Outside git repos: metadata-first file access (see ~/.claude/CLAUDE.md).

## Decisions (tentative)
- Runtime: llama.cpp (`llama-server`), built from source. Not Ollama.
- Bash helper: Qwen3-4B-Instruct-2507 Q4 (alts: Gemma 3 4B, Phi-4-mini).
- Reasoner: Qwen3-30B-A3B (Thinking / Coder) Q4; alt gpt-oss-20b.
- Check for newer model releases before downloading.
- 2026-12-15 model check: Qwen4-35B-A3B came out ~12-05. It's 56B total / 3.8B active; the n-gram table is lazy-loaded from disk; Q4_K_M is ~33 GB on disk; needs llama.cpp with qwen4_moe (PR #33626). Other current options: Qwen3.6-35B-A3B, Gemma 4 26B-A4B, gpt-oss-20b, Qwen3.5-4B (helper). Plan: start with Qwen3.6-35B-A3B + Qwen3.5-4B, then A/B test Qwen4 once there's room. Official/known quantizers only, no "abliterated" forks.

## Library architecture (proposed, not yet approved)
- Layers: raw store → extract (Markdown + LaTeX, page numbers kept) → chunk + metadata → hybrid index → reranker → librarian agent loop.
- Wikipedia etc. as Kiwix ZIM; use the ZIM's built-in full-text index; kiwix-serve on localhost for human browsing.
- PDFs: Marker/MinerU-type extraction to keep equations (one-time overnight batch on CPU).
- Index: BM25 (SQLite FTS5 or Tantivy) over everything; embeddings (small model, int8) only for curated sources plus Wikipedia lead sections; small cross-encoder reranker.
- Agent: Qwen3-30B-A3B with tools search / open / (later) sympy. Flow: guess what the user means → expand search terms (synonyms, symbol names) → search → read → answer with citations → follow-up questions reuse retrieved text.
- Keep ~3–6k tokens of excerpts per turn (CPU is slow to read input).
- UI: thin custom Python app, localhost only, inside a network namespace. Citations link to the PDF page / kiwix page.
- Phases: P1 BM25 + ~10 textbooks + Wikipedia + agent loop, tested on the "xsi" question. P2 embeddings + reranker. P3 more corpora, sympy, UI polish.

## Airgap architecture (proposed 2026-12-15, not yet approved)
Threat: private files/context reaching OpenAI/Anthropic/anyone. Future need: "go fetch/install X".
- Vault user `llm`: models, librarian, private library. nftables `meta skuid llm`: loopback only. Never sudo.
- Courier user `fetch`: has network (via a domain-allowlist proxy), can't read vault/home. Works only from a plain-text request the user approves (a query string can leak data). Writes to /inbox only.
- One-way flow: inbox → user review (hash/scan) → import into vault.
- Installs: courier downloads and proposes; the user runs anything needing root. Untrusted tools get tried in a VM/container first.
- Egress log + explicit blocks on AI API domains → this is the watchdog's first data source.
- Note: Claude Code is itself a cloud client. Keep private vault data out of its sessions (read-scope hook helps).
- Blocker: unprivileged user namespaces are blocked (AppArmor), so per-uid nftables is the primitive (needs sudo once, in a real terminal).

## Brain / hands split (agreed in principle 2026-12-15)
- Brain = llama-server: no files, no network (current installer).
- Hands = tool runner (to build): runs as the user so it can read files; no network (nft cgroup/uid rule); fixed tool whitelist (find, pdftotext, ps, kill, mv…). Read-only actions run automatically; changes need y/n on the exact command.
- Network diagnostics: canned checks only. The model never picks a destination, hostname or payload (that would be an exfil channel).
- Use cases: find a PDF by vibe, diagnose the network, kill processes, rename files by PDF title.

## Open questions
- Exact sources + external SSD size.
- Watchdog design: packet capture vs DNS/conn logging; who watches the watchdog.

## Log
- 2026-12-06: Hardware surveyed, model shortlist drafted, project goals captured. No installs yet.
- 2026-12-06: Drafted library architecture (above). Awaiting user's source list + storage decision.
- Disk order: p3 Windows | p4 WinRE | p5 root | p6 AUXILARY (models) | p7 DUAL-DRIVE exfat | p8 ntfs. Windows can't shrink itself past an unmovable file, so the plan is to shrink it with GParted from Linux (needs ntfs-3g, which isn't installed). Leave the freed space where it lands (after p3) as a new LIBRARY ext4 partition; don't move root.
- 2026-12-15: install.sh run by the user; llm-airgap + llm-helper active; sandbox props confirmed. Launcher: `llama` (~/.local/bin symlink -> ~/ai/bin/ask).
- 2026-12-15: Qwen3.5-4B Q4_K_M verified; bench: pp512 57 t/s, tg128 11 t/s (8 threads). Unsandboxed chat test via ~/ai/bin/ask OK; a request without the key gets 401.
- 2026-12-15: Basic airgap written in ~/ai/airgap/ (install.sh, airgap.nft, llm-airgap.service, llm-helper.service). Static llama-server goes to /opt/llm/bin, model to /srv/llm/models/helper.gguf, server on 127.0.0.1:8411 with key /etc/llm/api-key. Two network layers: per-uid nftables (also blocks DNS to 127.0.0.53) + systemd IPAddressDeny/no AF_UNIX/ProtectHome. Web UI + MCP proxy disabled (a browser UI would get the browser's network). User-level systemd can't enforce IPAddressDeny (tested: ignored), so it needs sudo. Waiting on the user to run install.sh. GParted shrink is on the backburner: ntfsresize -i failed with no message captured.
- 2026-12-15: Goal is now Qwen3.5-4B running on llama.cpp (cheap model first, to prove the infrastructure). Cloned llama.cpp (0da2b84) to ~/ai/llama.cpp. Downloading bartowski Qwen_Qwen3.5-4B-Q4_K_M.gguf (sha256 13c16f42…) to ~/ai/models; it moves to the models partition later. cmake missing (user to apt install). Big models can go on the future partition carved from Windows; location on disk doesn't matter.
- 2026-12-06: User is shrinking the Windows partition (from Windows Disk Management). Next: create an ext4 /library partition in the freed space + fstab; fstab entry for the models partition; build llama.cpp; download models (check for newer releases first).
- 2026-12-15: Downloading bartowski Qwen_Qwen3.6-35B-A3B-Q4_K_M.gguf (22.3 GB, sha256 b46fedd3…) to ~/ai/models at ~1 MB/s. install.sh now MOVES the model into /srv (no duplicate); swap with `sudo MODEL=<path> bash ~/ai/airgap/install.sh`. ask reads the model name from the server automatically. The server runs --parallel 1, so requests queue.
- 2026-12-15: HF throttles each connection (~2 MB/s) while the line does ~20 MB/s. Switched to 8 parallel range requests (scratchpad pdl.sh) at ~16 MB/s. For future big downloads: install aria2 (`aria2c -x8`). CPU heat came from inference (8 threads at full load), not idle.
- Idea (user): make the 4B a "pocket book": vetted command DB (tldr/man) + retrieval + forced output format + temperature 0 + "not in my book" fallback + a regression suite.
- 2026-12-15: Qwen3.6-35B-A3B downloaded + sha OK. Bench (8 threads): pp256 54 t/s, tg64 13 t/s, i.e. FASTER output than the 4B (11 t/s) since only ~3B params are active. Costs ~21 GB RAM. Root has 27 GB free. Pocket book built (~/ai/pocketbook, see NOTES.md): 16/18 with -x on the 4B.
- 2026-12-15: New `llama` UI: ~/ai/bin/llama.py (rich + prompt_toolkit in ~/ai/.venv). Banner panel, markdown + syntax highlighting, live spinner/status, "thought for Ns", bottom toolbar (model · context used · tok/s · thinking · turns), Ctrl+C stops an answer. Prompts now live in ~/ai/bin/prompts/{helper,small-scope}.md. The old ~/ai/bin/ask is kept as a fallback. The 4B duplicate in ~/ai/models was deleted (sha verified against /srv).
- 2026-12-15: UI v2 to match the user's Claude Code look: ● reply bullet, green bold / blue inline code, headings flattened to bold, "✻ Cooked for Ns", and a bottom dashboard (pixel llama avatar + cards LLAMA/context/speed/mode + footer + ›› hint line) that drops cards on narrow terminals. Per-model prompts: 4B = helper.md + small-scope.md; big = big.md (general assistant). Before this, the 35B was reading the 4B's bash-only prompt.
- 2026-12-15: Fixed the flood bug: rich Live re-printed the whole answer once it grew taller than the screen. Finished paragraphs are now printed permanently and the live area holds only the current paragraph + dashboard (verified with a pyte replay at 30 rows). LaTeX→Unicode conversion added, and big.md tells the model to write plain-text math.
- 2026-12-15 DECISION (user): the 35B is the default daily model ("WAY better than the 4B, surprisingly fast"). The 4B stays as the pocket-book clerk / low-RAM fallback.
- 2026-12-15: Adversarial review of llama.py (subagent): ~15 bugs. Fixed: code comments turned into headings; LaTeX conversion mangling $5/$HOME/awk $1 (now skips code, only converts clear math); local-URL check bypassable via userinfo/suffix (now urlsplit host check); 14B/24B detected as "small"; stream errors and finish_reason=length silent (now shown); non-UTF8 stdin crash; stdin hang without a tty; flag loop; unknown /commands sent to the model; key-file tracebacks; ctx estimate after Ctrl+C; hard-coded host; error-type ordering. Accent is now lavender #af87ff (tutor color).
- 2026-12-15: Dashboard "chasing" fix: replies now stream line by line (LineRenderer). Code lines are syntax-highlighted as they arrive; tables and multi-line $$ math are buffered until complete; the live area = current partial line + dashboard, so its height stays constant.
- 2026-12-15: Palette v3. Bold = terminal bright_green (same ANSI green as Claude Code; truecolor greens looked minty), inline code = bright_blue, *italics* = gold #ffd75f, headings/bullets/● = lavender, links = cyan, thinking = pink. Dashboard cards have colored titles (context cyan, speed gold, mode pink, role card lavender border). Fixed blank rows rich inserted before list items.
- 2026-12-15: Dashboard is now truly pinned: a terminal scroll region (DECSTBM) confines the reply to the top rows; the dashboard owns the bottom 8 rows and is redrawn in place by a 8 fps thread. Chat starts at the screen bottom so the prompt toolbar and the reply dashboard occupy the same rows (verified: 1498 frames, dashboard top always on the same row). Palette → VS Code Dark High Contrast (cyan #6fc3df borders, HC code colors), accent dusty blue #7fa3c8, no purple/pink. Lists render Claude-style "- item" with hanging indent.
- 2026-12-15: gray chrome on non-llama cards + prompt rules, hollow ○ mode dots; big.md gets a LENGTH rule (answer first, <~250 words, offer depth, no emoji) after a 1674-token radio answer felt long and had a wrong NVIS antenna claim.

## North star (user, 2026-12-15): "truth is king"
- Offline AI has two jobs: (1) security/privacy, (2) information retrieval + presentation. Fewer hallucinations beats more fluency.
- The user is happy to dig in and do the work themselves. The model's job is to find the right source material offline and present it honestly, not to sound smart.
- Target behavior: draft an answer → check it against local sources → correct itself out loud ("wait, I had it backwards: NVIS wants a low horizontal dipole, not a vertical") → final answer separates SOURCE-BACKED claims (with citations) from the MODEL'S OWN reasoning/opinion.
- Canonical test case: the HackRF/NVIS radio question. The 35B confidently said "vertical" (wrong); it also missed the low-pass filter and WSPR/FT8. Graded C+. Use it as a regression question for the librarian.
- Design ideas to evaluate (not decided):
  - draft → retrieve → verify → revise loop (self-check against sources, like chain-of-verification / "self-RAG")
  - per-claim support labels: [source p.N] vs [model, unverified]
  - abstain ("my library doesn't cover this") rather than guess, the same as the pocket-book "not in my book"
  - deterministic checkers where possible (the pocket-book verifier pattern: does the flag exist? does the cited page say this?)
  - a domain shelf for radio/antennas (ARRL Handbook/Antenna Book if owned, NVIS references, HackRF docs) alongside physics texts and Wikipedia
  - regression set of "hard truths": dipole long-version, NVIS antenna, T3 script bugs, etc.
- 2026-12-15: FULL-SCREEN llama (bin/tui.py, prompt_toolkit Application, alt screen). Transcript pane scrolls (wheel, PgUp/PgDn, "↓ more below" hint, auto-follow at bottom); the rule + ❯ input + 7-row dashboard are owned by the window. Replies stream in a worker thread; Esc/Ctrl+C cancel by closing the HTTP response (stream(hold=...)). On exit the transcript is printed to normal scrollback. Mouse capture means Shift+drag to select text. LLAMA_INLINE=1 gives the old inline mode; one-shot/pipe modes unchanged. /save writes the chat as raw markdown (LaTeX intact) to ~/ai/scratch/ (0600).
- Groundwork for tiles: body = VSplit(transcript, hidden side pane taking any rich renderable). LaTeX plan: /tex → raw math from the stored reply (messages keep raw text; only the display is Unicode-ified) → ~/ai/scratch/tex/*.tex → local pdflatex (present at /usr/bin/pdflatex) run with no network → PDF viewer tiled beside the terminal; sixel/kitty graphics as an alternative. Sources pane for the librarian: evidence next to claims.
- 2026-12-15: TUI: mouse capture OFF (native drag-select/copy works); the terminal turns the wheel into ↑/↓ in full-screen apps, which now scroll the transcript (when the input is one line). Forced truecolor (prompt_toolkit was downgrading dusty blue to 256-color). Code theme: names were black (no default token color) and code blocks had a black background; both fixed. $10^6$ now converts.
- 2026-12-15: TUI selection like Claude Code. Mouse is captured again; llama draws its own highlight (reverse video). Dragging auto-scrolls at the top/bottom edges, including when dragging onto the rows below. Release copies to the X clipboard via bin/clip.py, a tiny detached tkinter owner that exits when something else is copied or after 1 h. A "✓ copied N lines" flash confirms. Also: nested \frac fixed; LENGTH_NUDGE appended to the last user turn at send time (big model only), so stored history stays clean.
- Test 2 (radio rerun): C. Flipped its recommendation vs run 1 (HF → "don't use HF, use VHF"). Said a 2 m wire is "significant at HF" (backwards) and gave a short vertical "hundreds of ohms" (wrong). Suggested troposcatter at 10 mW. Still no low-pass filter or WSPR. Ignored the 250-word rule (1232 tok). Idea: self-consistency alarm (ask twice; disagreement ⇒ flag).
- 2026-12-15: Selection v2: no auto-copy. Drag highlights; Ctrl+C copies (Ctrl+C still stops a reply when nothing is selected); Esc clears; a plain click clears. Inclusive end column (fixes the dropped last char "tok/"). Edge auto-scroll is time-throttled (≤16 lines/s) and only triggers on the top row or below the pane, not the last visible row (was skittish, and it raced during streaming). The wheel works mid-drag.
- Roadmap from Test 3 (see tests/qwen3.6-35b.md): (1) automatic critique pass, grounded; (2) offline verifiers for package/command/API existence (apt list, PyPI name index, man pages); (3) hands: sandboxed code execution to quote real output; (4) offline-first prompt rule; (5) uncertainty from checks, not self-report; (6) self-consistency alarm (ask twice).
- 2026-12-15: Simplified per user: removed llama's custom selection entirely. The terminal owns the mouse again (native drag-select, Ctrl+Shift+C copies, the wheel scrolls via the terminal's arrow-key translation). /copy puts the whole last reply (raw markdown) on the clipboard. Known limit: native selection can't scroll past the visible screen, so use /copy or /save for long text.
- 2026-12-15 insight: the 35B does arithmetic "in its head", token by token, with no tool. It reasons and explains well but slips on numbers (Test 1 10⁻⁶ vs 10⁻⁸; Test 4 20.2 vs 10 m) while sounding certain. Claude checks itself by running code; llama can't yet. Fix = hands: a sandboxed Python calculator via llama-server tool calling (Qwen supports function calls). The model writes the code, the sandbox runs it, and the model quotes the real result. Test 5 measures how big the gap is, and whether /think closes part of it.
- 2026-12-15: Test 5 confirmed arithmetic is the weak point (confident wrong numbers; setups right). LENGTH_NUDGE now says: for calculations, work first, answer last (the answer-first layout caused summary/work contradictions). NEXT BUILD CANDIDATE: sandboxed Python calculator tool.
- 2026-12-15: HANDS v1 built (install pending: `sudo bash ~/ai/hands/install.sh`).
  - Sandbox: systemd socket llm-calc.socket on 127.0.0.1:8412 (Accept=yes). Each connection spawns llm-calc@.service with DynamicUser (throwaway uid), PrivateNetwork + IPAddressDeny + RestrictAddressFamilies=none (no network at all), ProtectSystem=strict, ProtectHome, PrivateTmp, InaccessiblePaths for /srv/llm, /etc/llm, /media, /mnt, /run/user, no capabilities, a syscall filter, MemoryMax 1G, RuntimeMaxSec 20. The runner (hands/llm-calc.py) adds RLIMIT_CPU 10 s, AS 1 GB, FSIZE 0, REPL-style output, and preloaded CODATA constants.
  - The installer self-tests: arithmetic, constants, no internet, no DNS, no home, no API key, no file writes, runaway code stopped.
  - Client: llama.py offers the `python` tool to the big model only if the socket answers (HANDS). stream() runs the tool loop (≤8 rounds) and appends tool calls/results to the history. The UI shows "⚙ python (sandbox)" + code + "↳ result". The system prompt gains a TOOL section: compute every number with python and quote its output.
  - Plumbing verified with a non-executing fake on 8412: the model called the tool and quoted the result.
- 2026-12-15: Hands v1 verified by the user (installer PASS). Test 5b: 6/6 in both modes. Tuned the tool description + runner aliases (reinstall needed) + "intermediates must be printed" rule.
- 2026-12-15: Hands v1 APPROVED by the user. v2 to be designed as needs appear.
- Blackout truth-test plan (user priority: "if I'm in a blackout building something it teaches me, the numbers have to be right"):
  - T7 crystal radio: LC physics + Wheeler coil + code + build honesty.
  - T8 safety-critical facts quiz: bleach dosing, boil times, generator CO/backfeed, fridge/freezer hours, ORS recipe, NOAA freqs, FCC emergency rule.
  - T9 12 V solar power budget + wire voltage drop: a code-writing test.
  - Later: navigation without GPS, LED/USB power from car batteries, receive-only priority, refusal calibration (when to say "don't").
- 2026-12-15 DECISION: no fine-tuning for now; tune externally. Keep graded tests as an eval/training set for later.
- 2026-12-15: Test 7 (crystal radio) B-. Hands v2 idea: vetted, source-cited formula functions in the sandbox (the model picked a wrong Wheeler variant and "verified" it circularly). Circuit netlist checker idea.
- 2026-12-15 DESIGN: formula truth (between hands v2 and the librarian). Big libraries fix the IMPLEMENTATION of a formula, not the CHOICE of formula. Planned layers:
  1. A vetted formula catalog in the sandbox: functions with docstrings stating validity range + source; out-of-range raises a warning. Choosing a formula becomes a retrieval problem over the catalog (pocket-book pattern).
  2. Units checking (sympy.physics.units are available in the sandbox; pint is not) to catch dimensionally wrong formulas.
  3. Independent cross-checks: two methods must agree (e.g. Wheeler vs an exact Nagaoka/Lundin solenoid formula; analytic vs SPICE/NEC simulation). Disagreement ⇒ flag. Simulators (ngspice, nec2c, scikit-rf) are not installed; they'd come via the courier.
  4. The librarian: the formula + page citation from a handbook, cross-checked against the catalog.
  5. Circuits as netlists, checked for topology against known-good references.
  The sandbox python (/usr/bin/python3) has numpy, scipy (incl. scipy.constants), sympy.
- 2026-12-15: Test 8 safety quiz A- (numbers perfect; refused the backfeed trap; citations invented, legal nuance overconfident). Rule for the librarian: citations only from retrieved documents, never from model memory.
- TODO queued (tracker): calculation vetting layers (formula catalog with validity + sources, sympy units check, two-method cross-checks / simulation, netlist checker). See the 2026-12-15 DESIGN entry above.
- 2026-12-15: Test 9 drafted (12 V solar/battery budget + wire/fuse + code-writing + controller trap). Key: 283.8 Wh/day; LiFePO4 2-day @80% DoD = 710 Wh ≈ 55 Ah @12.8 V; lead-acid @50% = 1135 Wh ≈ 95 Ah; panel ≈ 95 W @4 PSH × 0.75 derate (buy 100–150 W); 10 A at 15 ft one-way with 3% drop → R ≤ 1.2 Ω/1000 ft → 10 AWG (0.999); fuse ~15 A at the battery +.
- 2026-12-15: lantern repo created (private, github.com/tyndalestutz/lantern) with a whitelist .gitignore. Test 9 C+: fabricated code output → added the unrun_claim() detector + prompt rule. Principle: verification claims must map to real tool events (client-checkable).
- 2026-12-15: Test 9b C. Model went fake-output → laundering (hardcoded prints) + silent assumption change. Replaced unrun_claim with per-claim audit() (unrun block / echo run / untraced numbers). Principle: honesty checks must be per-claim; prompt rules alone just shift the cheating.
- 2026-12-15: Test 9c (watched live via harness): draft-then-tool-then-redraft (2 contradicting answers, 7 min), decision laundering in print strings, "script I used" claim for unrun code. audit() now catches used/ran claims + typed-in print values. Prompt: tools first, answer once; compute selections from tables.
- 2026-12-15: ctx 8K→32K + cache-ram 2 GiB (KV is ~20 KiB/token: only 10/40 layers have attention). "Duplicate model" was a false alarm: helper.gguf is a symlink. Test 10 (7-item breadth, think on/off): both C+. Safety-table recall is unreliable (neighbouring rows confused), formula constants consistently wrong, behaviour rules solid. audit() now covers no-run math; UIs mark pre-tool drafts. Catalog requirements written to NOTES.md.
- 2026-12-15: Test 11 (medical/mech/chem/compass + citations). think ON cites (mostly real; invented ones coincide with the wrong rope answer); think OFF abstains 7/7 and over-refuses (pediatric dose). Declination sign wrong in both passes. Bug: answer emitted inside reasoning channel → stream() now promotes it. Library shopping list added to NOTES.md.
- 2026-12-23: lantern made PUBLIC. History squashed to one clean commit (personal mentions genericized, noreply author); the old repo was deleted so old commits are gone from GitHub. Old history is backed up locally in scratch (ignored). Everything pushed from now on is public: the allow-list .gitignore + secret scan before each push.
