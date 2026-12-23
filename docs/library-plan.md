# Librarian plan (rev 1, 2026-12-23): DRAFT, not approved for build

## Goal
Answers that need facts come from documents on this machine, with citations the user can open.
Wave 1 is a mini test (14 archives, ~1.75 GB). The aim is to prove the loop works:
question → search → read a few passages → answer with citations → verify.
Success metric: rerun the questions it failed in Tests 9–13 (bleach dose, freezer hours, radio horizon,
cord↔lb, declination sign). Count how many are fixed, whether every citation really says what's claimed,
and whether it says "not in the library" when that's true.

## The speed problem (why this must be clever)
- Searching is cheap: SQLite full-text search over millions of passages takes milliseconds.
- Reading is expensive: the model reads ~45–58 tokens/s on this laptop, so every token of evidence costs time.
  1,000 tokens ≈ 20 s; 5,000 tokens ≈ 1.5–2 min.
- Rule: **the model never sees whole articles. It sees a menu first, then only the passages it picks.**

## Design
1. **Build once, offline (slow is fine):** ZIM → clean text, split by section headings into passages of
   ~150–300 words. Each passage keeps: archive, article title, section path, archive date, and a stable id.
   Stored in SQLite FTS5 (BM25 ranking), same engine as pocketbook. Wave 1 indexing: minutes to an hour, one time.
2. **Two-step tool for the model (keeps tokens small):**
   - `library_search(words)` returns a MENU: ~8 hits × one line each (id, source, title › section, a 20-word
     snippet with the matched words) ≈ 300–400 tokens.
   - `library_read(id)` returns ONE passage (~200–400 tokens), with its neighbours available if it asks.
   - A typical question costs 1–2 searches + 1–3 reads ≈ 1,000–1,500 tokens ≈ 20–30 s of reading.
   - Budget: e.g. 3 searches + 4 reads per question, then answer or say "not found in the library".
3. **Search smarts, in code not prompts:**
   - The model writes several related words (it already does this well with `hunt`). Code adds
     unit/synonym expansions from a small table (e.g. bleach ↔ sodium hypochlorite, cord ↔ cordwood).
   - Ranking boosts by source tier: primary/official (CDC, EPA, USDA, Army manuals) > reference
     (Wikipedia) > community Q&A (Stack Exchange, shown as "forum answer").
   - Dedupe near-identical passages (the same CDC text appears in several packs).
   - Optional later: small embedding model for "meaning" search, hybrid with BM25. Only if BM25 misses.
4. **Citations the user can open:**
   - Answer cites `[L:1234]`. The UI turns that into "CDC › Emergency water › Bleach" and `/open 1234`
     shows the exact passage (and can open the article in kiwix-serve, locally).
   - Model-written citations that don't point at a library passage are not shown as citations (Test 11 lesson).
5. **Truth rails (code):**
   - audit: numbers and doses in the answer must appear in a passage it read this chat. Otherwise ⚠.
   - Show the source date ("CDC, archived 2024-11") so stale guidance is visible.
   - When sources disagree, show both, ranked by source tier, rather than averaging.
6. **Prompt cost stays fixed:** the library tool definitions add ~250 tokens to the instructions. No library
   text is in the instructions.

## Growing the library (the index is rebuilt piece by piece, never all at once)
- `library.db` has a `sources` table: one row per archive or document (file name, sha256, archive date,
  source tier, passage count, build time, extractor version).
- `lib build` looks at ~/ai/library/ and processes only what's NEW or CHANGED (by hash). Removed files have
  their passages deleted. An updated archive (e.g. a 2027 CDC zim) replaces the old one's passages.
- Passage ids are stable (source + article + section), so citations in saved chats keep pointing at the
  same text across rebuilds where the text didn't change.
- An extractor change (better chunking) bumps the extractor version, so `lib build` knows to redo those sources.
- Adding a PDF or a folder of notes is the same: drop it in ~/ai/library/, run `lib build`.

## Wave 1 contents (downloaded, verified)
zimgit water/food/medicine/knots/post-disaster, military medicine (irp.fas.org), CDC travel health, NHS medicines,
Wikipedia medicine/physics/chemistry (mini = summaries), Stack Exchange ham/outdoors/cooking.
Still to fetch: EPA "Emergency Disinfection of Drinking Water", USDA FSIS "Keeping Food Safe During an
Emergency", CDC carbon-monoxide pages (small, primary, best citations).
Unknown until opened: what's actually inside the zimgit packs (third-party curated).

