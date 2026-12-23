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
