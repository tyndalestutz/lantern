"""Inventory the ZIM archives in ~/ai/library/zim: what's really inside each one (read-only).

usage: ~/ai/.venv/bin/python -I ~/ai/lib/inventory.py [--samples N] > report.md
For each archive: metadata, entry counts, content types (HTML / PDF / images / other), sample titles,
and an estimate of how much plain text it holds (from a random sample of HTML articles).
"""
import random, re, sys, time
from html.parser import HTMLParser
from pathlib import Path
from libzim.reader import Archive

ZIM_DIR = Path.home() / "ai" / "library" / "zim"
SAMPLES = int(sys.argv[sys.argv.index("--samples") + 1]) if "--samples" in sys.argv else 150
random.seed(7)

class Text(HTMLParser):
    SKIP = {"script", "style", "nav", "footer", "header", "noscript"}
    def __init__(self):
        super().__init__(); self.out, self.skip, self.heads = [], 0, 0
    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP: self.skip += 1
        if tag in ("h2", "h3"): self.heads += 1
    def handle_endtag(self, tag):
        if tag in self.SKIP and self.skip: self.skip -= 1
    def handle_data(self, d):
        if not self.skip: self.out.append(d)

def text_of(html):
    p = Text(); p.feed(html)
    return re.sub(r"\s+", " ", " ".join(p.out)).strip(), p.heads

def meta(a, k):
    try: return a.get_metadata(k).decode(errors="replace")
    except Exception: return ""

def human(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024: return f"{n:.0f} {u}"
        n /= 1024
    return f"{n:.1f} TB"

print(f"# Library wave 1 inventory ({time.strftime('%Y-%m-%d')})\n")
totals = {"articles": 0, "text": 0}
for z in sorted(ZIM_DIR.glob("*.zim")):
    t0 = time.time()
    a = Archive(str(z))
    kinds, html_ids, pdfs = {}, [], []
    for i in range(a.all_entry_count):
        e = a.get_entry_by_id(i)
        if e.is_redirect: continue
        it = e.get_item(); mt = it.mimetype.split(";")[0]
        k = ("html" if mt == "text/html" else "pdf" if mt == "application/pdf" else
             "image" if mt.startswith("image/") else "css/js" if mt in ("text/css", "application/javascript", "text/javascript")
             else mt)
        kinds[k] = kinds.get(k, 0) + 1
        if k == "html" and not e.path.startswith(("-/", "_")): html_ids.append(i)
        if k == "pdf": pdfs.append((e.path, it.size))
    sample = random.sample(html_ids, min(SAMPLES, len(html_ids)))
    lens, heads, titles = [], [], []
    for i in sample:
        e = a.get_entry_by_id(i)
        txt, h = text_of(bytes(e.get_item().content).decode("utf-8", errors="replace"))
        lens.append(len(txt)); heads.append(h); titles.append(e.title)
    avg = sum(lens) / len(lens) if lens else 0
    est = avg * len(html_ids)
    totals["articles"] += len(html_ids); totals["text"] += est
    tiny = sum(1 for l in lens if l < 300)
    print(f"## {z.name}  ({human(z.stat().st_size)})")
    print(f"- title: {meta(a, 'Title')} | creator: {meta(a, 'Creator')} | publisher: {meta(a, 'Publisher')} | date: {meta(a, 'Date')}")
    print(f"- description: {meta(a, 'Description')[:200]}")
    print(f"- entries by type: " + ", ".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda x: -x[1])[:7]))
    print(f"- HTML articles: {len(html_ids)}; sampled {len(lens)}: avg text {avg:.0f} chars, "
          f"avg h2/h3 headings {sum(heads)/max(1,len(heads)):.1f}, under 300 chars: {tiny}/{len(lens)}")
    print(f"- estimated plain text: {human(est)} (~{est/4/1e6:.1f}M tokens)")
    if pdfs:
        print(f"- PDFs inside: {len(pdfs)}, {human(sum(s for _, s in pdfs))}; e.g. " +
              "; ".join(p.split('/')[-1][:60] for p, _ in pdfs[:6]))
    print(f"- sample titles: " + " · ".join(t[:60] for t in titles[:12]))
    print(f"- scanned in {time.time() - t0:.0f} s\n")
print(f"**Total: {totals['articles']} HTML articles, ~{human(totals['text'])} plain text "
      f"(~{totals['text']/4/1e6:.0f}M tokens).**")
