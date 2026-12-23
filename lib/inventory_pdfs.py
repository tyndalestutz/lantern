"""Inventory the PDFs stored INSIDE the ZIM archives (the zimgit packs and military medicine are mostly PDFs).

usage: ~/ai/.venv/bin/python -I ~/ai/lib/inventory_pdfs.py WORKDIR > report.md
For each PDF: real title (metadata, else first text line), pages, text per page (scanned PDFs have ~none,
so they'd need OCR), and the first words. Uses poppler's pdfinfo/pdftotext. Read-only toward the archives.
"""
import re, subprocess, sys, time
from pathlib import Path
from libzim.reader import Archive

ZIM_DIR = Path.home() / "ai" / "library" / "zim"
work = Path(sys.argv[1]); work.mkdir(parents=True, exist_ok=True)

def run(*a):
    return subprocess.run(a, capture_output=True, text=True, errors="replace", timeout=120).stdout

print(f"# PDFs inside the wave 1 archives ({time.strftime('%Y-%m-%d')})\n")
grand = {"pdfs": 0, "pages": 0, "chars": 0, "scanned": 0}
for z in sorted(ZIM_DIR.glob("*.zim")):
    a = Archive(str(z)); rows = []
    for i in range(a.all_entry_count):
        e = a.get_entry_by_id(i)
        if e.is_redirect: continue
        it = e.get_item()
        if not it.mimetype.startswith("application/pdf"): continue
        f = work / "x.pdf"; f.write_bytes(bytes(it.content))
        info = run("pdfinfo", str(f))
        pages = int(re.search(r"Pages:\s+(\d+)", info).group(1)) if re.search(r"Pages:\s+(\d+)", info) else 0
        mtitle = (re.search(r"Title:\s+(.*)", info) or [None, ""])[1].strip()
        text = run("pdftotext", "-layout", str(f), "-")
        chars = len(re.sub(r"\s+", "", text))
        first = re.sub(r"\s+", " ", text[:3000]).strip()
        lines = [l.strip() for l in text.splitlines() if len(l.strip()) > 8][:3]
        per_page = chars / max(1, pages)
        scanned = per_page < 200
        rows.append((e.path.split("/")[-1], mtitle, lines, pages, per_page, scanned, it.size, first[:160]))
        grand["pdfs"] += 1; grand["pages"] += pages; grand["chars"] += chars; grand["scanned"] += scanned
    if not rows: continue
    print(f"## {z.name}: {len(rows)} PDFs")
    for name, mt, lines, pages, pp, sc, size, first in rows:
        guess = mt if mt and not re.match(r"(?i)^(untitled|microsoft word|document\d*|\s*)$", mt) else (lines[0] if lines else "?")
        print(f"- `{name}` · **{guess[:90]}** · {pages} p · {size/1e6:.1f} MB · "
              f"{'SCANNED (no text layer: needs OCR)' if sc else f'{pp:.0f} chars/page'}")
    print()
print(f"**Total: {grand['pdfs']} PDFs, {grand['pages']} pages, ~{grand['chars']/1e6:.0f}M chars of text "
      f"(~{grand['chars']/4/1e6:.0f}M tokens); {grand['scanned']} look scanned (need OCR).**")
