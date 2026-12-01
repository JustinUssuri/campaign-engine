# Architecture

`campaign-engine` separates **narrative prose** (handled by your LLM host) from **deterministic world state** (enforced by Python + JSON Schema + an append-only event log).

## Two-Phase Turn Commit

1. **Phase A (`turn open` / `turn do`)**:
   - Every prompt opens or updates a per-session draft under `.session/`.
   - Commands like `advance`, `move`, `pay`, `buy`, `check`, `fight ...`, `new-item`, and `schedule` run against a simulated state in memory so the AI sees exact dice results, remaining gold, spell slots, and travel durations *before* writing prose.
2. **Phase B (`turn commit`)**:
   - Accepts a YAML front-matter payload (`title`, `ruling`, `do`, `facts`, `checks`, etc.) plus `---` and the player-facing `narration`.
   - Replays all `do:` operations inside a file lock (`.campaign.lock`), checks invariants and speaker gates, validates against JSON Schemas (`src/campaign_engine/schemas/`), appends an event record to `sessions/log/E####-E####.jsonl`, updates `state.yaml` atomically, and commits to git if the campaign directory is a git repo.

## Knowledge Boundaries & Epistemic Tracking

- **On-scene vs Off-scene (`NPC judgment (Name):` vs `~Name`)**: The engine tracks who spoke or heard each exchange. `recall <name>` separates what an NPC actually witnessed or was told from hidden `gm/` notes or `secrets`.
- **Errata without rewriting history**: Past log events are immutable; factual mistakes caught later are attached as structured errata rather than silently edited.

## Package Layout

- `src/campaign_engine/cli.py`, `turn.py`, `combat.py`, `items.py`, `ledger.py`, `schedule.py`: Core deterministic state machine.
- `src/campaign_engine/doctor.py`, `serve.py`, `init_cmd.py`: Zero-friction onboarding, diagnostics, and local HTTP companion UI.
- `src/campaign_engine/host_hooks.py`: Thin adapter for Claude Code (`UserPromptSubmit`/`Stop`) and Antigravity hooks.
- `templates/hosts/`, `templates/hosts-en/`: Host rules and `.claude`/`.agents`/`.codex` configurations.
- `examples/copper-cup/`, `examples/copper-cup-en/`, `templates/blank/`, `templates/blank-en/`: Playable starters.
