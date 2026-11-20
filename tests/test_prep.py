"""Context-First 子代理派发、一锤子模板校验与简单互斥锁（v5）测试。"""
import json
import os

import pytest
import yaml

from campaign_engine import prep, transaction


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    monkeypatch.setattr(prep, 'ROOT', tmp_path)
    monkeypatch.setattr(prep, 'SETTINGS_PATH', tmp_path / 'gm' / 'prep' / 'settings.yaml')
    monkeypatch.setattr(prep, 'REQUESTS_PATH', tmp_path / '.session' / 'setting-requests.json')
    monkeypatch.setattr(prep, 'TASKS_PATH', tmp_path / '.session' / 'prep-tasks.json')
    monkeypatch.setattr(prep, 'entities', lambda: {
        'npc-raymond': {'names': ['雷蒙德'], 'sure': ['雷蒙德']},
        'loc-old-harbor': {'names': ['旧港']},
    })
    (tmp_path / 'gm' / 'world' / 'sites').mkdir(parents=True)
    (tmp_path / 'gm' / 'world' / 'sites' / 'loc-old-harbor.yaml').write_text('概况: 旧港石码头\n', encoding='utf-8')
    monkeypatch.setattr(transaction, 'mutate', lambda files: [
        (p := tmp_path / rel, p.parent.mkdir(parents=True, exist_ok=True), p.write_text(body, encoding='utf-8'))
        for rel, body in files.items()
    ])
    return tmp_path


def _state():
    return {
        'last_applied_event': 'E0010',
        'clock_anchor_minutes_of_day': 0,
        'scene': {'location_id': 'loc-old-harbor', 'present_entity_ids': ['pc-001', 'npc-raymond'],
                  'in_world_time': {'campaign_day': 10, 'elapsed_minutes_from_opening': 120}},
        'schedule': {'job-1': {'kind': 'once', 'status': 'active', 'what': 'npc-raymond 送货去 loc-old-harbor'}},
        'quests': [{'id': 'Q-001', 'status': 'active', 'title': '查旧港 loc-old-harbor'}],
    }


def test_context_bundle_isolates_gm_for_host_and_includes_for_world(sandbox, monkeypatch):
    (sandbox / 'world' / 'places').mkdir(parents=True)
    (sandbox / 'world' / 'places' / 'loc-old-harbor.md').write_text('公开卡:loc-old-harbor\n', encoding='utf-8')
    (sandbox / 'world' / 'map.yaml').write_text(yaml.safe_dump({
        'region': {'pins': {'old-harbor': {'loc': 'loc-old-harbor', 'at': [3658.0, 1404.0]}}},
    }, allow_unicode=True), encoding='utf-8')
    (sandbox / 'reference' / 'maps' / 'frwiki-faerun').mkdir(parents=True)
    (sandbox / 'reference' / 'maps' / 'frwiki-faerun' / 'index.json').write_text(json.dumps({
        'schema_version': 1,
        'source': {'revision': 1},
        'categories': [],
        'candidates': [
            {'id': 'frwiki-faerun:120', 'title': 'Messemprar', 'category': 'Cities', 'category_id': '1',
             'position': [3658.57, 1403.8], 'description': 'Harbor city.', 'article_url': 'https://example.test/m'},
            {'id': 'frwiki-faerun:148', 'title': 'Ship of the Gods', 'category': 'Islands', 'category_id': '11',
             'position': [3680.0, 1430.0], 'description': 'Nearby island.', 'article_url': 'https://example.test/s'},
        ],
    }), encoding='utf-8')
    # 手工计算测试 index 的 sha256 摘要以免被 load_index 拒绝
    import hashlib
    idx_path = sandbox / 'reference' / 'maps' / 'frwiki-faerun' / 'index.json'
    idx = json.loads(idx_path.read_text(encoding='utf-8'))
    idx['content_sha256'] = hashlib.sha256(
        (json.dumps(idx, ensure_ascii=False, sort_keys=True, indent=2) + '\n').encode('utf-8')
    ).hexdigest()
    idx_path.write_text(json.dumps(idx, ensure_ascii=False, sort_keys=True, indent=2) + '\n', encoding='utf-8')
    (sandbox / 'reference' / 'lore').mkdir(parents=True)
    (sandbox / 'reference' / 'lore' / 'messemprar-alamber.md').write_text('# 梅瑟普拉\n', encoding='utf-8')
    (sandbox / 'gm' / 'prep' / 'materials.yaml').parent.mkdir(parents=True, exist_ok=True)
    (sandbox / 'gm' / 'prep' / 'materials.yaml').write_text(yaml.safe_dump({
        '整书短冒险目录': [{'作品': 'Tide of Teeth', '等级': 'Level 3', '篇章页': '第6章',
                           '结构玩法': '港城码头威胁', '适配片区': ['messemprar-alamber'], '状态': '候选'}],
    }, allow_unicode=True), encoding='utf-8')

    from campaign_engine import setting_maps
    monkeypatch.setattr(setting_maps, 'ROOT', sandbox)

    monkeypatch.setattr(prep, 'role', lambda: '主持')
    host_bundle = prep.context_bundle(_state(), 'loc-old-harbor')
    assert '公开卡:loc-old-harbor' in host_bundle
    assert 'Ship of the Gods' in host_bundle
    assert 'reference/lore/messemprar-alamber.md' in host_bundle
    assert '旧港石码头' not in host_bundle
    assert 'Tide of Teeth' not in host_bundle
    assert '生态与素材参考' not in host_bundle
    assert 'Q-001' in host_bundle
    assert 'job-1' in host_bundle

    monkeypatch.setattr(prep, 'role', lambda: '世界')
    world_bundle = prep.context_bundle(_state(), 'loc-old-harbor')
    assert '公开卡:loc-old-harbor' in world_bundle
    assert 'Ship of the Gods' in world_bundle
    assert 'reference/lore/messemprar-alamber.md' in world_bundle
    assert 'Tide of Teeth' in world_bundle
    assert '旧港石码头' in world_bundle
    assert '生态与素材参考' in world_bundle


