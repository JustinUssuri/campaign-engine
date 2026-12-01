"""Tests for decoupled map, floorplan, token, and starter map pack behavior."""
import importlib
import json
import sys
import threading
import urllib.request
from pathlib import Path

from PIL import Image
import yaml


def _reload_engine(root: Path, monkeypatch):
    monkeypatch.setenv('CAMPAIGN_ROOT', str(root))
    for name in list(sys.modules):
        if name == 'campaign_engine' or name.startswith('campaign_engine.'):
            sys.modules.pop(name, None)
    return importlib.import_module('campaign_engine.cli')


def test_starter_copper_cup_ships_full_maps_and_serves_ok(tmp_path, monkeypatch):
    from campaign_engine.cli import main
    from campaign_engine.serve import create_server

    target = tmp_path / 'en-cup'
    main(['init', str(target), '--template', 'copper-cup', '--lang', 'en'])

    assert (target / 'world' / 'map.yaml').is_file()
    assert (target / 'maps' / 'atlas.json').is_file()
    assert (target / 'maps' / 'floorplans.json').is_file()
    assert (target / 'maps' / 'battle.dd2vtt').is_file()
    assert (target / 'maps' / 'positions.json').is_file()

    atlas = json.loads((target / 'maps' / 'atlas.json').read_text(encoding='utf-8'))
    assert atlas['region']['art'] == 'procedural'
    assert atlas['region']['image'] is None
    assert 'tawnwell' in atlas['layers']
    assert atlas['region']['route_views']

    cli = _reload_engine(target, monkeypatch)
    assert 'Copper Cup' in cli.main(['map', 'check'])
    assert 'slot-' in cli.main(['map', 'slots'])

    srv = create_server(target, host='127.0.0.1', port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f'http://127.0.0.1:{port}'
        for path in ('/maps/atlas.html', '/maps/atlas.json', '/maps/floorplans.json',
                     '/maps/battle.html', '/maps/battle.dd2vtt', '/maps/positions.json'):
            with urllib.request.urlopen(f'{base}{path}') as resp:
                assert resp.status == 200
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_blank_template_ships_custom_titled_atlas(tmp_path, monkeypatch):
    from campaign_engine.cli import main

    target = tmp_path / 'blank-en'
    main(['init', str(target), '--template', 'blank', '--lang', 'en', '--name', 'Frostharbor', '--protagonist', 'Eryn'])

    atlas = json.loads((target / 'maps' / 'atlas.json').read_text(encoding='utf-8'))
    assert atlas['campaign_title'] == 'Frostharbor'
    assert atlas['region']['title'] == 'Frostharbor'
    assert 'town' in atlas['layers']

    cli = _reload_engine(target, monkeypatch)
    assert 'slot-' in cli.main(['map', 'slots'])


def test_tokens_yaml_data_driven_crop_and_fallback(tmp_path):
    from campaign_engine import tokens as TK

    (tmp_path / 'assets').mkdir()
    img_path = tmp_path / 'assets' / 'hero.png'
    Image.new('RGB', (200, 200), (180, 90, 40)).save(img_path)
    (tmp_path / 'world').mkdir()
    (tmp_path / 'world' / 'tokens.yaml').write_text(
        yaml.safe_dump({'actors': {'pc-001': {'src': 'assets/hero.png', 'crop': [10, 10, 150, 150]}}}),
        encoding='utf-8',
    )

    written = TK.build_actor_tokens(tmp_path)
    assert len(written) == 1
    assert written[0].name == 'pc-001.webp'
    assert TK.resolve_avatar(tmp_path, actor_id='pc-001') == '/maps/tokens/actors/pc-001.webp'

    TK.ensure_type_tokens(tmp_path / 'maps' / 'tokens' / 'types')
    assert TK.resolve_avatar(tmp_path, name='Goblin', creature_type='humanoid') == '/maps/tokens/types/humanoid.svg'


def test_turn_commit_refreshes_atlas_when_moving(tmp_path, monkeypatch):
    from campaign_engine.cli import main

    target = tmp_path / 'move-refresh'
    main(['init', str(target), '--template', 'copper-cup', '--lang', 'en'])

    cli = _reload_engine(target, monkeypatch)
    cli.main(['turn', 'open', '--player', 'Step into Tawnwell square.'])
    cli.main(['turn', 'do', 'move', 'loc-tawnwell'])
    cli.main([
        'turn', 'commit',
        '--title', 'Step out to Tawnwell',
        '--ruling', 'Thalia walks out into Tawnwell.',
        '--narration', 'You step out of the tavern into the dusty road of Tawnwell.',
    ])
    atlas = json.loads((target / 'maps' / 'atlas.json').read_text(encoding='utf-8'))
    assert atlas['region']['here'] == 'tawnwell'
