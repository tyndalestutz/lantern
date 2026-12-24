"""The librarian's index: turn the archives in ~/ai/library/ into small, citable passages, and search them.

  lib build [--redo FAMILY|all] [--dry-run] [--workers N] [--optimize]   index what's new/changed
  lib status                                                what's indexed, what was skipped, what needs OCR
  lib search WORDS... [-n 8]                                a short menu of passages (what the model will see)
  lib read ID [--around N]                                  one passage, with its source (and N neighbours)
  lib ask [-v] "question"                                   code searches, the loaded model answers from the top passages

Design (docs/library-plan.md):
- Nothing is ever read whole. Articles are cut at their headings into passages of ~120-300 words.
- Each passage keeps its source, tier (official / reference / community), title, section and page(s).
- Passage ids are stable: the same text in the same document keeps its id across rebuilds, so a citation
  [L:1234] in a saved chat keeps pointing at the same words.
- Incremental: each archive is rebuilt only if it's new, changed, or its rules changed (extractor version).
  Each archive is rebuilt inside one transaction, so a crash never leaves a half-built source.
- De-duplication: identical PDFs (by hash) and identical passages are indexed once.
- Archive content is untrusted data: it's parsed with the standard library / poppler, never executed.
"""
import hashlib, html, json, multiprocessing as mp, os, re, sqlite3, subprocess, sys, tempfile, time, tomllib
from html.parser import HTMLParser
from pathlib import Path

LIB = Path.home() / "ai" / "library"
DB_PATH = LIB / "library.db"
CATALOG = Path(__file__).resolve().parent / "catalog.toml"
EXTRACTOR = 2                       # bump when extraction/chunking changes: forces a rebuild of every source
TARGET, MAXW, MINW = 180, 300, 40   # passage size in words (~1.35 tokens per word)

# ----------------------------------------------------------------------------------------------- catalog
def load_catalog():
    c = tomllib.loads(CATALOG.read_text())
    syn = {k.lower(): [k.lower()] + [x.lower() for x in v] for k, v in c.get("expand", {}).items()}
    return c, syn

def family_of(name):
    """wwwnc.cdc.gov_en_all_2024-11.zim -> wwwnc.cdc.gov_en_all ; date -> 2024-11"""
    stem = re.sub(r"\.(zim|pdf|txt|md|html?)$", "", name, flags=re.I)
    m = re.match(r"(.+?)_(\d{4}-\d{2}[a-z]?)$", stem)
    return (m.group(1), m.group(2)) if m else (stem, "")

def rule_for(cat, family):
    for r in cat["source"]:
        if re.search(r["match"], family): return r
    raise SystemExit(f"no catalog rule matches {family}")

# ----------------------------------------------------------------------------------------------- text
def norm(s):
    return re.sub(r"\s+", " ", s).strip()

def words(s):
    return len(s.split())

def thash(s):
    # whitespace/case-insensitive only: "1.5 ml" and "15 ml" must NOT look identical
    return hashlib.sha1(norm(s).lower().encode()).hexdigest()[:16]

def split_long(text, maxw=MAXW):
    """Split an over-long paragraph at sentence ends into pieces of <= maxw words."""
    if words(text) <= maxw: return [text]
    out, cur = [], []
    for sent in re.split(r"(?<=[.!?;:])\s+", text):
        sw = sent.split()
        if len(sw) > maxw:                       # no sentence breaks (tables, lists): hard split
            if cur: out.append(" ".join(cur)); cur = []
            for i in range(0, len(sw), maxw): out.append(" ".join(sw[i:i + maxw]))
            continue
        if len(cur) + len(sw) > maxw and cur:
            out.append(" ".join(cur)); cur = []
        cur += sw
    if cur: out.append(" ".join(cur))
    return out

def chunk(blocks):
    """blocks: [("h", level, text, page) | ("p", 0, text, page)] -> [(section, text, pages)].
    Cut at headings; pack paragraphs to ~TARGET words; never exceed MAXW; merge tiny leftovers."""
    out, heads = [], {}
    buf, bufw, sec, pages = [], 0, "", []

    def flush():
        nonlocal buf, bufw, pages
        if buf: out.append([sec, "\n".join(buf), pages])
        buf, bufw, pages = [], 0, []

    def section_now():
        return " › ".join(heads[k] for k in sorted(heads))[:160]

    for kind, level, text, page in blocks:
        text = norm(text)
        if not text: continue
        if kind in ("h", "H"):                   # "H" = hard break (e.g. each forum answer): always a new passage
            flush()                              # always: a heading never ends up labelling the wrong text
            heads = {k: v for k, v in heads.items() if k < level}
            if level > 1: heads[level] = text[:80]     # h1 is the page title: already stored as the title
            if not buf: sec = section_now()
            continue
        for piece in split_long(text):
            pw = words(piece)
            if bufw and bufw + pw > MAXW: flush()
            if not buf: sec = section_now()
            buf.append(piece); bufw += pw
            if page and page not in pages: pages.append(page)
            if bufw >= TARGET: flush()
    flush()
    # tiny passages (short sections) are glued to a neighbour, with their heading kept INSIDE the text,
    # so "Dosage for children" never gets read as part of "Dosage for adults". Nothing is dropped.
    def labelled(p, host_sec):
        return p[1] if p[0] == host_sec or not p[0] else f"[{p[0].split(' › ')[-1]}] {p[1]}"
    merged, carry = [], None
    for p in out:
        if carry:                                # a tiny passage waiting for a following host
            sec_ = carry[0] or p[0]              # section label: where the passage starts
            p = [sec_, labelled(carry, sec_) + "\n" + labelled(p, sec_), carry[2] + [x for x in p[2] if x not in carry[2]]]
            carry = None
        if words(p[1]) < MINW:
            if merged and words(merged[-1][1]) + words(p[1]) <= MAXW * 1.2:
                m = merged[-1]; m[1] += "\n" + labelled(p, m[0]); m[2] += [x for x in p[2] if x not in m[2]]
            else:
                carry = p
            continue
        merged.append(p)
    if carry: merged.append(carry)
    res = []
    for sec_, t, pg in merged:                   # the menu label names every section the passage covers
        extra = [h for h in dict.fromkeys(re.findall(r"^\[([^\]\n]{1,80})\] ", t, re.M)) if h != sec_.split(" › ")[-1]]
        res.append(((sec_ + (" + " if sec_ else "") + " + ".join(extra))[:200] if extra else sec_, t, pg))
    return res

