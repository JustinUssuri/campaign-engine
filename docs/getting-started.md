# Getting Started

## Choosing a Starter Template

- **Copper Cup (`--template copper-cup`)**: Ready-to-play Day-1 tavern opening (*Thalia*, a young copper dragon posing as an elven innkeeper in Tawnwell, with NPCs Raymond, Hubert, and Mira already registered).
- **Blank (`--template blank`)**: Clean Level-1 Fighter starter with customizable title and protagonist:

```bash
campaign init ~/frostharbor --template blank --lang en --name "Frostharbor" --protagonist "Eryn"
cd ~/frostharbor
campaign doctor
```

Use `--lang zh` to initialize Chinese templates and host docs instead.

## How a Session Flows

Once you launch Claude Code, Antigravity, or Codex inside your campaign directory:

1. **Session Start**: Hooks automatically run `campaign session-start` (or run it manually), validating `state.yaml` and printing the `[Scene]` line and recent event titles.
2. **Player Input**: You simply write what your character says, does, or inspects in plain English (or Chinese).
3. **Host Turn Loop**:
   - The agent queries any needed facts (`campaign look`, `campaign items`, `campaign rule`, `campaign recall`).
   - For rolls, movement, purchases, or combat, the agent dry-runs deterministic operations via `campaign turn do ...`.
   - The agent commits the turn atomically via `campaign turn commit` and delivers the resulting scene.

## Companion Web UI

Inside any campaign folder, run:

```bash
campaign serve
```

This opens a local browser UI (`127.0.0.1:8765`) with four tabs:
- **Gallery (`/`)**: Character portraits and scene art stored in `assets/`.
- **Novel (`/web/novel.html`)**: Clean Markdown chapter reader for `web/novel/*.md`.
- **Atlas (`/maps/atlas.html`)**: Interactive Leaflet region and floorplan maps.
- **Battlemap (`/maps/battle.html`)**: `.dd2vtt` tactical grid with walls, portals, lighting, and distance measurement.
