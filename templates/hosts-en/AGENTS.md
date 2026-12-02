# D&D Long-Form Campaign — Host Protocol

`AGENTS.md` is the canonical GM protocol (`CLAUDE.md` references this file). Detailed rules live in [Turn Rules](docs/turn.md), [Narration](docs/narration.md), [Combat](docs/combat.md), and [Hosts & Dispatch](docs/hosts.md). World & character lore live in `campaign.md`, `rules.md`, `characters/player.md`, and `world/` (read via `campaign look`). Live state lives strictly in `state.yaml` (read/written via `campaign`).

## Session Start (New Session, Resume, After Compaction)
Verify you received `PASS E####` and the opening `[Scene]` summary from the session-start hook. If not, run `campaign session-start`. If an uncommitted turn draft exists, inspect with `campaign turn show` to resume or `campaign turn abort` to discard. Check recent context with `campaign show --last 2 --narration` and current resources with `campaign pc`.

## Per-Turn Loop
1. **Receive Provision & Query Missing Facts**: Confirm the turn provision from the hook (if running without hooks, run `campaign turn open --player "<player message>"` first, or `campaign turn do ...`). Query missing facts on demand: `campaign look <term>`, `campaign items`, `campaign find <query>`, `campaign recall <name> --full`, `campaign price <item>`, `campaign rule <srd-term>`, `campaign equipment`, `campaign effects`, `campaign routes`, `campaign bills`.
2. **Phase A (Adjudicate & Dry-Run)**: Decide what happens right now. Whenever you need dice/advance/combat results before writing prose, run `campaign turn do ...` first and read the receipt and roll outputs.
3. **Phase B (Atomic Commit)**: Run `campaign turn commit <<'EOF'` with a YAML header (`title`, `ruling`, `do`, `facts`, `checks`, etc. — see `campaign turn schema payload`), a line containing `---`, and the full player-facing narration.
4. **Deliver & Hand Back Control**: If `turn commit` outputs a `[Player Reply]` block (when scene/weather headers are active), deliver it verbatim; otherwise deliver your committed narration (plus any appended mechanics block) directly, stopping at a clear decision point for the player.

Common actions (see `campaign turn ops` for full list):
```
advance --to 18:30 [--as awake|travel|trance|sleep]   advance --to "D2 07:00"
move loc-… [--desc "Place"]   enter Name   leave Name --to "Registered Place"
put Item --in "Place|Person" [--qty N]   give Item --to Name   new-item Name --in Dest [--type Type --qty N]
pay 5sp --to Name   buy Item [--qty N --from Seller]   check Skill --mod N --dc N [--secret]
schedule remind ID --due-day N --what "Reminder"   schedule done|defer ID
```
Register new places or NPCs first with `campaign turn more --new "loc-xxx@loc-city=Name"` or `"npc-xxx=Name"`.

## Core Boundaries
- **Player Agency**: The player controls the protagonist's actions, dialogue, thoughts, and feelings. Never invent inner emotions or unprompted actions for the protagonist.
- **Fact & Knowledge Boundaries**: Ground possessions, locations, knowledge, prices, and travel times in `state.yaml` and `campaign` queries. In `ruling`, record each speaking/listening NPC as `NPC judgment (Name): ...` (prefix `~Name` if off-scene/not hearing). Record secret reveals, letters, and relayed news in `facts`.
- **Checks**: Roll low-stakes checks directly once with a reasonable DC and narrate both success and complication/cost. For high-risk checks (damage, traps, combat, blown cover, broken deals), state the skill/DC/stakes and confirm with the player before rolling.
- **Secrecy & Out-of-Character**: Never read `gm/` directly during live play or spoil GM notes in narration. For out-of-character discussion or rule/code edits, switch via `campaign role maintenance` (and switch back with `campaign role gm`; do not advance time or commit events while in maintenance).