# ----------------------------------------------------------------------------------------------- HTML
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
SKIP_TAGS = {"script", "style", "nav", "header", "footer", "noscript", "aside", "button", "form", "svg", "select",
             "iframe", "template", "sup", "figure"}
INLINE_SKIP = {"sup", "button", "select"}
MAX_DEPTH, MAX_HTML = 400, 3_000_000
INLINE = {"b", "i", "em", "strong", "a", "u", "small", "abbr", "code", "sub", "mark", "s", "q", "cite", "var"}
HEAD = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 5, "summary": 5}
BLOCK = {"p", "div", "li", "tr", "dd", "dt", "pre", "blockquote", "section", "article", "table", "ul", "ol",
         "figcaption", "caption", "main", "details", "dl"}

class Extract(HTMLParser):
    def __init__(self, roots, skip):
        super().__init__(convert_charrefs=True)
        self.roots, self.skip_re = roots, skip
        self.stack, self.inroot, self.skip, self.blocks, self.cur, self.cells = [], 0, 0, [], [], 0
        self.head = None

    def _matches_root(self, tag, ident, cls):
        for r in self.roots:
            if r.startswith("id=") and ident == r[3:]: return True
            if r.startswith("class=") and r[6:] in cls.split(): return True
            if "=" not in r and tag == r: return True
        return False

    def active(self):
        return (self.inroot > 0 or not self.roots) and self.skip == 0

    def para(self):
        t = norm("".join(self.cur)).strip(" |")
        self.cur = []; self.cells = 0
        if not t: return
        if self.head is not None: self.head.append(t)
        else: self.blocks.append(("p", 0, t, None))

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            if tag == "br" and self.active(): self.cur.append(" ")
            return
        if (tag in BLOCK or tag in HEAD) and self.stack and self.stack[-1][0] in INLINE_SKIP:
            self.handle_endtag(self.stack[-1][0])     # an unclosed <sup> must not swallow the rest of the page
        if len(self.stack) >= MAX_DEPTH: return      # absurd nesting (broken or hostile page): ignore deeper tags
        a = dict(attrs); ident = a.get("id") or ""; cls = a.get("class") or ""
        style = (a.get("style") or "").replace(" ", "").lower()
        skip = tag in SKIP_TAGS or bool(self.skip_re and self.skip_re.search(f" {ident} {cls} "))
        # text a reader never sees is not indexed (it's also a hiding place for injected instructions)
        skip = skip or "hidden" in a or a.get("aria-hidden") == "true" or any(
            x in style for x in ("display:none", "visibility:hidden", "font-size:0", "opacity:0"))
        root = bool(self.roots) and self.inroot == 0 and self._matches_root(tag, ident, cls)
        self.stack.append((tag, skip, root))
        if skip: self.skip += 1
        if root: self.inroot += 1
        if not self.active(): return
        if tag not in INLINE: self.cur.append(" ")     # <span>Australia</span><span>Healthy… → two words
        # Stack Exchange: mark the question and each answer as its own section (with its vote score)
        if tag == "div" and re.match(r"answer-\d+$", ident):
            self.para(); acc = " ✓ accepted" if "accepted-answer" in cls else ""
            self.blocks.append(("H", 2, f"Answer (score {a.get('data-score', '?')}{acc})", None))
        elif tag == "div" and ident == "question":
            self.para(); self.blocks.append(("H", 2, f"Question (score {a.get('data-score', '?')})", None))
        if tag in HEAD:
            self.para(); self.head = []
        elif tag in ("td", "th"):
            if self.cells: self.cur.append(" | ")
            self.cells += 1
        elif tag in BLOCK:
            self.para()
            if tag == "li": self.cur.append("- ")

    def handle_endtag(self, tag):
        if tag in VOID or not any(t == tag for t, _, _ in self.stack): return
        while self.stack:
            t, skip, root = self.stack.pop()
            was_active = self.active()
            if t in HEAD and self.head is not None and was_active:
                self.para(); h = norm(" ".join(self.head)); self.head = None
                if h: self.blocks.append(("h", HEAD[t], h, None))
            elif t in BLOCK and was_active:
                self.para()
            if skip: self.skip -= 1
            if root: self.inroot -= 1
            if t == tag: break

    def handle_data(self, d):
        if self.active(): self.cur.append(d)

def html_blocks(text, roots, skip_re):
    p = Extract(roots, skip_re); p.feed(text); p.close(); p.para()
    if roots and not any(k == "p" for k, *_ in p.blocks):        # root not found: read the whole page
        p = Extract([], skip_re); p.feed(text); p.close(); p.para()
    return p.blocks

# ----------------------------------------------------------------------------------------------- PDF
MAX_PDF = 200_000_000
def _limits():                     # poppler parses untrusted files: cap its memory, CPU time and file writes
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (1_500_000_000, 1_500_000_000))
    resource.setrlimit(resource.RLIMIT_CPU, (120, 120))
    resource.setrlimit(resource.RLIMIT_FSIZE, (0, 0))
    os.nice(5)

