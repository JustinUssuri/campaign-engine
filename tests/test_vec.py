"""轻量中文句向量 + BM25 混合检索与知情权边界测试。"""
import importlib
import sys
from pathlib import Path

import pytest


def _reload_engine(root: Path, monkeypatch):
    monkeypatch.setenv('CAMPAIGN_ROOT', str(root))
    for name in list(sys.modules):
        if name == 'campaign_engine' or name.startswith('campaign_engine.'):
            sys.modules.pop(name, None)
    return importlib.import_module('campaign_engine.cli')


def _commit(cli, title, ruling, *, npc=None, new=None, facts=None, player='测试行动'):
    open_args = ['turn', 'open', '--player', player]
    if npc:
        open_args += ['--npc', npc]
    for item in new or ():
        open_args += ['--new', item]
    cli.main(open_args)
    if facts:
        cli.main(['turn', 'text', '--title', title, '--player', player, '--ruling', ruling, '--facts', facts])
        return cli.main(['turn', 'commit', '--narration', '测试叙事。'])
    return cli.main(['turn', 'commit', '--title', title, '--ruling', ruling, '--narration', '测试叙事。'])


def test_vec_semantic_search_and_permission_gates(tmp_path, monkeypatch):
    from campaign_engine import vec as V
    if not (V.MODEL_CACHE / f"models--{V.MODEL_NAME.replace('BAAI/', 'Qdrant--')}").exists():
        pytest.skip('未缓存 bge-small-zh-v1.5 模型')

    target = tmp_path / 'camp'
    from campaign_engine.cli import main
    main(['init', str(target), '--template', 'copper-cup', '--lang', 'zh'])
    # copper-cup 示例使用复数键且部分实体为字符串而非列表，规范成引擎格式以便 facts 校验
    ents_p = target / 'sessions' / 'entities.yaml'
    import yaml as _yaml
    raw_ents = _yaml.safe_load(ents_p.read_text(encoding='utf-8')) or {}
    norm_ents = {
        'loc': {k: (v if isinstance(v, list) else [v]) for k, v in (raw_ents.get('locations') or {}).items()},
        'npc': {k: (v if isinstance(v, list) else [v]) for k, v in (raw_ents.get('npcs') or {}).items()},
        'topic': raw_ents.get('topics') or {},
        'item': raw_ents.get('items') or {},
    }
    ents_p.write_text(_yaml.safe_dump(norm_ents, allow_unicode=True, sort_keys=False), encoding='utf-8')
    cli = _reload_engine(target, monkeypatch)
    cli.main(['role', '主持'])

    # E0002: 雷蒙德当面说铜杯房钱照算；同事件里 ~塔希尔 在城外密谋（不当面）
    _commit(
        cli,
        '清点行囊与客房价',
        'NPC判断（雷蒙德）：休伯特问这屋钱怎么算，他说照算，从今晚起记他自己账上。'
        'NPC判断（~塔希尔）：不在场，在南门仓库偷偷把银锭箱封好。',
        new=['npc-tahir=塔希尔'],
        facts='- add: secret-tahir-silver\n  value: 塔希尔把银锭藏在南门地窖\n  kind: 秘密\n  vis: 私下\n  knowers: {塔希尔: 本人}',
    )
    # E0003: 一条带有心境 fact 的事件（正文不写“石屋”二字，仅 fact 写明）
    _commit(
        cli,
        '安慰雷蒙德',
        'NPC判断（雷蒙德）：说这两天劈柴老想起那个护主扑上来的随从，心里堵得慌。',
        facts='- add: m-stone-panos\n  value: 石屋变故里那个护主随从压在心上\n  kind: 心境\n  vis: 私下\n  toward: 塔希尔\n  about: [npc-raymond]\n  knowers: {雷蒙德: 本人}',
    )
    # E0004: 一条之后会被撤回的 fact
    _commit(
        cli,
        '听错的消息',
        'NPC判断（米拉）：听说北岸码头明天停渡。',
        facts='- add: f-wrong-ferry\n  value: 北岸渡口明日关闭\n  knowers: {米拉: 听说 via 雷蒙德}\n'
              '- retract: f-wrong-ferry\n  why: 传错了',
    )

    st = cli.main(['vec', 'sync'])
    assert st['exists'] is True
    assert st['indexed'] >= 5

    # 1. 全局 find：近义提问命中 E0002（房钱照算）且不依赖原句出现提问字面
    hits = cli.main(['find', '住铜杯是不是不想交钱', '--last', '5'])
    assert any(h['id'] == 'E0002' for h in hits)

    # 2. NPC recall 权限门控：
    # - 雷能语义召回自己关于石屋心结的 fact（尽管正文没写“石屋”）
    rc = cli.main(['recall', 'npc-raymond', '石屋随从心结', '--full'])
    assert any('石屋变故' in x for x in rc['topics']['石屋随从心结']['knows'])
    # - 雷绝对不能从 ~塔希尔 或秘密 fact 查到南门仓库/银锭
    rc_secret = cli.main(['recall', 'npc-raymond', '南门仓库银锭', '--full'])
    t_sec = rc_secret['topics']['南门仓库银锭']
    assert 'verdict' in t_sec or (
        not any('银锭' in s for s in (t_sec.get('heard') or []))
        and not any('银锭' in str(k) for k in (t_sec.get('knows') if isinstance(t_sec.get('knows'), list) else []))
    )

    # 3. 撤回过的 fact 不进向量池
    from campaign_engine.store import load
    from campaign_engine import vec as V2
    assert not any(h['key'] == 'f:f-wrong-ferry' for h in V2.search(load(), '北岸渡口明日关闭', limit=5))

    # 4. 增量同步：新提交事件不用手动 vec sync，find 自动增量入库并搜到
    _commit(cli, '马厩买草料', 'NPC判断（雷）：给骡子买了两捆苜蓿干草，花了三个铜板。')
    hits2 = cli.main(['find', '买牲口吃的干草花多少钱', '--last', '5'])
    assert any(h['id'] == 'E0005' for h in hits2)
