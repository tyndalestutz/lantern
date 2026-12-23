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