def run(*args, timeout=180):
    r = subprocess.run(args, capture_output=True, timeout=timeout, preexec_fn=_limits, stdin=subprocess.DEVNULL)
    if len(r.stdout) > 50_000_000: raise ValueError("output too large")
    return r.stdout.decode("utf-8", errors="replace")

GAP = re.compile(r"\S {4,}\S")
def pdf_blocks(path):
    """pdftotext per page. Uses -layout (keeps tables like the bleach table as rows), but falls back to
    reading order for two-column pages (where -layout would interleave columns). Drops running headers."""
    info = run("pdfinfo", path)
    m = re.search(r"Pages:\s+(\d+)", info); npages = int(m.group(1)) if m else 0
    mt = re.search(r"^Title:\s+(.*)$", info, re.M)
    layout = run("pdftotext", "-layout", "-enc", "UTF-8", path, "-").split("\f")
    raw = run("pdftotext", "-enc", "UTF-8", path, "-").split("\f")
    chars = sum(len(re.sub(r"\s", "", p)) for p in raw)
    pages = []
    for i, lp in enumerate(layout):
        lines = [l for l in lp.splitlines() if l.strip()]
        gappy = sum(1 for l in lines if GAP.search(l.strip()) and len(l.strip()) > 50)
        two_col = lines and gappy / len(lines) > 0.45 and i < len(raw)
        pages.append(raw[i] if two_col else lp)
    # running headers/footers: short lines that repeat on many pages
    seen = {}
    for p in pages:
        for l in {norm(x) for x in p.splitlines() if 0 < len(x.strip()) < 90}:
            k = re.sub(r"\d+", "#", l); seen[k] = seen.get(k, 0) + 1
    rep = {k for k, n in seen.items() if n >= max(3, len(pages) * 0.3)}
    blocks, first_lines = [], []
    for pno, p in enumerate(pages, 1):
        para, prev_blank = [], True
        lines = p.splitlines()
        for j, raw_line in enumerate(lines):
            l = norm(raw_line)
            if not l:
                if para: blocks.append(("p", 0, " ".join(para), pno)); para = []
                prev_blank = True; continue
            edge = j < 3 or j >= len(lines) - 3        # headers/footers/page numbers live at the page edges only
            if edge and (re.sub(r"\d+", "#", l) in rep or re.fullmatch(r"(page\s*)?\d+(\s*of\s*\d+)?", l, re.I)):
                continue
            if pno == 1 and len(first_lines) < 8 and len(l) > 3: first_lines.append(l)
            if GAP.search(raw_line.strip()):                 # table row: keep as its own line, cells with |
                if para: blocks.append(("p", 0, " ".join(para), pno)); para = []
                blocks.append(("p", 0, re.sub(r" {4,}", " | ", raw_line.strip()), pno)); prev_blank = False; continue
            nxt = norm(lines[j + 1]) if j + 1 < len(lines) else ""
            listy = len(nxt) < 40 and not re.search(r"[.,;:]$", nxt)      # next line short too: a list, not a heading
            if (prev_blank and nxt and not listy and 3 <= len(l) <= 70 and len(l.split()) <= 10
                    and (len(l.split()) >= 2 or l.isupper()) and not re.search(r"[.,;:]$", l)
                    and re.match(r"[A-Z0-9]", l) and not re.match(r"[\d\W]+$", l)
                    and not re.match(r"(?i)(do not|don't|never|warning|caution|danger|note|important)\b", l)
                    and (l.isupper() or sum(w[:1].isupper() for w in l.split()) >= len(l.split()) / 2)):
                if para: blocks.append(("p", 0, " ".join(para), pno)); para = []
                blocks.append(("h", 3 if l.isupper() else 4, l.title() if l.isupper() else l, pno))
                blocks.append(("p", 0, l, pno))        # guessed headings also stay in the text: nothing is lost
                prev_blank = False; continue
            # joining lines: drop end-of-line hyphenation
            if para and para[-1].endswith("-") and l[:1].islower(): para[-1] = para[-1][:-1] + l
            else: para.append(l)
            prev_blank = False
        if para: blocks.append(("p", 0, " ".join(para), pno))
    meta_title = mt.group(1).strip() if mt else ""
    return blocks, npages, chars, meta_title, first_lines

JUNK_TITLE = re.compile(r"(?i)^(untitled|microsoft word|document\d*|subject:|author:|unknown|report title|front\s+cover|"
                        r"file:|https?:|www\.|[\w\\/ .()-]*\.(pdf|doc|max|tmp|ht\w*)$|\d+[a-z]*cvr$|\?|\s*$)")
def pick_title(meta_title, first_lines, fallback):
    if meta_title and not JUNK_TITLE.search(meta_title) and len(meta_title) > 3: return meta_title[:100]
    for l in first_lines:
        if len(l.split()) >= 2 and not JUNK_TITLE.search(l) and not re.match(r"[\d\W]+$", l): return l[:100]
    return fallback

# ----------------------------------------------------------------------------------------------- workers
_W = {}
def _winit(zim_path, roots, skip, tmp):
    os.nice(10)
    from libzim.reader import Archive
    _W["a"] = Archive(zim_path); _W["roots"] = roots
    _W["skip"] = re.compile("|".join(f"[ -]{re.escape(s)}[ -]" for s in skip)) if skip else None
    _W["tmp"] = tmp

def _w_html(eid):
    e = _W["a"].get_entry_by_id(eid)
    item = e.get_item()
    if item.size > MAX_HTML: return eid, e.path, e.title, [], {"error": f"page too big ({item.size} bytes)"}
    raw = bytes(item.content).decode("utf-8", errors="replace")
    return eid, e.path, e.title, chunk(html_blocks(raw, _W["roots"], _W["skip"])), None

