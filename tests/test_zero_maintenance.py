"""零人工维护重构回归测试：speaker 门禁、跨句号年龄归属、quest_version 预算豁免与 audit 瘦身。"""
from campaign_engine import ages, audit, oldrec, schema, turn


def test_ages_unregistered_does_not_cross_sentence_period():
    world_text = (
        '- 阿舒尔（npc-unther-commissar-ashur）：乌塔拉斯军政司派驻火树镇南「红树税关」的神王死忠监军（SRD Mage，CR 6）。'
        '三十多岁，瘦高阴鸷。'
    )
    ents = {
        'npc-unther-commissar-ashur': {'kind': 'npc', 'names': ['阿舒尔'], 'sure': ['阿舒尔']},
        'npc-gilgeam': {'kind': 'npc', 'names': ['吉尔加美什', '神王'], 'sure': ['吉尔加美什', '神王']},
    }
    assert ages.unregistered(world_text, {}, ents) == [('npc-unther-commissar-ashur', '三十多岁', 1)]
    assert ages.unregistered(world_text, {'npc-unther-commissar-ashur': {'born': '~1469'}}, ents) == []


def test_budget_warnings_skips_quest_version_1():
    state = {
        'quests': [
            {
                'id': 'Q-712',
                'title': '长任务',
                'quest_version': 1,
                'status': 'active',
                'entries': {'a': {'text': '很长的正文' * 200}},
            },
            {
                'id': 'Q-legacy',
                'title': '旧任务',
                'status': 'active',
                'notes': '旧长文本' * 300,
            },
        ],
        'items': {},
        'npc_status': {},
    }
    warns = schema.budget_warnings(state)
    assert not any('Q-712' in w for w in warns)
    assert any('Q-legacy' in w for w in warns)


def test_unregistered_speakers_skips_generic_and_combat():
    ents = {'npc-raymond': {'kind': 'npc', 'names': ['雷蒙德'], 'sure': ['雷蒙德']}}
    resolve = lambda name, e: 'npc-raymond' if name == '雷蒙德' else None
    ruling = 'NPC判断（雷蒙德、路人甲、妖鬼1、老驿主哈伦）：开口说话。'
    assert oldrec.unregistered_speakers(ruling, resolve, ents, skip_names={'妖鬼1'}) == ['老驿主哈伦']


def test_turn_speaker_issue_blocks_only_on_repeat(monkeypatch):
    ents = {'npc-raymond': {'kind': 'npc', 'names': ['雷蒙德'], 'sure': ['雷蒙德']}}
    state0 = {'scene': {}, 'combat': {}}
    st = {'scene': {}, 'combat': {}}
    monkeypatch.setattr(turn, 'resolve', lambda name, e: 'npc-raymond' if name == '雷蒙德' else None)
    monkeypatch.setattr(turn, 'recent_events', lambda _s, _n: [
        {'id': 'E4620', 'ruling': 'NPC判断（老驿主哈伦）：第一回出现。', 'ops': []},
    ])
    assert turn._unregistered_speaker_issue(state0, st, 'NPC判断（新路人）：首次。', ents) is None
    err = turn._unregistered_speaker_issue(state0, st, 'NPC判断（老驿主哈伦）：再次出现。', ents)
    assert err and '老驿主哈伦' in err and 'turn more --new' in err


def test_audit_report_omits_retired_items(monkeypatch):
    state = {
        'last_applied_event': 'E0001',
        'scene': {'in_world_time': {'elapsed_minutes_from_opening': 0}},
        'schedule': {},
        'quests': [],
    }
    monkeypatch.setattr(audit, 'loose_objects', lambda: 10)
    monkeypatch.setattr(audit, 'world_people', lambda _s: ['人物整理排着 0 条'])
    monkeypatch.setattr(audit, 'persona_line', lambda _s: '性格：底卡写了 1 人')
    from campaign_engine import style
    monkeypatch.setattr(style, 'saturated', lambda *a, **k: [])
    monkeypatch.setattr('campaign_engine.store.recent_events', lambda *a, **k: [])
    monkeypatch.setattr('campaign_engine.world.text', lambda: '')
    out = audit.report(state)
    assert '未登场' not in out
    assert 'relation review' not in out
    assert '20 天' not in out
