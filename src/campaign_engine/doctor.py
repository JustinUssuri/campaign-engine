"""Environment, PATH, host hook, and campaign workspace diagnostics (`campaign doctor`)."""
import importlib.util
import json
import shutil
import sys
from pathlib import Path

from .store import ROOT


def diagnose(*, root: Path | None = None) -> dict:
    """Run non-mutating environment and campaign checks."""
    base = Path(root or ROOT).resolve()
    checks = []

    py_ok = sys.version_info >= (3, 12)
    checks.append({
        'id': 'python',
        'status': 'PASS' if py_ok else 'FAIL',
        'detail': f'Python {sys.version.split()[0]}',
        'fix': None if py_ok else 'Install Python 3.12 or newer.',
    })

    camp_bin = shutil.which('campaign')
    hook_bin = shutil.which('campaign-hook')
    if camp_bin and hook_bin:
        checks.append({
            'id': 'path',
            'status': 'PASS',
            'detail': f'campaign={camp_bin}, campaign-hook={hook_bin}',
            'fix': None,
        })
    else:
        missing = [n for n, v in (('campaign', camp_bin), ('campaign-hook', hook_bin)) if not v]
        checks.append({
            'id': 'path',
            'status': 'WARN',
            'detail': f"Not found on global PATH: {', '.join(missing)}",
            'fix': 'Install globally via `uv tool install git+https://github.com/JustinUssuri/campaign-engine.git` (or add `~/.local/bin` to PATH) so agent hooks work from any campaign directory.',
        })

    has_cfg = (base / 'campaign.yaml').is_file()
    has_state = (base / 'state.yaml').is_file()
    has_agents = (base / 'AGENTS.md').is_file()
    if has_cfg and has_state:
        checks.append({
            'id': 'workspace',
            'status': 'PASS' if has_agents else 'WARN',
            'detail': f'Campaign root: {base}' + ('' if has_agents else ' (missing AGENTS.md)'),
            'fix': None if has_agents else 'Re-run `campaign init --force` or restore AGENTS.md for agent hosting.',
        })
    else:
        checks.append({
            'id': 'workspace',
            'status': 'WARN',
            'detail': f'No campaign found in {base}',
            'fix': 'Run `campaign init ~/dnd-copper-cup --template copper-cup --lang en` and `cd ~/dnd-copper-cup`.',
        })

    host_files = {
        'claude': (base / '.claude' / 'settings.json').is_file(),
        'antigravity': (base / '.agents' / 'hooks.json').is_file(),
        'codex': (base / '.codex' / 'config.toml').is_file(),
    }
    if has_state:
        enabled = [k for k, ok in host_files.items() if ok]
        checks.append({
            'id': 'hosts',
            'status': 'PASS' if enabled else 'WARN',
            'detail': f"Configured hosts: {', '.join(enabled)}" if enabled else 'No host hook/config files found (.claude/.agents/.codex)',
            'fix': None if enabled else 'Copy host configs from `campaign init` or start your agent inside a directory initialized with `campaign init`.',
        })

        try:
            from . import cli as CLI
            res = CLI.validate(CLI.load(), warn=True)
            warns = len(res.get('warnings') or [])
            checks.append({
                'id': 'state',
                'status': 'PASS',
                'detail': f"{res.get('status')} {res.get('event')} (warnings: {warns})",
                'fix': None,
            })
        except (Exception, SystemExit) as exc:
            checks.append({
                'id': 'state',
                'status': 'FAIL',
                'detail': f'State validation error: {exc}',
                'fix': 'Run `campaign validate` in the campaign directory to inspect the schema/invariant error.',
            })

    has_semantic = importlib.util.find_spec('fastembed') is not None
    checks.append({
        'id': 'semantic',
        'status': 'INFO',
        'detail': 'Optional `fastembed` installed (hybrid semantic recall enabled)' if has_semantic
                  else 'Optional `fastembed` not installed (running in lightweight BM25/exact recall mode)',
        'fix': None,
    })

    ok = not any(c['status'] == 'FAIL' for c in checks)
    return {'ok': ok, 'root': str(base), 'checks': checks}


def format_report(data: dict) -> str:
    lines = [f"campaign doctor ({data['root']})"]
    for c in data['checks']:
        lines.append(f"[{c['status']}] {c['id']}: {c['detail']}")
        if c.get('fix'):
            lines.append(f"       fix: {c['fix']}")
    return '\n'.join(lines)


def run(args) -> str:
    data = diagnose()
    out = json.dumps(data, ensure_ascii=False, indent=2) if getattr(args, 'json', False) else format_report(data)
    if not data['ok']:
        print(out)
        raise SystemExit(1)
    return out