def _w_html_batch(eids):
    return [_w_html(e) for e in eids]

def _w_pdf(eid):
    e = _W["a"].get_entry_by_id(eid)
    item = e.get_item()
    if item.size > MAX_PDF: return eid, e.path, e.title, [], {"sha": None, "error": f"too big ({item.size} bytes)"}
    data = bytes(item.content)
    sha = hashlib.sha256(data).hexdigest()
    f = Path(_W["tmp"]) / f"{os.getpid()}.pdf"; f.write_bytes(data)
    try:
        blocks, npages, chars, mt, first = pdf_blocks(str(f))
    except Exception as ex:            # a broken or hostile PDF must not stop the build
        return eid, e.path, e.title, [], {"sha": sha, "error": f"unreadable ({type(ex).__name__})"}
    finally:
        f.unlink(missing_ok=True)
    scanned = chars / max(1, npages) < 200
    return eid, e.path, e.title, ([] if scanned else chunk(blocks)), {
        "sha": sha, "pages": npages, "scanned": scanned, "meta_title": mt, "first": first}

# ----------------------------------------------------------------------------------------------- database
SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS sources(id INTEGER PRIMARY KEY, file TEXT UNIQUE, family TEXT, date TEXT, sha256 TEXT,
  size INTEGER, mtime REAL, tier TEXT, label TEXT, status TEXT, extractor INTEGER, rules TEXT,
  n_docs INTEGER, n_passages INTEGER, n_dup INTEGER, n_scanned INTEGER, built_at TEXT, build_s REAL);
CREATE TABLE IF NOT EXISTS docs(id INTEGER PRIMARY KEY, source_id INTEGER, path TEXT, title TEXT, kind TEXT,
  sha TEXT, pages INTEGER, tier TEXT, n_passages INTEGER, note TEXT, dup_of INTEGER);
CREATE INDEX IF NOT EXISTS docs_src ON docs(source_id);
CREATE INDEX IF NOT EXISTS docs_sha ON docs(sha);
CREATE TABLE IF NOT EXISTS passages(id INTEGER PRIMARY KEY, doc_id INTEGER, source_id INTEGER, ord INTEGER,
  section TEXT, pages TEXT, words INTEGER, tier TEXT, thash TEXT);
CREATE INDEX IF NOT EXISTS pass_doc ON passages(doc_id, ord);
CREATE INDEX IF NOT EXISTS pass_src ON passages(source_id);
CREATE INDEX IF NOT EXISTS pass_hash ON passages(thash);
CREATE TABLE IF NOT EXISTS keymap(key TEXT PRIMARY KEY, id INTEGER UNIQUE);
CREATE TABLE IF NOT EXISTS dups(source_id INTEGER, of_source_id INTEGER, n INTEGER);
CREATE VIRTUAL TABLE IF NOT EXISTS fts USING fts5(title, section, body, tokenize="porter unicode61 remove_diacritics 2");
"""

def db(readonly=False):
    if readonly:
        if not DB_PATH.exists(): raise SystemExit("no library index yet: run `lib build`")
        c = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    else:
        LIB.mkdir(exist_ok=True); c = sqlite3.connect(DB_PATH, isolation_level=None); c.executescript(SCHEMA)
        c.execute("PRAGMA synchronous=NORMAL")
    return c

def drop_source(c, sid, removing=False):
    """Delete a source's passages. If it's going away for good, sources that skipped duplicates of it must be
    rebuilt (they don't have that text themselves): returns their ids."""
    c.execute("DELETE FROM fts WHERE rowid IN (SELECT id FROM passages WHERE source_id=?)", (sid,))
    c.execute("DELETE FROM passages WHERE source_id=?", (sid,))
    c.execute("DELETE FROM docs WHERE source_id=?", (sid,))
    dependants = [r[0] for r in c.execute("SELECT DISTINCT source_id FROM dups WHERE of_source_id=? AND source_id!=?", (sid, sid))]
    c.execute("DELETE FROM dups WHERE source_id=?", (sid,))
    if removing: c.execute("DELETE FROM dups WHERE of_source_id=?", (sid,))
    return dependants            # rebuilt or removed: the text they skipped may no longer be here

RANK = {"official": 0, "reference": 1, "community": 2}

def rules_sig(rule, titles, names):
    """What a source's index depends on in the catalog: its rule + only the titles that apply to its files."""
    mine = {k: v for k, v in titles.items() if k in names}
    return json.dumps({**rule, "titles": mine}, sort_keys=True)

def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""): h.update(b)
    return h.hexdigest()

# ----------------------------------------------------------------------------------------------- build
CARDS = Path(__file__).resolve().parent / "cards"     # our own hand-checked cards (kept in git)

def rel_of(f):
    return str(f.relative_to(LIB)) if f.is_relative_to(LIB) else f"cards/{f.name}"

def path_of(rel):
    return CARDS / rel[6:] if rel.startswith("cards/") else LIB / rel

def scan_files():
    files = sorted((LIB / "zim").glob("*.zim")) + sorted(CARDS.glob("*.md"))
    if (LIB / "files").is_dir():
        files += sorted(p for p in (LIB / "files").rglob("*") if p.suffix.lower() in (".pdf", ".txt", ".md", ".html", ".htm")
                        and not p.name.startswith(".") and p.name != "SOURCES.txt")
    return files

