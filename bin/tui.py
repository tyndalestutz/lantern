"""Full-screen llama chat (prompt_toolkit Application).

Layout, top to bottom:
    transcript  (scrolls: mouse wheel, PgUp/PgDn; follows new text while you're at the bottom)
    ── gray rule
    ❯ input     (Enter sends, Alt+Enter new line)
    dashboard   (fixed: owned by the window, never by the scroll)

The transcript area is a VSplit with an (empty for now) side-pane slot. That's the groundwork for
tiling: a LaTeX scratch pad, a source/page viewer for the librarian, etc. See NOTES at the bottom.

On exit the whole conversation is printed to the normal terminal, so it stays in your scrollback.
"""
import io, json, os, re, subprocess, sys, threading, time
from datetime import datetime
from pathlib import Path

from prompt_toolkit.application import Application
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.data_structures import Point
from prompt_toolkit.formatted_text import ANSI, to_formatted_text
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, VSplit, Layout, Window, ConditionalContainer
from prompt_toolkit.layout.controls import BufferControl, FormattedTextControl, UIControl, UIContent
from prompt_toolkit.layout.dimension import Dimension
from prompt_toolkit.layout.processors import BeforeInput
from prompt_toolkit.filters import Condition
from prompt_toolkit.mouse_events import MouseEventType
from prompt_toolkit.styles import Style
from prompt_toolkit.utils import get_cwidth
from prompt_toolkit.output import ColorDepth
from rich.console import Console
from rich.rule import Rule
from rich.text import Text

SCRATCH = Path.home() / "ai" / "scratch"     # /save writes raw markdown (LaTeX intact) here


_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


def copy_to_clipboard(text):
    """Hand text to a tiny detached helper that owns the X clipboard (see clip.py)."""
    global _clip_proc
    try:
        if _clip_proc and _clip_proc.poll() is None:
            _clip_proc.kill()
    except NameError:
        pass
    _clip_proc = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve().parent / "clip.py")],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  start_new_session=True)
    _clip_proc.stdin.write(text.encode()); _clip_proc.stdin.close()


class Transcript(UIControl):
    """Holds rich renderables; renders them to ANSI lines at the current width (cached per width).
    Owns its own scrolling and text selection (drag to select, auto-scrolls at the edges,
    copies on release), so the dashboard can stay fixed like Claude Code's."""

    def __init__(self, L):
        self.L = L
        self.blocks = []          # rich renderables, in order
        self.preview = None       # the line currently being typed (transient)
        self._cache = {}          # (id(block), width) -> (ansi lines, plain lines)
        self.top = 0              # first visible line
        self.follow = True        # stick to the bottom as text arrives
        self.height = 10
        self.width = 80
        self.pad = 0              # blank rows above the text when the chat is short
        self.flash = None         # (message, time) shown briefly in the hint row
        self.lock = threading.RLock()

    def add(self, renderable):
        with self.lock:
            self.blocks.append(renderable)

    def _render(self, r, width):
        buf = io.StringIO()
        Console(file=buf, force_terminal=True, color_system="truecolor", theme=self.L.THEME,
                width=max(20, width), highlight=False).print(r)
        ansi = buf.getvalue().rstrip("\n").split("\n")
        return ansi, [_ANSI_RE.sub("", l) for l in ansi]

    def both(self, width):
        with self.lock:
            a, p = [], []
            for b in self.blocks:
                key = (id(b), width)
                if key not in self._cache:
                    self._cache[key] = self._render(b, width)
                a += self._cache[key][0]; p += self._cache[key][1]
            if self.preview:
                pa, pp = self._render(self.preview, width)
                a += pa; p += pp
            return a, p

    def lines(self, width):
        return self.both(width)[0]

    def create_content(self, width, height):
        self.height, self.width = height, width
        lines, _ = self.both(width)
        n = len(lines)
        maxtop = max(0, n - height)
        if self.follow or self.top > maxtop:
            self.top = maxtop
        view = lines[self.top:self.top + height]
        self.pad = height - len(view)
        frags = [[]] * self.pad + [to_formatted_text(ANSI(l)) for l in view]
        return UIContent(get_line=lambda i: frags[i], line_count=len(frags), show_cursor=False,
                         cursor_position=Point(0, 0))

    def scroll(self, delta):
        self.top = max(0, self.top + delta)
        self.follow = False
        self._maybe_follow()

    def _maybe_follow(self):
        total = len(self.lines(self.width))
        if self.top >= max(0, total - self.height):
            self.follow = True

    def is_focusable(self):
        return False