def test_setting_set_one_shot_validation_rejects_placeholders_and_missing_sections(sandbox, monkeypatch):
    monkeypatch.setattr(prep, 'role', lambda: '世界')
    st = _state()
    req = prep.request(st, 'loc-old-harbor', use='reference', topic='查码头', urgency='now')
    assert not req['ready']

    bad_missing = yaml.safe_dump({'身份': '旧港'}, allow_unicode=True)
    with pytest.raises(SystemExit, match='必填分节'):
        prep.set_entity(st, 'loc-old-harbor', bad_missing, 'E0010', use='reference')

    bad_placeholder = yaml.safe_dump({
        '身份': '待定', '地理与可达': '东码头南段', '抵达或现场': '十点宵禁', '来源': 'world/places/loc-old-harbor.md',
    }, allow_unicode=True)
    with pytest.raises(SystemExit, match='占位符'):
        prep.set_entity(st, 'loc-old-harbor', bad_placeholder, 'E0010', use='reference')

    good = yaml.safe_dump({
        '身份': '旧港南段货栈群', '地理与可达': '东码头南段', '抵达或现场': '码头十点宵禁', '来源': 'world/places/loc-old-harbor.md',
        'context': {'kind': 'harbor'},
    }, allow_unicode=True)
    res = prep.set_entity(st, 'loc-old-harbor', good, 'E0010', use='reference')
    assert res['ready'] is True
    assert prep.check(st, 'loc-old-harbor', use='reference')['ready']

    missing_ecology = yaml.safe_dump({
        '身份': '黑石镇', '地理与可达': '东坡大路', '抵达或现场': '南门有岗', '来源': 'FR Wiki',
        'context': {'kind': 'settlement', 'population': 300},
    }, allow_unicode=True)
    with pytest.raises(SystemExit, match='周边生态与威胁'):
        prep.set_entity(st, 'loc-old-harbor', missing_ecology, 'E0010', use='stop')

    good_stop = yaml.safe_dump({
        '身份': '黑石镇', '地理与可达': '东坡大路', '抵达或现场': '南门有岗',
        '周边生态与威胁': '矿道外林坡偶有豺狼人与巨蝎（CR 1-3，Xanathar/SRD）', '来源': 'FR Wiki + SRD',
        'context': {'kind': 'settlement', 'population': 300},
    }, allow_unicode=True)
    assert prep.set_entity(st, 'loc-old-harbor', good_stop, 'E0010', use='stop')['ready'] is True


def test_prep_task_mutex_prevents_duplicate_claim(sandbox, monkeypatch):
    monkeypatch.setattr(prep, 'role', lambda: '主持')
    monkeypatch.setattr(prep, 'session_id', lambda: 'host-1')
    st = _state()
    req = prep.request(st, 'loc-old-harbor', use='reference', topic='查码头', urgency='now')
    assert prep.command(st, 'claim', req['request_id'], agent='worker-a') == '已登记'
    with pytest.raises(SystemExit, match='已被领取'):
        prep.command(st, 'claim', req['request_id'], agent='worker-b')
    assert prep.command(st, 'done', req['request_id']) == '已登记'
    # release 或 done 后状态不再是 claimed/running
    records = json.loads((sandbox / '.session' / 'prep-tasks.json').read_text(encoding='utf-8'))
    assert records[req['request_id']]['status'] == 'done'