def build(redo=None, dry=False, workers=2, optimize=False):
    cat, _ = load_catalog()
    c = db(); (LIB / ".work").mkdir(exist_ok=True)
    if not dry:                       # be a polite background job on a laptop that also runs the model
        os.nice(10); subprocess.run(["ionice", "-c3", "-p", str(os.getpid())], capture_output=True)
    files = scan_files()
    # newest file of each family wins; older ones are "superseded"
    newest = {}
    for f in files:
        fam, date = family_of(f.name)
        if fam not in newest or date > newest[fam][1]: newest[fam] = (f, date)
    known = {r[1]: r for r in c.execute("SELECT id, file, family, sha256, size, mtime, extractor, rules, status FROM sources")}
    plan, rebuild_ids = [], set()
    present = {rel_of(f) for f in files}
    for rel, r in known.items():                                    # removed files
        if rel not in present:
            plan.append(("remove", rel, None))
    for f in files:
        rel = rel_of(f); fam, date = family_of(f.name)
        rule = rule_for(cat, fam); r = known.get(rel); st = f.stat()
        names = {p.split("/")[-1] for p, in c.execute("SELECT path FROM docs WHERE source_id=? AND (kind='pdf' OR ?)",
                                                         (r[0], not rel.startswith("zim/")))} if r else set()
        rules = rules_sig(rule, cat.get("pdf_titles", {}), names)
        if newest[fam][0] != f:
            if not r or r[8] != "superseded": plan.append(("supersede", rel, f))
            continue
        why = None
        if not r: why = "new"
        elif r[8] != "ok": why = "retry"
        elif redo and redo in ("all", fam): why = "asked"
        elif r[6] != EXTRACTOR: why = "extractor changed"
        elif r[7] != rules: why = "catalog rules changed"
        elif (r[4], r[5]) != (st.st_size, st.st_mtime):
            if r[3] != sha256_file(f): why = "file changed"
            elif not dry: c.execute("UPDATE sources SET size=?, mtime=? WHERE id=?", (st.st_size, st.st_mtime, r[0]))
        if why: plan.append((f"build ({why})", rel, f))
    if not plan:
        print("library index is up to date."); return
    for act, rel, _ in plan: print(f"  {act:28s} {rel}")
    if dry: return

    for act, rel, f in plan:
        if act in ("remove", "supersede") and rel in known:
            c.execute("BEGIN")
            deps = drop_source(c, known[rel][0], removing=True)
            if act == "remove": c.execute("DELETE FROM sources WHERE id=?", (known[rel][0],))
            else: c.execute("UPDATE sources SET status='superseded', n_passages=0 WHERE id=?", (known[rel][0],))
            c.execute("COMMIT")
            rebuild_ids.update(deps)
        elif act == "supersede":
            fam, date = family_of(f.name)
            c.execute("INSERT INTO sources(file, family, date, status) VALUES(?,?,?,'superseded')", (rel, fam, date))
    todo = [(rel, f) for act, rel, f in plan if act.startswith("build")]
    # best tier first: when the same text is in an official and a hobby source, the official copy is the one kept
    tier_of = lambda rel: RANK.get(rule_for(cat, family_of(Path(rel).name)[0])["tier"], 9)
    done = set()
    while True:
        for rid in rebuild_ids:                                      # sources that skipped text of a changed one
            row = c.execute("SELECT file FROM sources WHERE id=? AND status='ok'", (rid,)).fetchone()
            if row and row[0] not in done and row[0] not in {t[0] for t in todo}:
                print(f"  {'build (lost a duplicate)':28s} {row[0]}"); todo.append((row[0], path_of(row[0])))
        rebuild_ids = set()
        todo = [t for t in todo if t[0] not in done]
        if not todo: break
        todo.sort(key=lambda t: (tier_of(t[0]), t[0]))
        rel, f = todo.pop(0)
        rebuild_ids.update(build_source(c, cat, rel, f, workers)); done.add(rel)
    c.execute("INSERT OR REPLACE INTO meta VALUES('built_at', ?)", (time.strftime("%Y-%m-%d %H:%M"),))
    if optimize or len(done) >= 3:
        print("optimizing search index…"); c.execute("INSERT INTO fts(fts) VALUES('optimize')"); c.execute("VACUUM")
    c.execute("PRAGMA wal_checkpoint(TRUNCATE)"); c.close()
    print(f"done. index: {DB_PATH.stat().st_size / 1e6:.0f} MB")

