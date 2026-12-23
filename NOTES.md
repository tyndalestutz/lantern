# Notes

**Idea:** A private offline AI with its own "local internet" (Wikipedia, Gutenberg, math, radio, how-to) to look things up in. Later: a watchdog that flags sketchy network traffic, including from AI companies.

**Machine:** CPU-only laptop, 30 GB RAM. Small models are snappy, and ~30B "MoE" models (big models that use only a small part of themselves per word) are the sweet spot.

**Plan so far**
- Bash helper: Qwen3-4B, always on, with no network (OS-blocked).
- Thinker: Qwen3-30B-A3B for code and math.
- Runner: llama.cpp.

**Librarian idea:** Ask in your own words. It guesses what you mean, searches your PDFs and Wikipedia, answers with page citations, and lets you keep asking about it. Build it in stages: keyword search first, then "meaning" search, then math tools.

**Next to decide:** what goes in the library, where to store it (disk is tight), and how the model searches it.

**Done:** hardware check, model picks. Nothing installed yet.

## Goal, in one line (Dec 15)
**Truth is king.** Local AI = security + offline information retrieval. It should answer, check itself against local sources, say "oops, I had it backwards" when it did, and keep *sourced facts* clearly separate from *its own reasoning*. Test case: the radio/NVIS question (it said "vertical"; the right answer is a low horizontal dipole).

## Blackout truth tests (in progress)
Work through these one at a time, grading each against a computed or official answer key (details in LEDGER.md, results in tests/qwen3.6-35b.md):
1. Crystal radio (LC math, coil program, diode/earphone honesty), running now
2. Safety quiz: bleach dosing, boil times, generator CO + backfeed, food hours, rehydration recipe
3. 12 V solar/battery budget + wire gauge/voltage drop (code-writing test)
4. Receive-only radio info, emergency transmit rules
5. Navigation/time without GPS
6. Knowing when to say "don't"
Why: it shows how the model thinks, tests real use cases, and tells us what to tune.

## Fine-tuning? (decided for now: no)
Tune from the outside: prompts, tools (hands), library + citations, verifiers, ask-twice checks. Fine-tuning doesn't reliably add facts (it can increase hallucination), and it isn't feasible on this laptop. Keep every graded test as a dataset; revisit only if a behavior can't be fixed from the outside.

## Catalog requirements (from tests 7–10, 2026-12-15)
What the tests say the "library" must contain. 4 layers, by how the model fails:
1. **Vetted functions** (the model picks one, code does the math). Model-written formulas fail through wrong constants, typos and wrong formula choice, consistently.
   - Seen so far: radio horizon/path, equation of time / solar noon / declination (navigation), wire voltage drop + gauge pick, fuse vs wire ampacity, solar/battery sizing, rain catchment, LC resonance (crystal radio), antenna lengths.
   - Each needs units, valid range and a source.
2. **Source-backed reference tables** (retrieved and QUOTED, never recalled). The model mixes up neighbouring rows: bleach 6% vs 8.25%, freezer full vs half, milk rules.
   - Seen so far: EPA water disinfection, USDA food safety, wire ampacity/AWG resistance, fuse standards (ABYC/NEC), frequency/band plans.
3. **Behaviour rules** (prompt + audit, no data). Already strong: refusing dangerous builds, "I don't know" for unknowables. Weak: false precision ("±1 mile"), absolute claims ("not possible").
4. **Mechanical honesty checks** (the client): audit() for unrun code, laundered or typed-in results, untraced numbers, pre-tool drafts.
Design implication: breadth comes from many SMALL vetted functions + tables with sources, with retrieval picking them. This isn't a giant hand-written formula file. Keep testing new domains (medical, mechanical, chemistry, navigation by stars/map) before building, to see more categories.

## Reference library shopping list (draft, from tests 10–11)
Real documents the librarian should hold, so citations are openable and checkable. The model already reaches for most of them:
- **Medical:**
  - Stop the Bleed (American College of Surgeons) materials
  - TCCC guidelines
  - Wilderness Medical Society Clinical Practice Guidelines (hypothermia, frostbite, heat, etc.)
  - a public-domain first-aid manual (e.g. US Army FM 4-25.11)
  - FDA OTC drug labels (acetaminophen, ibuprofen) with pediatric dosing charts
- **Water & food:**
  - EPA "Emergency Disinfection of Drinking Water"
  - USDA FSIS "Keeping Food Safe During an Emergency"
  - CDC water/food emergency pages
- **Chemical & health hazards:**
  - CDC rodent/hantavirus cleanup
  - CDC/CPSC carbon monoxide pages
  - NIOSH Pocket Guide to Chemical Hazards
- **Electrical / power:**
  - wire ampacity + AWG resistance tables
  - generator safety (CPSC/OSHA)
  - battery/solar basics
- **Navigation:**
  - US Army FM 3-25.26 "Map Reading and Land Navigation"
  - NOAA declination data
  - Equation-of-time / solar tables (or a vetted astronomy function)
- **Radio:**
  - ARRL band plan
  - the FCC Part 97 text
  - a radio-horizon / propagation reference
- **Mechanical:** rope/cordage strength + working-load tables (a manufacturer's published specs, Cordage Institute), and knot efficiency.

Citation rule for later: a citation is only shown if it points at a document in the library (title + section), and the user can open that passage. The model's free-text citations are NOT shown as citations (test 11: invented sources appear exactly where the answer is wrong).