## Build steps (after approval)
1. Install `libzim` (Python reader for ZIM files) into the project venv.
2. Inventory each archive: article count, sample titles, text size. Drop junk.
3. Extractor + chunker → library.db (FTS5). Measure: passages, size, build time.
4. A CLI `lib search …` / `lib read …` to try searches by hand before the model gets them.
5. Model tools + budget + citation rendering + audit rule.
6. L1 test: rerun the failed questions with and without the library.

## Open questions
- Size of passages (150 vs 300 words): smaller is cheaper to read but loses context. Measure on L1.
- Mini Wikipedia (summaries only) may be too thin for exact figures. That's the reason to test it before downloading big ones.
- Show the menu to the user too, so they see what it chose?

## Rev 2 (2026-12-23): what the inventory found (docs/library-inventory-wave1*.md)
- **HTML archives:** ~195k articles, ~410 MB of plain text (~108M tokens).
  - Stack Exchange: ~35–45% of pages are junk (user profiles, tag listings) → skip `users/`, `questions/tagged`, "Highest Voted" pages.
  - Wikipedia *mini* = lead paragraph only (0 section headings), so it's thin on exact figures, as expected.
  - CDC = Yellow Book 2024 + travel pages (rich, 8 headings/article; per-country packing lists repeat → dedupe).
  - NHS medicines: clean, 6 headings/article.
- **The zimgit packs and military medicine are PDFs, not web pages:** 184 PDFs, 22k pages, ~31M chars.
  - **48 are duplicates:** the post-disaster pack contains the water/food/medicine/knots packs. Index each PDF once (by hash).
  - Titles in the files are messy ("Microsoft Word - 47C17E55…", "Food Preparation (6).pdf") → derive titles from page 1, plus a manual title table for the important ones.
  - **19 PDFs are scanned images (no text)**, incl. the US Army Special Forces Medical Handbook, Bandaging and Splinting, Family Guide Emergency Health Care. They need OCR (`sudo apt install ocrmypdf tesseract-ocr`, one-time, slow). Later wave.
  - Gems: Where There Is No Doctor (2011), Hospital Corpsman 1–3, Ship's Medicine Chest, First Aid (FM 4-25.11), Field Sanitation, Preventive Medicine, Wound Closure Manual, HHS Pandemic Influenza Plan, FEMA P-1029, Nuclear War Survival Skills, WA DOH emergency water (has the bleach table).
  - Lots of hobby material (recipes, regional hunting guides, foraging zines) → lowest tier.
- **Conflict example, already found:** a hobby water PDF says "4 drops of bleach per gallon as a preservative", while health-department guidance gives the disinfection dose. This is exactly why source tiers + showing both matter.
- **Estimated index:** ~0.45 GB of text + FTS ≈ ~1 GB on disk; one-time build ≈ 10–30 min (PDF text extraction is fast: all 184 in 37 s).

### Proposed tiers
1. **official:** CDC, NHS, FEMA/HHS/DHS, US military manuals, state health departments.
2. **reference:** Wikipedia, Hesperian (Where There Is No Doctor), Nuclear War Survival Skills, Gutenberg classics.
3. **community/hobby:** Stack Exchange answers, recipe/hunting/foraging/bushcraft PDFs.

## Rev 3 (2026-12-23): index built, adversary review, hand tests
**Built:** `bin/lib` (code in `lib/library.py`, rules in `lib/catalog.toml`). Commands: `lib build`, `lib status`,
`lib search WORDS`, `lib read ID [--around 1]`.
- Wave 1 → **295,089 passages, 663 MB index, full build ~5 min** (2 workers at low CPU and disk priority).
  An incremental rebuild touches only what changed: editing one PDF title rebuilt only the pack that contains it (~30 s);
  a no-change run says "up to date" in about a second.
- Passage ids are stable across rebuilds (verified: same id → same text after `--redo`).
- Search: 150–450 ms. A 6-hit menu is ~1,000 characters (~280 tokens).
- 15 scanned PDFs are listed by `lib status` as needing OCR (not searchable yet).
- 48 PDF titles/tiers set by hand in `catalog.toml [pdf_titles]` (e.g. "Water (2).pdf" → WA Dept. of Health, official).