def build_source(c, cat, rel, f, workers):
    t0 = time.time()
    fam, date = family_of(f.name); rule = rule_for(cat, fam)
    titles = cat.get("pdf_titles", {})
    st = f.stat(); sha = sha256_file(f)
    tmp = tempfile.mkdtemp(prefix="build-", dir=str(LIB / ".work"))
    print(f"building {rel} …", flush=True)
    c.execute("BEGIN")
    old = c.execute("SELECT id FROM sources WHERE file=?", (rel,)).fetchone()
    deps = []
    if old:
        deps = drop_source(c, old[0]); sid = old[0]
    else:
        sid = c.execute("INSERT INTO sources(file, family, status) VALUES(?,?,'building')", (rel, fam)).lastrowid
    c.execute("UPDATE sources SET status='building' WHERE id=?", (sid,))
    seen_hash = {h: (s_, RANK.get(t, 9)) for h, s_, t in c.execute("SELECT thash, source_id, tier FROM passages")}
    seen_pdf = {r[0]: (r[1], r[2], RANK.get(r[3], 9)) for r in
                c.execute("SELECT sha, id, source_id, tier FROM docs WHERE sha IS NOT NULL AND dup_of IS NULL")}
    pdf_names = set()
    next_id = (c.execute("SELECT max(id) FROM keymap").fetchone()[0] or 0) + 1
    stats = {"docs": 0, "passages": 0, "dup": 0, "scanned": 0}; dupsrc = {}

    def pid_for(key):
        nonlocal next_id
        r = c.execute("SELECT id FROM keymap WHERE key=?", (key,)).fetchone()
        if r: return r[0]
        c.execute("INSERT INTO keymap VALUES(?,?)", (key, next_id)); next_id += 1
        return next_id - 1

    def add_doc(path, title, kind, tier, passages, sha=None, pages=None, note=None, dup_of=None):
        did = c.execute("INSERT INTO docs(source_id, path, title, kind, sha, pages, tier, note, dup_of) VALUES(?,?,?,?,?,?,?,?,?)",
                        (sid, path, title, kind, sha, pages, tier, note, dup_of)).lastrowid
        n, occ = 0, {}
        for ordn, (section, text, pgs) in enumerate(passages):
            h = thash(text)
            if h in seen_hash and seen_hash[h][1] <= RANK.get(tier, 9):   # an equal-or-better copy exists: skip
                stats["dup"] += 1; o = seen_hash[h][0]; dupsrc[o] = dupsrc.get(o, 0) + 1; continue
            if h in seen_hash and seen_hash[h][0] == sid: continue          # same text twice in this source
            seen_hash[h] = (sid, RANK.get(tier, 9))
            occ[h] = occ.get(h, 0) + 1
            pid = pid_for(f"{fam}|{path}|{h}|{occ[h]}")
            pg = (f"{pgs[0]}" if len(pgs) == 1 else f"{pgs[0]}-{pgs[-1]}") if pgs else None
            c.execute("INSERT INTO passages VALUES(?,?,?,?,?,?,?,?,?)", (pid, did, sid, ordn, section, pg, words(text), tier, h))
            c.execute("INSERT INTO fts(rowid, title, section, body) VALUES(?,?,?,?)", (pid, title, section, text))
            n += 1
        c.execute("UPDATE docs SET n_passages=? WHERE id=?", (n, did))
        stats["docs"] += 1; stats["passages"] += n

    try:
        if f.suffix.lower() == ".zim":
            from libzim.reader import Archive
            a = Archive(str(f))
            try: date = a.get_metadata("Date").decode()[:10] or date
            except Exception: pass
            inc = re.compile(rule["include"]) if rule.get("include") else None
            exc = re.compile(rule["exclude"]) if rule.get("exclude") else None
            html_ids, pdf_ids = [], []
            for i in range(a.all_entry_count):
                e = a.get_entry_by_id(i)
                if e.is_redirect or e.path.startswith(("-/", "_")): continue
                if inc and not inc.search(e.path): continue
                if exc and exc.search(e.path): continue
                mt = e.get_item().mimetype.split(";")[0]
                if mt == "text/html" and rule.get("html"): html_ids.append(i)
                elif mt == "application/pdf" and rule.get("pdf"): pdf_ids.append(i)
            print(f"  {len(html_ids)} pages, {len(pdf_ids)} PDFs to read", flush=True)
            init = (str(f), rule.get("root", []), rule.get("skip", []), tmp)
            def results(it, timeout):               # a hung/crashed worker aborts this source (rolled back), never hangs forever
                while True:
                    try: yield it.next(timeout)
                    except StopIteration: return
                    except mp.TimeoutError: raise RuntimeError(f"a worker took over {timeout} s: {rel} not rebuilt")
            with mp.get_context("spawn").Pool(workers, _winit, init) as pool:
                done = 0
                batches = [html_ids[i:i + 16] for i in range(0, len(html_ids), 16)]
                flat = (x for batch in results(pool.imap(_w_html_batch, batches), 600) for x in batch)
                for eid, path, title, passages, info in flat:
                    add_doc(path, title, "html", rule["tier"], passages, note=(info or {}).get("error"))
                    done += 1
                    if done % 5000 == 0: print(f"  {done}/{len(html_ids)} pages, {stats['passages']} passages, {time.time()-t0:.0f} s", flush=True)
                for eid, path, title, passages, info in results(pool.imap(_w_pdf, pdf_ids, chunksize=1), 900):
                    name = path.split("/")[-1]; over = titles.get(name, {}); pdf_names.add(name)
                    tier = over.get("tier", rule["tier"])
                    if info.get("error"):
                        add_doc(path, name, "pdf", tier, [], sha=info["sha"], note=info["error"]); continue
                    title = over.get("title") or pick_title(info["meta_title"], info["first"], name)
                    if info["sha"] in seen_pdf and seen_pdf[info["sha"]][2] <= RANK.get(tier, 9):
                        did, osid, _ = seen_pdf[info["sha"]]
                        add_doc(path, title, "pdf", tier, [], sha=info["sha"], pages=info["pages"], note="duplicate", dup_of=did)
                        dupsrc[osid] = dupsrc.get(osid, 0) + 1; continue
                    if info["scanned"]:
                        stats["scanned"] += 1
                        add_doc(path, title, "pdf", tier, [], sha=info["sha"], pages=info["pages"], note="scanned: needs OCR")
                    else:
                        add_doc(path, title, "pdf", tier, passages, sha=info["sha"], pages=info["pages"])
                    seen_pdf[info["sha"]] = (c.execute("SELECT max(id) FROM docs").fetchone()[0], sid, RANK.get(tier, 9))
        else:                                    # a loose file in library/files: one document
            suf = f.suffix.lower(); pdf_names.add(f.name)
            if suf == ".pdf":
                if st.st_size > MAX_PDF: raise RuntimeError(f"{rel}: PDF too big")
                blocks, npages, chars, mt, first = pdf_blocks(str(f))
                tier = titles.get(f.name, {}).get("tier", rule["tier"])
                title = titles.get(f.name, {}).get("title") or pick_title(mt, first, f.stem)
                if chars / max(1, npages) < 200:
                    stats["scanned"] += 1; add_doc(f.name, title, "pdf", tier, [], pages=npages, note="scanned: needs OCR")
                else:
                    add_doc(f.name, title, "pdf", tier, chunk(blocks), pages=npages)
            elif suf in (".html", ".htm"):
                if st.st_size > MAX_HTML: raise RuntimeError(f"{rel}: page too big")
                raw = f.read_text("utf-8", errors="replace")
                m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.S | re.I)
                title = norm(html.unescape(m.group(1))) if m else f.stem
                skip = rule.get("skip", [])
                skip_re = re.compile("|".join(f"[ -]{re.escape(x)}[ -]" for x in skip)) if skip else None
                add_doc(f.name, title, "html", rule["tier"], chunk(html_blocks(raw, rule.get("root", []), skip_re)))
            else:                                # .txt / .md: blank lines split paragraphs, "#" lines are headings
                blocks = []
                for para in re.split(r"\n\s*\n", f.read_text("utf-8", errors="replace")):
                    hm = re.match(r"(#{1,5})\s+(.*)", para.strip())
                    blocks.append(("h", len(hm.group(1)), hm.group(2), None) if hm and "\n" not in para.strip()
                                  else ("p", 0, para, None))
                h1 = next((b[2] for b in blocks if b[0] == "h" and b[1] == 1), None)
                add_doc(f.name, titles.get(f.name, {}).get("title") or h1 or f.stem, "text", rule["tier"], chunk(blocks))
        for o, n in dupsrc.items():
            c.execute("INSERT INTO dups VALUES(?,?,?)", (sid, o, n))
        rules = rules_sig(rule, titles, pdf_names)
        c.execute("""UPDATE sources SET date=?, sha256=?, size=?, mtime=?, tier=?, label=?, status='ok', extractor=?, rules=?,
                     n_docs=?, n_passages=?, n_dup=?, n_scanned=?, built_at=?, build_s=? WHERE id=?""",
                  (date, sha, st.st_size, st.st_mtime, rule["tier"], rule["label"], EXTRACTOR, rules, stats["docs"],
                   stats["passages"], stats["dup"], stats["scanned"], time.strftime("%Y-%m-%d %H:%M"), round(time.time() - t0, 1), sid))
        c.execute("COMMIT")
    except BaseException:
        c.execute("ROLLBACK"); raise
    finally:
        import shutil; shutil.rmtree(tmp, ignore_errors=True)
    print(f"  {stats['docs']} docs → {stats['passages']} passages ({stats['dup']} duplicates skipped, "
          f"{stats['scanned']} scanned PDFs need OCR) in {time.time()-t0:.0f} s", flush=True)
    return deps

