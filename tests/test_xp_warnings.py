"""经验到达 xp_next_level 后未场外升级时的持续存档警告测试。"""
from campaign_engine import schema, xp


def test_xp_warnings_cover_pc_companion_and_apprentice(monkeypatch):
    monkeypatch.setattr(xp, 'entities', lambda: {
        'pc-001': {'sure': ['塔莉娅']},
        'npc-raymond': {'sure': ['雷蒙德']},
        'npc-mira-001': {'sure': ['米拉']},
        'npc-sharin': {'sure': ['莎琳']},
    })
    state = {
        'scene': {
            'active_pov': 'pc-001',
            'location_id': 'loc-inn',
            'present_entity_ids': ['pc-001'],
            'in_world_time': {'elapsed_minutes_from_opening': 0},
        },
        'characters': {
            'pc-001': {'xp': 23000, 'xp_next_level': 23000},
            'npc-raymond': {'level': 5, 'xp': 12211, 'xp_next_level': 14000},
            'npc-mira-001': {'apprentice': True, 'xp': 450, 'xp_next_level': 450},
            'npc-sharin': {'apprentice': True, 'gate': '魔法天赋', 'xp': 150, 'xp_next_level': 150},
        },
    }
    monkeypatch.setattr(schema, 'budget_warnings', lambda _s: [])
    monkeypatch.setattr(schema, 'scene_warnings', lambda _s: [])
    monkeypatch.setattr(schema, 'missing_warnings', lambda: [], raising=False)
    monkeypatch.setattr(schema, 'item_warnings', lambda _s: [])
    import campaign_engine.ages as ages_mod
    monkeypatch.setattr(ages_mod, 'missing_warnings', lambda *a, **k: [])

    warns = schema._warnings(state)
    assert any('塔莉娅 经验 23000 ≥ 23000：待场外升级' in w and 'characters/player.md' in w for w in warns)
    assert not any('雷蒙德' in w for w in warns)
    assert any('米拉 经验 450 ≥ 450：待场外转职业 1 级' in w for w in warns)
    assert any('莎琳 经验 150 ≥ 150：待核魔法天赋' in w for w in warns)