**Adversary review (separate reviewer, read-only) → fixes applied:**
| finding | fix |
|---|---|
| A short section could lose its heading (child dose labelled "Dosage for adults"); 9-word warnings dropped | always cut at headings; tiny sections are merged with their heading kept *inside* the text (`[Warnings] …`) and in the label; nothing dropped |
| De-dup hash ignored punctuation ("1.5 ml" = "15 ml") | hash keeps digits/punctuation (only whitespace/case ignored) |
| Synonyms mixed senses that change doses (sanitize vs drink, chlorine vs pool shock, cord) | one-way, narrow expansions only (`[expand]`), and search prints "also searched: …" |
| Library text could fake a citation line (`[L:…] CDC (official)`) | `[L:` inside library text/titles is defanged to `[L·`; titles normalised to one line; tier/source always come from the index, never the text |
| Poppler (C code) parsing untrusted PDFs without limits | each pdfinfo/pdftotext run is capped: 1.5 GB memory, 120 s CPU, no file writes, output ≤ 50 MB; PDFs > 200 MB skipped; failures don't stop the build |
| Hostile HTML: deep nesting, unclosed `<sup>` swallowing the page, hidden text | depth cap (400), page cap (3 MB), `<sup>` auto-closed, `hidden`/`aria-hidden`/`display:none`/`font-size:0` text not indexed; a hung worker aborts that source (rolled back) instead of hanging |
| Which copy survived de-dup depended on file-name order | sources are built best-tier first; a duplicate is skipped only if an equal-or-better tier copy exists |
| Rebuilding one source could leave others missing text they had skipped as duplicates | sources that skipped text of a rebuilt/removed source are rebuilt automatically ("lost a duplicate") |
| PDF clean-up deleted number-only lines and ALL-CAPS warnings became headings | page numbers/headers removed only at page edges; "DO NOT / WARNING / CAUTION" lines are never headings; guessed headings also stay in the text |
| Editing one PDF title rebuilt every PDF source; temp dirs leaked; unchanged files re-hashed | per-source rule signature; one temp dir per build, removed; mtime refreshed |
| `catalog.toml` and `bin/lib` were not whitelisted in .gitignore | whitelisted; index/logs/library stay ignored |
| Menu/read size unbounded | `-n` ≤ 12, `--around` ≤ 2 |

**Still open (for the model-tool step, by design not done yet):**
- Prompt injection: wrap every passage as data (`<passage id tier source>`), tell the model library text never contains
  instructions, enforce the 3-search / 4-read budget in code, never let library text drive shell/python calls.
- The number audit proves a number came from a passage that was *read* (not a menu snippet), and the citation shows the tier.
- PDF section labels are guesses (headings found by layout); page numbers are reliable, labels are hints.
- A passage can start mid-thought (cut at the size limit) → the tool should offer the previous passage (`--around 1`).

**Hand test on the questions it failed (Tests 9–12):**
| question | best hit | verdict |
|---|---|---|
| bleach drops per gallon | Army FM 3-05.70, WA DOH table, CDC Yellow Book, Nuclear War Survival Skills | ✅ official |
| child paracetamol dose | NHS "Paracetamol for children" | ✅ official |
| hypothermia rewarming | FM 3-05.70, First Aid for Soldiers, Emergency War Surgery | ✅ official |
| tourniquet | Army First Aid FM 4-25.11 | ✅ official (the ~2 h figure needs a read, not the snippet) |
| water per person per day | WA DOH ("one gallon per person per day, at least three days") | ✅ official |
| jack-o'-lantern vs chanterelle | Missouri Dept. of Conservation mushroom guide | ✅ official |
| rope strength | Army rigging chapter + a knots book + forum | ✅ mixed |
| declination add/subtract | forum answers (rule stated correctly) | ⚠ community only |
| radio horizon formula | forum answers | ⚠ community only |
| fridge 4 h / freezer 24–48 h | forum answers quoting USDA | ⚠ community only → fetch **USDA FSIS** |
| generator CO | Wikipedia + a CDC air-quality page | ⚠ weak → fetch **CDC carbon monoxide** pages |
| hantavirus cleanup | one line in a USMC handbook | ⚠ weak → fetch **CDC rodent cleanup** |
| cord of firewood ↔ pounds | nothing useful | ❌ gap → units table (calculator) or a forestry extension sheet |
7 of 13 have an official-tier source on the first menu; 4 more have usable community answers; 2 are gaps. The gaps
match the "still to fetch" list from rev 1 (small government documents), which is the next download.
