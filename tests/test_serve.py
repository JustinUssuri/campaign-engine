"""Tests for `campaign serve` local web companion server."""
import json
import threading
import urllib.error
import urllib.request


def test_serve_endpoints_json_listing_and_security(tmp_path):
    from campaign_engine.cli import main
    from campaign_engine.serve import create_server

    target = tmp_path / 'camp'
    main(['init', str(target), '--template', 'copper-cup'])
    (target / 'assets').mkdir(exist_ok=True)
    (target / 'assets' / 'thalia_elf.png').write_bytes(b'pngdata')
    (target / 'web' / 'novel').mkdir(parents=True, exist_ok=True)
    (target / 'web' / 'novel' / '01_intro.md').write_text('# Arrival\n\nRain.', encoding='utf-8')
    (target / 'gm').mkdir(exist_ok=True)
    (target / 'gm' / 'secret.md').write_text('TOP SECRET', encoding='utf-8')

    srv = create_server(target, host='127.0.0.1', port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f'http://127.0.0.1:{port}'
        with urllib.request.urlopen(f'{base}/') as resp:
            assert resp.status == 200
            assert b'Campaign Gallery' in resp.read()

        req = urllib.request.Request(f'{base}/assets/', headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req) as resp:
            rows = json.loads(resp.read().decode('utf-8'))
            assert [r['name'] for r in rows] == ['thalia_elf.png']

        req2 = urllib.request.Request(f'{base}/web/novel/', headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req2) as resp:
            rows = json.loads(resp.read().decode('utf-8'))
            assert [r['name'] for r in rows] == ['01_intro.md']

        for forbidden in ('/state.yaml', '/gm/secret.md', '/.claude/settings.json', '/assets/../state.yaml'):
            try:
                urllib.request.urlopen(f'{base}{forbidden}')
                raise AssertionError(f'Expected 403/404 for {forbidden}')
            except urllib.error.HTTPError as exc:
                assert exc.code in (403, 404)
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_serve_missing_assets_and_novel_dirs_return_empty_json(tmp_path):
    from campaign_engine.cli import main
    from campaign_engine.serve import create_server

    target = tmp_path / 'fresh'
    main(['init', str(target), '--template', 'blank'])

    srv = create_server(target, host='127.0.0.1', port=0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        base = f'http://127.0.0.1:{port}'
        for path in ('/assets/', '/web/novel/'):
            req = urllib.request.Request(f'{base}{path}', headers={'Accept': 'application/json'})
            with urllib.request.urlopen(req) as resp:
                assert json.loads(resp.read().decode('utf-8')) == []
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)


def test_battlemap_has_mobile_viewport_and_lan_run_output(tmp_path, monkeypatch, capsys):
    import types
    from campaign_engine import serve
    from campaign_engine.cli import main

    target = tmp_path / 'camp-lan'
    main(['init', str(target), '--template', 'copper-cup'])
    assert 'name="viewport"' in (target / 'maps' / 'battle.html').read_text(encoding='utf-8')

    class _DummySrv:
        server_address = ('0.0.0.0', 9876)

        def serve_forever(self):
            return None

        def server_close(self):
            return None

    monkeypatch.setattr(serve, 'create_server', lambda host='127.0.0.1', port=8765: _DummySrv())
    monkeypatch.setattr(serve, '_lan_ip', lambda: '192.168.1.42')
    serve.run(types.SimpleNamespace(host='0.0.0.0', port=9876, no_open=True))
    out = capsys.readouterr().out
    assert 'http://127.0.0.1:9876/' in out
    assert 'LAN / Mobile: http://192.168.1.42:9876/' in out
