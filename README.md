# Local offline AI (safety backup)

Air-gapped local LLM stack: llama.cpp server in a no-network sandbox (`airgap/`), a terminal chat UI (`bin/llama`), a sandboxed Python calculator the model can call (`hands/`), a tldr-based "pocket book" retrieval prototype (`pocketbook/`), and graded truth tests (`tests/`).

Not included, by design: model weights, downloaded libraries, the llama.cpp build (commit 0da2b84), virtualenvs, chat transcripts (`scratch/`), and any keys. The installers generate the API key on the machine.

See `NOTES.md` (short summary) and `LEDGER.md` (full decision log).
