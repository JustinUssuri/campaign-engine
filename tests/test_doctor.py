"""Tests for `campaign doctor` and graceful fallback when fastembed is absent."""
import importlib
import json
import sys
from pathlib import Path

import pytest


def _reload_cli(root: Path, monkeypatch):
    monkeypatch.setenv('CAMPAIGN_ROOT', str(root))
    for name in list(sys.modules):
        if name == 'campaign_engine' or name.startswith('campaign_engine.'):
            sys.modules.pop(name, None)
    return importlib.import_module('campaign_engine.cli')


def test_doctor_in_initialized_workspace(tmp_path, monkeypatch):
    from campaign_engine.cli import main

    target = tmp_path / 'camp'
    main(['init', str(target), '--template', 'copper-cup'])

    cli = _reload_cli(target, monkeypatch)
    monkeypatch.setattr('shutil.which', lambda name: f'/usr/local/bin/{name}')
    raw = cli.main(['doctor', '--json'])
    data = json.loads(raw)

    assert data['ok'] is True
    by_id = {c['id']: c for c in data['checks']}
    assert by_id['python']['status'] == 'PASS'
    assert by_id['path']['status'] == 'PASS'
    assert by_id['workspace']['status'] == 'PASS'
    assert by_id['hosts']['status'] == 'PASS'
    assert by_id['state']['status'] == 'PASS'
    assert by_id['semantic']['status'] in ('INFO',)


def test_doctor_warns_outside_workspace_and_missing_path(tmp_path, monkeypatch):
    cli = _reload_cli(tmp_path, monkeypatch)
    monkeypatch.setattr('shutil.which', lambda _name: None)
    raw = cli.main(['doctor', '--json'])
    data = json.loads(raw)

    assert data['ok'] is True
    by_id = {c['id']: c for c in data['checks']}
    assert by_id['path']['status'] == 'WARN'
    assert by_id['workspace']['status'] == 'WARN'
    assert 'state' not in by_id


def test_doctor_fails_on_broken_state(tmp_path, monkeypatch):
    from campaign_engine.cli import main

    target = tmp_path / 'broken'
    main(['init', str(target), '--template', 'blank'])
    (target / 'state.yaml').write_text('not: [valid: campaign', encoding='utf-8')

    cli = _reload_cli(target, monkeypatch)
    with pytest.raises(SystemExit) as exc:
        cli.main(['doctor'])
    assert exc.value.code == 1


def test_missing_fastembed_falls_back_cleanly(tmp_path, monkeypatch):
    from campaign_engine.cli import main

    target = tmp_path / 'no-sem'
    main(['init', str(target), '--template', 'copper-cup'])

    monkeypatch.setitem(sys.modules, 'fastembed', None)
    cli = _reload_cli(target, monkeypatch)

    start = cli.main(['session-start'])
    assert 'PASS' in start
    cli.main(['find', 'Copper'])
    cli.main(['recall', 'Raymond'])
    raw = cli.main(['doctor', '--json'])
    data = json.loads(raw)
    by_id = {c['id']: c for c in data['checks']}
    assert 'lightweight BM25' in by_id['semantic']['detail']
