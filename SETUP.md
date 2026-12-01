# Agent Setup Guide (`campaign-engine`)

Follow these steps verbatim to install `campaign-engine`, initialize a playable campaign, verify the environment, and start Turn 1.

## 1. Check Prerequisites
- Verify `python3 --version` is `3.12+`.
- Verify `uv --version` is installed. If missing, install `uv` per <https://docs.astral.sh/uv/getting-started/installation/>.

## 2. Install Globally (`uv tool install`)
Install `campaign` and `campaign-hook` onto the global `PATH` so Claude Code, Antigravity, and Codex hooks can invoke them from any campaign directory:

```bash
uv tool install --upgrade git+https://github.com/JustinUssuri/campaign-engine.git
```

If this environment has no outbound internet access and the repository is already cloned locally, run `uv tool install --upgrade .` from the repository root instead.

Verify both binaries resolve on `PATH`:

```bash
which campaign
which campaign-hook
```

If `~/.local/bin` is not on `PATH`, run `uv tool update-shell` (or export `PATH="$HOME/.local/bin:$PATH"`).

## 3. Initialize a Starter Campaign
Unless the user requested a different path or template, create the playable **Copper Cup** starter campaign (`--lang en` is the default):

```bash
campaign init ~/dnd-copper-cup --template copper-cup --lang en
cd ~/dnd-copper-cup
```

For a blank custom campaign instead:

```bash
campaign init ~/my-campaign --template blank --lang en --name "My Campaign" --protagonist "Eryn"
cd ~/my-campaign
```

## 4. Verify with `campaign doctor`
Run the built-in diagnostic command inside the new campaign directory:

```bash
campaign doctor
```

Confirm all required checks pass (`python`, `path`, `workspace`, `hosts`, `state`). Note that `semantic` (`fastembed`) is optional and not required to play.

## 5. Start Playing
1. Remind the user to open or restart their coding agent **inside the campaign directory** (`cd ~/dnd-copper-cup`) so `.claude/settings.json` / `.agents/hooks.json` / `AGENTS.md` take effect automatically.
2. Run `campaign session-start` to display the opening scene (`PASS E0001`), read `AGENTS.md`, and present the opening scene to the player.
3. Optional: to view the companion gallery, novel log, region atlas, and `.dd2vtt` battlemap in a browser, run `campaign serve` inside the campaign directory.
