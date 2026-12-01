# Hosts & Dispatch

This campaign is powered by `campaign-engine`. On supported hosts, lifecycle hooks automatically inject scene snapshots, due schedules, and present NPC summaries.

## Supported Host Setups
- **Claude Code**: `.claude/settings.json` (`campaign session-start` + `campaign-hook provision|narrate`, with `"Bash(campaign *)"` pre-allowed).
- **Antigravity**: `.agents/hooks.json` + `.agents/rules/antigravity-host.md`.
- **Codex / Hookless Clients**: Run `campaign session-start` when opening a session, then start each turn with `campaign turn open --player "<player text>"` or `campaign turn do ...` before `campaign turn commit`.

## Local Companion UI
Run `campaign serve` inside the campaign directory to open the local gallery, novel log, region atlas, and `.dd2vtt` battlemap in your browser.
