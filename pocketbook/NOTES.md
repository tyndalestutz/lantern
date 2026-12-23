# Pocket book: study notes (mini librarian)

Pipeline: FTS5 search over tldr (31k examples) + custom → 4B picks a numbered example (JSON-forced, temp 0) → code verifies (cmd match, flags exist on page) → fallback to the book's original.

## Regression sheet (18 q: 16 commands, 2 off-topic), 2026-12-15
| mode | score | notes |
|---|---|---|
| plain search, 8 candidates | 10/18 | most misses are retrieval (tar, du, chmod never surfaced); vocabulary mismatch (ports vs sockets) |
| -x (model suggests cmds+keywords), 8 cands | 16/18 | big recall gain; ~17 s/q |
| -x union of 3 searches, 10 cands | 15/18 | better coverage, but more candidates confused the 4B (chmod→none, top→dstat) |
Constant: off-topic → "not in my book" 2/2; verifier caught the model twice (fell back to the book's text).

## Lessons for the big librarian
1. Retrieval quality dominates. Measure search recall and choice accuracy separately.
2. Query expansion (the model rewrites the question into the book's vocabulary) is the single biggest win.
3. There's a candidate-count tradeoff: more recall but harder choosing. A small model wants few, clean candidates; a 35B can take more.
4. Abstention + deterministic verification give honest failures ("not in my book"), not confident nonsense.
Next ideas: rerank candidates before the 4B sees them; boost common commands; synonym table; compare with the 35B as the chooser.
