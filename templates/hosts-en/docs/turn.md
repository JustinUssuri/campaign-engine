# Turn Rules

Core workflow lives in [AGENTS.md](../AGENTS.md). Exact action syntax and schema details are always available on demand via `campaign turn ops` and `campaign turn schema payload`.

## Two-Phase Turn Flow
1. **Open / Provision**: Hooks call `campaign-hook provision` on each user prompt, opening a turn draft automatically. Without hooks, run `campaign turn open --player "<player message>"`.
2. **Dry-Run (`turn do`)**: Use `campaign turn do <op>` whenever you need deterministic state changes, random rolls, travel durations, or combat resolution before writing prose. Repeat or use `campaign turn undo` / `campaign turn do --reset ...` as needed.
3. **Commit (`turn commit`)**: Submit the authoritative turn payload via `campaign turn commit <<'EOF'`:

```yaml
title: Short summary of the player's action
ruling: >-
  Mechanical adjudication and citations.
  NPC judgment (Raymond): Thought it over, agreed to help, and explained the trail risk.
do:
  - advance --to 18:15 --as awake
checks: "Charisma (Persuasion) +6 vs DC 13, d20=11 -> 17 success"
---
Second-person narration of what happens in the scene, ending at a clear choice or beat for the player.
```

## Speakers & Knowledge Boundaries
- List every named on-scene NPC who speaks or explicitly hears the exchange using `NPC judgment (Name): ...` in `ruling`.
- Prefix off-scene or non-hearing NPCs with `~Name` (`NPC judgment (~Hubert): ...`) so the engine does not credit them with hearing what was said.
- Register newly introduced named NPCs or locations before committing via `campaign turn more --new "npc-id=Name"` or `"loc-id@loc-parent=Place Name"`.
- Record secret disclosures, relayed rumors, and promises in `facts` (`- add: ...` / `learn: ...` / `resolve: ...`).
