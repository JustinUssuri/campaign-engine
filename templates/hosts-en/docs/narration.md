# Scene Narration Guide

Write clear, grounded, vivid second-person narration ("you") from the protagonist's perspective. **`ruling` is the engine's authoritative ledger; `narration` is the live scene for the player** — never turn narration into a dry paraphrase of `ruling`.

## Principles
- **NPCs act from their own current goals and knowledge**: Let disagreements, caution, humor, and generosity emerge naturally from what the NPC knows and is doing right now. Never leak off-scene GM secrets.
- **Ground the senses**: Use light, temperature, sound, texture, and physical action naturally with the pacing of the scene. Do not insert hollow filler ticks just to separate dialogue lines.
- **Respect player agency**: Describe observable actions, dialogue, and surroundings; never dictate the protagonist's internal feelings, opinions, or unchosen actions.
- **Visible facts & inventory**: Sensory details (rain, lamplight, smells) need no registration, but any item picked up, bought, lost, or moved must be registered via `turn do` / `do:`.
- **Deliver verbatim**: If `turn commit` outputs a `[Player Reply]` block (when scene/weather headers are active), send that exact text; otherwise deliver your committed narration (plus any appended mechanics/dice block) directly. Keep tool names, file paths, event IDs (`E0001`), and raw hidden AC/HP out of in-character prose.
