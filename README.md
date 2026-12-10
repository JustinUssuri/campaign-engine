# campaign-engine

**Stop letting LLMs hallucinate your D&D inventory, break calendar continuity, or leak NPC secrets.**

`campaign-engine` is a deterministic state, timeline, economy, grid-combat, knowledge-boundary, and two-phase turn engine for long-form AI-hosted **D&D 5e (2024 / SRD 5.2.1)** campaigns—designed so you play directly inside **Claude Code**, **Codex**, or **Antigravity** using your existing subscription (zero extra API markup).

## Visual Preview (`campaign serve`)

Run `campaign serve` inside any initialized campaign to open the built-in local companion UI (works on desktop and mobile over LAN via `--host 0.0.0.0`):

| Tactical `.dd2vtt` Battlemap (Walls, Doors, Lighting & Tokens) |
| :---: |
| ![Copper Cup Common Room tactical .dd2vtt battlemap](docs/screenshots/battlemap.png) |

| Procedural Town Atlas (`Tawnwell`) | Scaled Multi-Story Floorplan (`Copper Cup`) |
| :---: | :---: |
| ![Procedural Tawnwell town atlas](docs/screenshots/atlas-town.png) | ![Copper Cup Tavern two-story floorplan](docs/screenshots/atlas-floorplan.png) |

## Why `campaign-engine`?

- **Two-phase atomic turn commit (`turn do` -> `turn commit`)**: JSON Schema + invariant checks validate gold, inventory, encumbrance, rests, spell slots, and Harptos calendar progression before committing to an append-only JSONL log (`sessions/log/`) and errata ledger.
- **First-class knowledge boundaries**: Tracks `facts`, `secrets`, moods, relationship logs, and per-turn audience awareness (`NPC judgment (Name):` vs `~Name`) so off-scene NPCs never magically know secrets.
- **Tactical grid combat & `.dd2vtt` battlemaps**: Bundled CC-BY-4.0 SRD 5.2.1 rules (`campaign rule <entry>`), procedural `.dd2vtt` maps with walls/portals/line of sight, and two-layer tokens.
- **Built-in local companion UI (`campaign serve`)**: Gallery, Leaflet region atlas, and interactive `.dd2vtt` battlemap—served straight from the campaign directory with zero external web server setup.
- **Bilingual starter support (`--lang en|zh`)**: English (`copper-cup`, `blank`) and Chinese starter templates out of the box.

## Quick Start

### Option A: Let your AI Agent set it up (Claude Code / Codex / Antigravity)
Paste this into your agent:

> Read `https://raw.githubusercontent.com/JustinUssuri/campaign-engine/main/SETUP.md` and set up a playable Copper Cup starter campaign in `~/dnd-copper-cup`, verify with `campaign doctor`, and show me the opening scene.

### Option B: Manual setup (3 commands)

Requires Python `>= 3.12` and [`uv`](https://docs.astral.sh/uv/getting-started/installation/).

```bash
# 1. Install globally so agent hooks can call `campaign` and `campaign-hook` from any directory
uv tool install git+https://github.com/JustinUssuri/campaign-engine.git

# 2. Initialize the playable Copper Cup Day-1 starter (or use --template blank)
campaign init ~/dnd-copper-cup --template copper-cup --lang en
cd ~/dnd-copper-cup
campaign doctor

# 3. Start your agent INSIDE ~/dnd-copper-cup and say: "Start the game."
```

To open the local companion web UI (gallery, region atlas, and battlemap):

```bash
campaign serve
```

> [!IMPORTANT]
> Always launch Claude Code, Codex, or Antigravity **from inside your initialized campaign folder** (`cd ~/dnd-copper-cup`) so `AGENTS.md`, `.claude/settings.json` (including `"Bash(campaign *)"` permission allowlists), and `.agents/hooks.json` load automatically.

## Docs

- [Setup Guide for Agents & Humans](SETUP.md)
- [Getting Started & Playing Your First Turns](docs/getting-started.md)
- [Architecture: Two-Phase Commits & Knowledge Boundaries](docs/architecture.md)

## Development

```bash
uv pip install -e ".[dev]"
pytest -q
ruff check src tests
```

Optional hybrid semantic vector search (`fastembed`):

```bash
uv tool install "campaign-engine[semantic] @ git+https://github.com/JustinUssuri/campaign-engine.git"
```

## Early Feedback

`campaign-engine` is in early public preview (`v0.1.0`). If you try the starter campaign, please [open a GitHub Issue](https://github.com/JustinUssuri/campaign-engine/issues) and tell us:

- Which coding agent you ran it in (**Claude Code**, **Codex**, **Antigravity**, or another) and whether `SETUP.md` + `campaign doctor` worked cleanly on the first try;
- Any turn-flow, narration, or map friction you hit in your first 5 turns;
- What you would want next (e.g., packaged desktop companion app, additional ready-to-play campaign modules, or Foundry/Owlbear interoperability).

## License

- Engine code, templates, web UI, and Copper Cup starter examples: MIT License ([LICENSE](LICENSE)).
- Bundled D&D 5.2.1 System Reference Document (`rules/srd/`): Creative Commons Attribution 4.0 International (CC-BY-4.0), extracted from Wizards of the Coast *SRD 5.2.1* (see [rules/srd/00-legal.md](rules/srd/00-legal.md)).