def test_spawn_background_runs_detached_agy_and_handles_release(sandbox, monkeypatch):
    import sys
    import time
    from campaign_engine import adventure_prep, agenda, agy_worker, epics, provision, scheduled_results

    monkeypatch.setattr(prep, 'role', lambda: '主持')
    monkeypatch.setattr(prep, 'session_id', lambda: 'agy-main')
    monkeypatch.setattr(prep, 'host', lambda: 'antigravity')
    monkeypatch.setenv('ANTIGRAVITY_CONVERSATION_ID', 'agy-main')
    monkeypatch.setattr(agy_worker, 'ROOT', sandbox)
    monkeypatch.setattr(epics, 'tasks', lambda _s: [])
    monkeypatch.setattr(agenda, 'requests', lambda _s: [])
    monkeypatch.setattr(scheduled_results, 'requests', lambda _s: [])
    monkeypatch.setattr(adventure_prep, 'side_quest_config', lambda: None)
    monkeypatch.setattr(adventure_prep, 'task_for', lambda _s: None)
    monkeypatch.setattr(prep, 'entities', lambda: {
        'npc-raymond': {'names': ['雷蒙德'], 'sure': ['雷蒙德']},
        'loc-old-harbor': {'names': ['旧港'], 'sure': ['旧港']},
    })

    st = _state()
    req_bg = prep.request(st, 'loc-old-harbor', use='reference', topic='背景补档', urgency='later')
    req_fg = prep.request(st, 'loc-old-harbor', use='stop', topic='前台急问', urgency='now')
    bg_id, fg_id = req_bg['request_id'], req_fg['request_id']

    # Antigravity 下 background_rows 提示 task spawn，且跳过 urgent 任务
    monkeypatch.setattr(provision, 'host', lambda: 'antigravity', raising=False)
    monkeypatch.setattr('campaign_engine.session.host', lambda: 'antigravity')
    rows_agy = provision.background_rows(st, planned=prep.plan(st))
    assert any(k == bg_id and f'task spawn {bg_id} --json' in txt for k, txt in rows_agy)
    assert all(k != fg_id for k, _ in rows_agy)

    monkeypatch.setattr('campaign_engine.session.host', lambda: 'codex')
    rows_codex = provision.background_rows(st, planned=prep.plan(st))
    assert any(k == bg_id and '宿主子代理工具后台开' in txt for k, txt in rows_codex)

    # 1. 失败的假 agy（退出码 1）会自动释放任务锁
    fail_agy = sandbox / 'fake_agy_fail.py'
    fail_agy.write_text('#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n', encoding='utf-8')
    fail_agy.chmod(0o755)
    monkeypatch.setenv('CAMPAIGN_AGY_BIN', str(fail_agy))

    started = json.loads(prep.spawn_background(st))
    assert [r['key'] for r in started['results']] == [bg_id]
    assert started['results'][0]['action'] == 'started'

    # 等待后台进程收尾自动释放
    for _ in range(50):
        rec = json.loads((sandbox / '.session' / 'prep-tasks.json').read_text(encoding='utf-8'))[bg_id]
        if rec['status'] == 'released':
            break
        time.sleep(0.05)
    assert rec['status'] == 'released'
    assert '退出码 1' in rec['last_error']

    # 2. 成功的假 agy：校验 stripped 环境变量、-p=... 参数并写回 done
    ok_agy = sandbox / 'fake_agy_ok.py'
    ok_agy.write_text(
        f'#!{sys.executable}\n'
        'import json, os, sys\n'
        'from pathlib import Path\n'
        'assert "ANTIGRAVITY_CONVERSATION_ID" not in os.environ\n'
        'assert os.environ["CAMPAIGN_ROLE"] == "世界"\n'
        'assert os.environ["CAMPAIGN_SESSION"].startswith("prep-")\n'
        'assert any(a.startswith("-p=") for a in sys.argv[1:])\n'
        'p = Path(os.environ["CAMPAIGN_ROOT"]) / ".session" / "prep-tasks.json"\n'
        'd = json.loads(p.read_text(encoding="utf-8"))\n'
        f'd[{bg_id!r}]["status"] = "done"\n'
        'p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")\n',
        encoding='utf-8',
    )
    ok_agy.chmod(0o755)
    monkeypatch.setenv('CAMPAIGN_AGY_BIN', str(ok_agy))
    res_ok = prep.spawn_one(st, bg_id)
    assert res_ok['action'] == 'started'

    for _ in range(50):
        rec = json.loads((sandbox / '.session' / 'prep-tasks.json').read_text(encoding='utf-8'))[bg_id]
        if rec['status'] == 'done':
            break
        time.sleep(0.05)
    assert rec['status'] == 'done'

    # 3. 遗留的 dead agy-pid 不应继续阻塞认领或提示
    assert prep.active_claim({'status': 'running', 'host_agent_id': 'agy-pid-99999999'}) is False
    assert prep.active_claim({'status': 'running', 'host_agent_id': f'agy-pid-{os.getpid()}'}) is True
