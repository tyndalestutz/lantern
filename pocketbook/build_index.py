#!/usr/bin/env python3
"""Build the pocket-book index (SQLite FTS5) from tldr pages + our own entries.

usage: python3 -I build_index.py   -> writes book.db next to this file
"""
import pathlib, re, sqlite3

HERE = pathlib.Path(__file__).resolve().parent
TLDR = HERE.parent / "library" / "tldr-v2.3" / "pages"
SOURCES = [("tldr/linux", TLDR / "linux"), ("tldr/common", TLDR / "common"), ("custom", HERE / "custom")]

def parse(path):
    """tldr markdown -> (command, summary, [(description, example), ...])"""
    text = path.read_text(encoding="utf-8")
    cmd = re.search(r"^# (.+)$", text, re.M).group(1).strip()
    summary = " ".join(l[2:].strip() for l in text.splitlines()
                       if l.startswith("> ") and not l.startswith("> More information"))
    ex = re.findall(r"^- (.+?)\n\n`(.+)`$", text, re.M)
    return cmd, summary, ex

def plain(s):  # "[c]reate a g[z]ipped" -> "create a gzipped" for search
    return re.sub(r"\[(\w+)\]", r"\1", s)

db_path = HERE / "book.db"
db_path.unlink(missing_ok=True)
db = sqlite3.connect(db_path)
db.executescript("""
CREATE TABLE entries(id INTEGER PRIMARY KEY, source TEXT, cmd TEXT, summary TEXT, descr TEXT, example TEXT);
CREATE VIRTUAL TABLE fts USING fts5(cmd, descr, summary, content='entries', content_rowid='id',
                                    tokenize='porter unicode61');
""")
seen, n = set(), 0
for label, folder in SOURCES:
    if not folder.is_dir():
        continue
    for page in sorted(folder.glob("*.md")):
        key = page.stem
        if key in seen:          # linux page wins over common page of the same name
            continue
        seen.add(key)
        cmd, summary, examples = parse(page)
        for descr, example in examples:
            db.execute("INSERT INTO entries(source,cmd,summary,descr,example) VALUES(?,?,?,?,?)",
                       (f"{label}/{key}", cmd, summary, plain(descr), example))
            n += 1
db.execute("INSERT INTO fts(rowid,cmd,descr,summary) SELECT id,cmd,descr,summary FROM entries")
db.commit()
print(f"{n} examples from {len(seen)} pages -> {db_path}")