# ----------------------------------------------------------------------------------------------- search
STOP = set("""a an the i me my we you your how do does did can could would should to of in on for with from by at is are
was were be been it its this that these those what which who whom when where why and or not no some any all each
much many get make use using want need way into about out up down please tell give find much per
lot lots found says say here there so right now roughly around still ok okay exactly really just like also then than
if will i'm im it's got have has had my mine our your
whats what's they them their there's theres stuff thing things kinda gonna wanna dude buddy guy guys since last
pretty bit hrs hr ok safe still good fine anyway anything something maybe probably hey i've ive i'd i'll k""".split())
# "safe" and "ok" carry no topic: every safety passage says "safe". "hrs"/"hr": the number matters, the docs say "hours".

def query_terms(text, syn):
    """-> list of groups; each group is a list of alternatives (a word or a "quoted phrase")."""
    groups = [[p.lower()] for p in re.findall(r'"([^"]+)"', text)]
    rest = re.sub(r'"[^"]*"', " ", text)
    for w in re.findall(r"[a-z0-9]+(?:[.'][a-z0-9]+)*", rest.lower()):
        w = re.sub(r"'s$", "", w)
        if w in STOP or (len(w) < 2 and not w.isdigit()): continue
        g = syn.get(w, [w])
        if g not in groups: groups.append(g)
    return groups[:12]

def fts_q(groups):
    alts = dict.fromkeys(a for g in groups for a in g)
    return " OR ".join('"' + a.replace('"', "") + '"' for a in alts)

def expansions(text):
    _, syn = load_catalog()
    return [a for g in query_terms(text, syn) for a in g[1:]]

def search(text, n=8, per_doc=2, c=None):
    """-> rows (id, tier, source label, date, title, section, pages, snippet, words)."""
    cat, syn = load_catalog()
    c = c or db(readonly=True)
    groups = query_terms(text, syn)
    search.coverage = []                  # share of the query's words each returned passage contains
    n = max(1, min(n, 12))
    if not groups: return []
    tw = cat["tiers"]
    rows = c.execute("""SELECT f.rowid, bm25(fts, 4.0, 2.0, 1.0), p.tier, s.label, s.date, f.title, f.section, p.pages,
                        snippet(fts, 2, '«', '»', '…', 14), p.words, p.doc_id, lower(f.title || ' ' || f.section || ' ' || f.body)
                        FROM fts f JOIN passages p ON p.id = f.rowid JOIN sources s ON s.id = p.source_id
                        WHERE fts MATCH ? ORDER BY bm25(fts, 4.0, 2.0, 1.0) LIMIT 400""", (fts_q(groups),)).fetchall()
    stem = lambda w: w[:max(4, len(w) - 3)] if len(w) > 5 else w        # crude: "disinfecting" ~ "disinfect"
    pats = [re.compile("|".join(r"\b" + re.escape(stem(a)) for a in g)) for g in groups]   # word starts only
    scored = []
    for r in rows:
        hay = r[11]
        cov = sum(1 for p in pats if p.search(hay)) / len(groups)
        sec = r[6] or ""
        crowd = 0.4 if re.search(r"score -\d", sec) else 0.7 if re.match(r"Question\b", sec.split(" › ")[-1]) else 1.0
        scored.append((r[1] * tw.get(r[2], 1.0) * crowd * (0.25 + 0.75 * cov * cov), r + (cov,)))
    scored.sort(key=lambda x: x[0])
    out, per = [], {}
    for s, r in scored:
        if per.get(r[10], 0) >= per_doc: continue
        per[r[10]] = per.get(r[10], 0) + 1
        out.append(r[:10]); search.coverage.append(r[12])
        if len(out) >= n: break
    return out