COMMANDS = {"/help", "/src", "/bad", "/think", "/reset", "/clear", "/stats", "/copy", "/code", "/save", "/quit", "/exit"}

def run(L, messages):
    tr = Transcript(L)
    busy = {"on": False, "phase": "idle", "t0": None, "ntok": 0, "hold": None}
    last = {"raw": ""}

    def note(text, style="dim"):
        tr.add(Text(text, style=style))

    if L.eyes_banner():
        note(L.eyes_banner())
    if not L.SMALL:
        note("pre-reading instructions in the background (~75 s, once per chat); ask away, a question sent "
             "sooner just waits for it")

    # --- the reply worker (runs in a thread so the UI stays live) ---
    def reply_worker(app):
        t0 = time.time()
        busy.update(on=True, phase="wait", t0=t0, ntok=0, hold={})
        out, pending, think_tok, timings, finish, stopped, err = [], "", 0, {}, None, False, None
        n0 = len(messages)
        runs, mark = [], 0
        rr = L.LineRenderer(tr.add)

        def set_preview():
            if pending.strip():
                tr.preview = L.bullet(Text(pending, style="default" if rr.code is None else "dim"), rr.first)
            else:
                tr.preview = None

        try:
            for kind, chunk in L.stream(messages, busy["hold"]):
                if kind == "timings":
                    timings = chunk; continue
                if kind == "note":
                    tr.add(Text(chunk, style="yellow")); continue
                if kind == "progress":
                    app.invalidate(); continue
                if kind == "finish":
                    finish = chunk; continue
                if kind in ("tool", "tool_result"):
                    if kind == "tool":
                        runs.append([chunk, ""])
                    elif runs:
                        runs[-1][1] = chunk
                    if out and not "".join(out).endswith("\n\n"):
                        out.append("\n\n")
                    if pending:
                        ln, pending = pending, ""
                        rr.line(ln)
                    rr.first = False
                    if kind == "tool" and L.is_draft("".join(out)[mark:]):
                        tr.add(Text(L.DRAFT_NOTE, style="yellow"))
                    if kind == "tool_result":
                        mark = len("".join(out))
                    tr.add(L.tool_block(chunk) if kind == "tool" else
                           L.tool_out(chunk, 30 if runs and runs[-1][0].startswith(("👁", "📚")) else 12))
                    busy["phase"] = "tool" if kind == "tool" else "wait"
                    set_preview(); app.invalidate()
                    continue
                busy["ntok"] += 1
                if kind == "think":
                    busy["phase"] = "think"; think_tok += 1
                else:
                    if busy["phase"] == "think":
                        tr.add(Text(f"✻ thought for {time.time() - t0:.0f}s ({think_tok} tok)",
                                    style=f"italic {L.TEAL}"))
                    busy["phase"] = "text"; out.append(chunk); pending += chunk
                    while "\n" in pending:
                        ln, pending = pending.split("\n", 1)
                        rr.line(ln)
                    set_preview()
                app.invalidate()
        except Exception as e:      # includes the socket being closed by a cancel
            if busy["hold"].get("cancel"):
                stopped = True
            else:
                err = e
        if busy["hold"].get("cancel"):
            stopped = True
        tr.preview = None
        if pending:
            rr.line(pending)
        rr.close()

        secs = time.time() - t0
        text = "".join(out)
        if err is not None:
            tr.add(Text(f"✗ {L.friendly_error(err)}", style="bold red"))
        if timings:
            L.state["ctx"] = timings.get("cache_n", 0) + timings.get("prompt_n", 0) + timings.get("predicted_n", 0)
            L.state["tps"] = timings.get("predicted_per_second")
            if L.state["tps"]:
                L.state["speeds"].append(L.state["tps"])
        elif stopped:
            L.state["ctx"] += busy["ntok"]
        if finish == "length":
            tr.add(Text("✂ cut off: hit the length/context limit" + (" while thinking (try /think off or /reset)"
                        if not text.strip() else ". Ask \"continue\" or /reset."), style="yellow"))
        for warn in L.audit(text, runs, L.last_user(messages), L.tool_history(messages)):
            tr.add(Text(f"⚠ {warn}", style="bold yellow"))
        for note in L.library_notes(text, messages):
            tr.add(note)
        for w in (L.rails(text) if L.SMALL else []):
            tr.add(Text(f"⚠ rails: {w}", style="yellow"))
        tps = f" · {L.state['tps']:.1f} tok/s" if L.state["tps"] and not stopped else ""
        verb = "Stopped after" if stopped else "Cooked for"
        tr.add(Text.assemble(("✻ ", L.ACCENT), (f"{verb} {secs:.0f}s · {busy['ntok']} tok{tps}", "dim")))
        tr.add(Text(""))

        if text.strip() and err is None:
            messages.append({"role": "assistant", "content": text})   # raw text: LaTeX kept intact
            last["raw"] = text
            L.state["turns"] += 1
        else:
            del messages[n0 - 1:]            # failed/empty turn: forget the question + any tool exchange
        L.MEM = L.server_mem()
        busy.update(on=False, phase="idle", t0=None, hold=None)
        app.invalidate()

    # --- commands ---
    def command(q, app):
        c = q.lower()
        if c in ("/quit", "/exit", "/q"):
            app.exit(); return
        if c == "/help":
            note(L.HELP + "\n/src [N]  sources behind the last answer; /src N shows one in full\n/bad [note]  flag the last answer as wrong (saved locally with its sources, for fixing)\n/copy    copy the whole last reply to the clipboard (raw markdown)\n/copy all  copy the whole conversation (use this when you can't select past the screen edge)\n/code    copy just the last code block (use this for commands: screen-wrapped lines break when pasted)\n/save    write this chat (raw markdown, LaTeX intact) to ~/ai/scratch/ (command outputs folded; /save full keeps them)\n"
                          "scroll   mouse wheel, ↑/↓ or PgUp/PgDn · drag selects (terminal) · Ctrl+Shift+C copies · /copy grabs a whole reply · Esc stops a reply")
        elif c == "/src" or c.startswith("/src "):
            arg = q[4:].strip()
            note(L.librarian.show_source(arg, messages) if arg else L.librarian.sources_list(messages), "default")
        elif c.startswith("/bad"):
            # flag the last answer as wrong: question, what the library gave it, answer, warnings → a local file
            # (gitignored) that becomes the regression list and the shopping list for new sources
            ui = max((k for k, m in enumerate(messages) if m["role"] == "user"), default=None)
            if ui is None or not last["raw"]:
                note("nothing to flag yet"); return
            turn = messages[ui:]
            calls = [f"{t['function']['name']} {t['function']['arguments']}" for m in turn for t in (m.get("tool_calls") or [])]
            warns, srcs = L.librarian.check_citations(last["raw"], messages)
            SCRATCH.mkdir(parents=True, exist_ok=True)
            f = SCRATCH / "bad-answers.md"
            with open(f, "a") as fh:
                fh.write(f"\n## {datetime.now():%Y-%m-%d %H:%M} · {L.MODEL} · think {'on' if L.state['think'] else 'off'}\n"
                         f"note: {q[4:].strip() or '-'}\n\nQ: {L.librarian.typed(messages[ui].get('content') or '')}\n\n"
                         f"tools:\n" + "".join(f"- {x[:200]}\n" for x in calls) +
                         "sources:\n" + "".join(f"- {x}\n" for x in srcs) + "warnings:\n" + "".join(f"- {x}\n" for x in warns) +
                         f"\nA:\n{last['raw']}\n")
            os.chmod(f, 0o600)
            note(f"flagged → {f} (thanks: this becomes a test case)")
        elif c == "/think":
            L.state["think"] = not L.state["think"]
            note(f"thinking {'on: slower, more careful' if L.state['think'] else 'off'}")
        elif c == "/reset":
            del messages[1:]; L.state.update(ctx=0, turns=0); L.prewarm_bg(); note("conversation cleared")
        elif c == "/stats":
            note(f"model {L.MODEL} · context {L.state['ctx']}/{L.CTX} · turns {L.state['turns']} · "
                 f"instructions {L.state.get('warm') or '-'} · "
                 f"thinking {'on' if L.state['think'] else 'off'} · server RAM {L.server_mem()}")
        elif c in ("/copy all", "/copy chat"):
            txt = "\n\n".join(f"{'❯ ' if m['role'] == 'user' else ''}{m.get('content') or ''}".strip()
                                for m in messages[1:] if m["role"] in ("user", "assistant") and m.get("content"))
            if txt:
                copy_to_clipboard(txt)
                tr.flash = (f"copied the whole conversation · {len(txt)} chars (questions + replies)", time.time())
            else:
                note("nothing to copy yet")
        elif c in ("/copy code", "/code"):
            blocks = re.findall(r"```[^\n]*\n(.*?)```", last["raw"] or "", re.S)
            if blocks:
                copy_to_clipboard(blocks[-1].rstrip("\n"))
                n = blocks[-1].count("\n") + 1
                tr.flash = (f"copied the last code block · {n} line{'s' if n > 1 else ''} · paste-safe (no wrapping)", time.time())
            else:
                note("no code block in the last reply")
        elif c == "/copy":
            if last["raw"]:
                copy_to_clipboard(last["raw"])
                tr.flash = (f"copied the last reply · {len(last['raw'])} chars", time.time())
            else:
                note("nothing to copy yet")
        elif c in ("/save", "/save full"):
            SCRATCH.mkdir(parents=True, exist_ok=True)
            f = SCRATCH / f"chat-{datetime.now():%Y%m%d-%H%M%S}.md"
            full = c.endswith("full")

            def show(m):
                txt = m.get("content") or ""
                if m["role"] == "tool" and not full:
                    txt = L.look.collapse(txt)          # command + first lines only; /save full keeps all
                for t in m.get("tool_calls") or []:
                    fn = t["function"]
                    try:
                        a = json.loads(fn["arguments"])
                    except Exception:
                        a = {"code": fn["arguments"]}
                    if fn["name"] == "shell":
                        txt += f"\n👁 $ {a.get('command', '')}"
                    elif fn["name"] == "probe":
                        txt += f"\n👁 probe {a.get('name', '')} {a.get('arg') or ''}".rstrip()
                    elif fn["name"].startswith("library_"):
                        txt += "\n" + L.librarian.label(fn["name"], a)
                    else:
                        txt += f"\n```python\n{a.get('code', '')}\n```"
                return f"## {m['role']}\n\n{txt.strip()}"
            body = "\n\n".join(show(m) for m in messages[1:])
            f.write_text(body + "\n"); os.chmod(f, 0o600)
            note(f"saved {len(messages) - 1} messages → {f}")
        else:
            note(f"unknown command {q}. /help lists them", "yellow")

    # --- input ---
    buf = Buffer(multiline=True)
    kb = KeyBindings()

    @kb.add("enter")
    def _(ev):
        q = buf.text.strip()
        if busy["on"]:
            return                               # one reply at a time
        buf.reset()
        if not q:
            return
        tr.follow = True
        if q.startswith("/") and q.split()[0].lower() in COMMANDS:
            command(q, ev.app); return
        if q.startswith("/") and " " not in q:
            command(q, ev.app); return              # unknown /word: command() says so
        tr.add(Text(""))
        tr.add(Text.assemble(("❯ ", f"bold {L.ACCENT}"), (q, "bold #ffffff")))
        tr.add(Text(""))
        messages.append({"role": "user", "content": q})
        threading.Thread(target=reply_worker, args=(ev.app,), daemon=True).start()

    @kb.add("escape", "enter")
    def _(ev):
        buf.insert_text("\n")

    def cancel():
        h = busy.get("hold")
        if busy["on"] and h is not None:
            h["cancel"] = True
            r = h.get("resp")
            if r is not None:
                try:
                    r.close()
                except Exception:
                    pass
            return True
        return False

    @kb.add("c-c")
    def _(ev):
        if not cancel():
            buf.reset()

    @kb.add("escape")
    def _(ev):
        cancel()

    @kb.add("c-d")
    def _(ev):
        if not buf.text:
            cancel(); ev.app.exit()

    def multi():
        return "\n" in buf.text

    @kb.add("up", filter=Condition(lambda: not multi()))
    def _(ev):
        tr.scroll(-3)

    @kb.add("down", filter=Condition(lambda: not multi()))
    def _(ev):
        tr.scroll(3)

    @kb.add("pageup")
    def _(ev):
        tr.scroll(-max(1, tr.height - 2))

    @kb.add("pagedown")
    def _(ev):
        tr.scroll(max(1, tr.height - 2))

    # --- widgets ---
    def ansi(r):
        return ANSI(L.to_ansi(r))

    def dash():
        return ansi(L.dashboard(busy["phase"] if busy["on"] else "idle", busy["t0"], busy["ntok"]))

    def rule():
        return ansi(Rule(style=L.GRAY))

    def hint_on():
        return (not tr.follow) or (tr.flash is not None and time.time() - tr.flash[1] < 2.5)

    def scroll_hint():
        if tr.flash is not None and time.time() - tr.flash[1] < 2.5:
            return ANSI(L.to_ansi(Text(f"  ✓ {tr.flash[0]}", style=f"bold {L.GREEN}")))
        if tr.follow:
            return ""
        return ANSI(L.to_ansi(Text("  ↓ more below · PgDn / scroll to follow", style=f"bold {L.GOLD}")))

    class TrackedTranscript(Window):
        def write_to_screen(self, screen, mouse_handlers, write_position, parent_style, erase_bg, z_index):
            tr._last_width = write_position.width
            super().write_to_screen(screen, mouse_handlers, write_position, parent_style, erase_bg, z_index)

    side = {"pane": None}       # groundwork: a renderable shown in a right-hand tile (LaTeX, sources...)
    body = VSplit([
        TrackedTranscript(content=tr, wrap_lines=False, height=Dimension(min=3, weight=1)),
        ConditionalContainer(
            VSplit([Window(width=1, char="│", style="fg:#808080"),
                    Window(FormattedTextControl(lambda: ansi(side["pane"]) if side["pane"] else ""),
                           width=Dimension(weight=1))]),
            filter=Condition(lambda: side["pane"] is not None)),
    ])
    root = HSplit([
        body,
        ConditionalContainer(Window(FormattedTextControl(scroll_hint), height=1),
                             filter=Condition(hint_on)),
        Window(FormattedTextControl(rule), height=1),
        Window(BufferControl(buf, input_processors=[BeforeInput(lambda: [("class:prompt", "❯ ")])]),
               height=lambda: Dimension(min=1, max=6, preferred=buf.document.line_count),
               dont_extend_height=True, wrap_lines=True),
        Window(FormattedTextControl(dash), height=7),
    ])

    app = Application(layout=Layout(root, focused_element=buf), key_bindings=kb, full_screen=True,
                      mouse_support=False,          # terminal owns the mouse: native select, Ctrl+Shift+C copies
                      color_depth=ColorDepth.TRUE_COLOR, refresh_interval=0.15,
                      style=Style.from_dict({"prompt": f"{L.ACCENT} bold"}))

    tr.add(Text.assemble(("🦙 ", ""), ("what's up?", f"bold {L.ACCENT}"),
                         ("   /help · Esc stops a reply · wheel/PgUp scrolls · /copy · /code · Ctrl+D leaves", "dim")))
    tr.add(Text(""))
    L.MEM = L.server_mem()
    try:
        app.run()
    finally:
        cancel()
        # leave the conversation in the normal terminal scrollback
        for b in tr.blocks:
            L.con.print(b)


# NOTES (groundwork for tiles / LaTeX scratch pad; nothing below is wired up yet)
# - side["pane"] takes any rich renderable and shows it in a right-hand tile. Next steps:
#     /pane off|sources|tex  · Ctrl+W to switch focus · width split 60/40.
# - LaTeX: the terminal can't draw it. Plan: /tex writes the last reply's math (raw, from
#   messages[-1]; we never store the Unicode-ified version) into ~/ai/scratch/tex/N.tex, runs the
#   local pdflatex (installed) inside a no-network sandbox, and opens the PDF in a viewer window
#   tiled next to the terminal. Fallback: sixel/kitty graphics if the terminal supports them.
# - Sources pane (librarian): show the retrieved passage + page number next to the answer, so
#   claims and their evidence sit side by side ("truth is king").