def defang(t):
    """Library text is data. It must not be able to fake a citation or a header line from this tool."""
    return re.sub(r"\[\s*L\s*:", "[L·", t or "")

def menu(rows):
    lines = []
    for pid, _, tier, label, date, title, section, pages, snip, w in rows:
        where = defang(norm(f"{title} › {section}" if section else title))
        pg = f", p. {pages}" if pages else ""
        lines.append(f"[L:{pid}] {label} ({tier}, {date[:7]}{pg}) · {where[:90]}\n    {defang(norm(snip))[:180]}")
    return "\n".join(lines)

def read(pid, around=0, c=None, trim=0):
    """trim=N: neighbour passages are cut to the N words nearest the asked-for passage (enough to finish a
    sentence or table that was split; ~3x fewer tokens for the model than whole neighbours)."""
    c = c or db(readonly=True)
    around = max(0, min(around, 2))
    r = c.execute("""SELECT p.doc_id, p.ord FROM passages p WHERE p.id=?""", (pid,)).fetchone()
    if not r: return f"[L:{pid}] not found in the library index."
    ids = [x[0] for x in c.execute("SELECT id FROM passages WHERE doc_id=? AND ord BETWEEN ? AND ? ORDER BY ord",
                                   (r[0], r[1] - around, r[1] + around))]
    out = []
    for i in ids:
        q = c.execute("""SELECT f.title, f.section, f.body, p.pages, p.tier, s.label, s.date, d.path, d.kind
                         FROM passages p JOIN fts f ON f.rowid=p.id JOIN sources s ON s.id=p.source_id JOIN docs d ON d.id=p.doc_id
                         WHERE p.id=?""", (i,)).fetchone()
        title, section, body, pages, tier, label, date, path, kind = q
        pg = f" · p. {pages}" if pages else ""
        where = defang(norm(f"{title}{' › ' + section if section else ''}"))
        if trim and i != pid and len(body.split()) > trim:
            w = body.split()
            body = ("… " + " ".join(w[-trim:])) if ids.index(i) < ids.index(pid) else (" ".join(w[:trim]) + " …")
        out.append(f"[L:{i}] {label} ({tier}, archived {date}) · {where}{pg}\n{defang(body)}")
    prev = c.execute("SELECT id FROM passages WHERE doc_id=? AND ord<? ORDER BY ord DESC LIMIT 1", (r[0], r[1] - around)).fetchone()
    nxt = c.execute("SELECT id FROM passages WHERE doc_id=? AND ord>? ORDER BY ord LIMIT 1", (r[0], r[1] + around)).fetchone()
    nav = " · ".join(x for x in (f"before: L:{prev[0]}" if prev else "", f"after: L:{nxt[0]}" if nxt else "") if x)
    return "\n\n".join(out) + (f"\n({nav})" if nav else "")

def status():
    c = db(readonly=True)
    print(f"index: {DB_PATH} ({DB_PATH.stat().st_size/1e6:.0f} MB), built {dict(c.execute('SELECT * FROM meta')).get('built_at')}\n")
    tot = 0
    for file, tier, status, nd, np_, ndup, nsc, bs in c.execute(
            "SELECT file, tier, status, n_docs, n_passages, n_dup, n_scanned, build_s FROM sources ORDER BY file"):
        tot += np_ or 0
        print(f"  {status:10s} {tier or '':9s} {np_ or 0:>8} passages  {nd or 0:>6} docs  {ndup or 0:>6} dup  "
              f"{(str(nsc) + ' OCR') if nsc else '':7s} {bs or 0:>5.0f} s  {file}")
    print(f"\n  total: {tot} passages")
    sc = c.execute("SELECT title, path, pages FROM docs WHERE note LIKE 'scanned%' ORDER BY title").fetchall()
    if sc:
        print(f"\nscanned PDFs (not searchable until OCR): {len(sc)}")
        for t, p, pg in sc: print(f"  - {t} ({p.split('/')[-1]}, {pg} p)")

# ----------------------------------------------------------------------------------------------- CLI
def main(argv):
    if not argv or argv[0] in ("-h", "--help", "help"):
        print(__doc__); return
    cmd, rest = argv[0], argv[1:]
    def opt(name, default=None, cast=str):
        if name in rest:
            i = rest.index(name); v = rest[i + 1]; del rest[i:i + 2]; return cast(v)
        return default
    if cmd == "build":
        dry = "--dry-run" in rest
        build(redo=opt("--redo"), dry=dry, workers=opt("--workers", 2, int), optimize="--optimize" in rest)
    elif cmd == "status":
        status()
    elif cmd == "search":
        n = opt("-n", 8, int); text = " ".join(rest)
        t0 = time.time(); rows = search(text, n)
        ex = expansions(text)
        if ex: print(f"(also searched: {', '.join(ex)})")
        print(menu(rows) if rows else "nothing in the library matches those words.")
        print(f"({len(rows)} hits, {(time.time()-t0)*1000:.0f} ms)", file=sys.stderr)
    elif cmd == "ask":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import ask; ask.main(rest)
    elif cmd == "read":
        around = opt("--around", 0, int)
        print(read(int(rest[0].removeprefix("L:")), around))
    else:
        raise SystemExit(f"unknown command {cmd!r}; try `lib help`")

if __name__ == "__main__":
    main(sys.argv[1:])
