"""Tests for lightweight perishable shelf_days + expires_day auto-deletion."""
import copy

import pytest

from campaign_engine import items as I, provision as PR, schema as S, timed, turn as T


PRICES_TEXT = """goods:
  rations: {name: 干粮, unit: 天份, kind: ration, lb: 2, cp: 20, cat: 食物, src: t}
  smoked-sausage: {name: 熏香肠, unit: 条, kind: food, lb: 0.5, cp: 3, cat: 食物, src: t}
  goat-meat: {name: 山羊肉, unit: 天份, kind: food, lb: 2, cp: 10, shelf_days: 2, cat: 食物, src: t}
  bread: {name: 面包, unit: 个, kind: food, lb: 0.5, cp: 2, shelf_days: 5, cat: 食物, src: t}
  meal-modest: {name: 家常饭, unit: 顿, cp: 10, shelf_days: 1, cat: 饭, src: t}
places: {}
"""

ENTS = {
    'pc-001': {'names': ['塔莉娅'], 'sure': ['塔莉娅']},
    'npc-raymond': {'names': ['雷蒙德'], 'sure': ['雷蒙德']},
    'loc-tawnwell': {'names': ['陶恩井'], 'sure': ['陶恩井']},
    'loc-delzimmer': {'names': ['德尔齐默'], 'sure': ['德尔齐默']},
}


def _state(day=509):
    base_min = (day - 1) * 1440 + 11 * 60 + 5
    return {
        'schema_version': 8,
        'clock_anchor_minutes_of_day': 1080,
        'last_applied_event': 'E4650',
        'session': {'id': 's1', 'log_dir': 'sessions/log', 'resume_point': None},
        'scene': {
            'location_id': 'loc-tawnwell',
            'present_entity_ids': ['pc-001', 'npc-raymond'],
            'in_world_time': {
                'campaign_day': day,
                'time_of_day': '11:05',
                'elapsed_minutes_from_opening': base_min,
                'calendar_date': '1502 DR Uktar 22（秋）',
            },
        },
        'characters': {
            'pc-001': {
                'name': '塔莉娅',
                'hp_current': 30,
                'hp_max': 30,
                'xp': 0,
                'hit_dice': {},
                'nutrition': {'day': day, 'need_lb': 2.0, 'eaten_lb': 0.0, 'hunger_days': 0, 'starvation_exhaustion': 0},
            },
            'npc-raymond': {'name': '雷蒙德'},
        },
        'quests': [],
        'quests_resolved': [],
        'combat': {},
        'pending_action': None,
        'npc_status': {},
        'handoff': {},
        'schedule': {},
        'ledger': {'accounts': {'pc-cash': {'owner': 'pc-001', 'coins': {'gp': 50, 'cp': 20}}}},
        'items': {},
    }


def _ctx(eid='E4651'):
    ctx = T.Ctx(eid, ENTS)
    ctx.files['world/prices.yaml'] = PRICES_TEXT
    return ctx


def test_perishable_buy_and_new_item_set_expires_day_and_durable_omits_it(monkeypatch):
    monkeypatch.setattr(I, 'entities', lambda: ENTS)
    st = _state(509)
    ctx = _ctx()
    I.bind(ctx)
    try:
        I.new_item(st, {'item': '山羊肉', 'in': '雷蒙德', 'qty': 2}, ctx)
        I.new_item(st, {'item': '熏香肠', 'in': '塔莉娅', 'qty': 2}, ctx)
        I.buy(st, {'item': '面包', 'in': '塔莉娅', 'qty': 1}, ctx)
        I.new_item(st, {'item': '鲜羊腿', 'in': '塔莉娅', 'type': '山羊肉', 'shelf_days': 4}, ctx)
    finally:
        I.bind(None)

    goat = next(v for v in st['items'].values() if v.get('type') == 'goat-meat' and not v.get('name'))
    sausage = next(v for v in st['items'].values() if v.get('type') == 'smoked-sausage')
    bread = next(v for v in st['items'].values() if v.get('type') == 'bread')
    custom_leg = next(v for v in st['items'].values() if v.get('name') == '鲜羊腿')

    assert goat['expires_day'] == 511
    assert bread['expires_day'] == 514
    assert custom_leg['expires_day'] == 513
    assert 'expires_day' not in sausage
    assert not S.schema_errors(st)


def test_split_and_merge_respect_expires_day(monkeypatch):
    monkeypatch.setattr(I, 'entities', lambda: ENTS)
    st = _state(509)
    ctx = _ctx()
    I.bind(ctx)
    try:
        I.new_item(st, {'item': '面包', 'in': '塔莉娅', 'qty': 3}, ctx)
        I.new_item(st, {'item': '面包', 'in': '塔莉娅', 'qty': 1}, ctx)
        assert len(st['items']) == 1
        iid = next(iter(st['items']))
        assert st['items'][iid]['qty'] == 4

        st['scene']['in_world_time']['campaign_day'] = 510
        I.new_item(st, {'item': '面包', 'in': '塔莉娅', 'qty': 2}, ctx)
        assert len(st['items']) == 2
        I.put(st, {'item': iid, 'in': '雷蒙德', 'qty': 1}, ctx)
        split = next(v for v in st['items'].values() if v['in'] == 'npc-raymond')
        assert split['expires_day'] == 514
    finally:
        I.bind(None)


def test_expire_items_auto_deletes_on_day_rollover_and_notifies_only_local(monkeypatch):
    monkeypatch.setattr(I, 'entities', lambda: ENTS)
    monkeypatch.setattr(I, 'world_refs', lambda: {'item-secret'})
    st = _state(509)
    ctx = _ctx()
    st['items'] = {
        'item-local-meat': {'type': 'goat-meat', 'owner': 'npc-raymond', 'in': 'npc-raymond', 'qty': 2, 'expires_day': 510},
        'item-remote-bread': {'type': 'bread', 'owner': 'pc-001', 'in': 'loc-delzimmer', 'qty': 1, 'expires_day': 510},
        'item-secret': {'type': 'goat-meat', 'owner': 'npc-raymond', 'in': 'npc-raymond', 'qty': 1, 'expires_day': 510},
        'item-sausage': {'type': 'smoked-sausage', 'owner': 'pc-001', 'in': 'pc-001', 'qty': 2},
    }
    I.bind(ctx)
    try:
        st['scene']['in_world_time']['campaign_day'] = 510
        assert I.expire_items(st, ctx) == []
        assert 'item-local-meat' in st['items']

        st['scene']['in_world_time']['campaign_day'] = 511
        lines = I.expire_items(st, ctx)
    finally:
        I.bind(None)

    assert 'item-local-meat' not in st['items']
    assert 'item-remote-bread' not in st['items']
    assert 'item-secret' in st['items']
    assert 'item-sausage' in st['items']
    assert len(lines) == 1
    assert '山羊肉' in lines[0] and 'D510' in lines[0]
    assert any('山羊肉' in n for n in ctx.notes)


def test_fed_and_sell_reject_expired_and_edit_item_updates_shelf_days(monkeypatch):
    monkeypatch.setattr(I, 'entities', lambda: ENTS)
    st = _state(511)
    ctx = _ctx()
    st['items'] = {
        'item-bad-meat': {'type': 'goat-meat', 'owner': 'pc-001', 'in': 'pc-001', 'qty': 2, 'expires_day': 510},
    }
    I.bind(ctx)
    try:
        with pytest.raises(SystemExit, match='过期腐坏'):
            I.fed(st, {'with': 'item-bad-meat'}, ctx)
        with pytest.raises(SystemExit, match='过期腐坏'):
            I.sell(st, {'item': 'item-bad-meat'}, ctx)

        I.edit_item(st, {'item': 'item-bad-meat', 'shelf_days': 3}, ctx)
        assert st['items']['item-bad-meat']['expires_day'] == 514
        I.edit_item(st, {'item': 'item-bad-meat', 'shelf_days': 0}, ctx)
        assert 'expires_day' not in st['items']['item-bad-meat']
    finally:
        I.bind(None)


def test_advance_shared_auto_deletes_expired_and_expiry_display(monkeypatch):
    monkeypatch.setattr(I, 'entities', lambda: ENTS)
    st = _state(509)
    st['items'] = {
        'item-meat': {'type': 'goat-meat', 'owner': 'npc-raymond', 'in': 'npc-raymond', 'qty': 1, 'expires_day': 510},
    }
    monkeypatch.setattr(I, 'catalog', lambda ctx=None: {
        'goat-meat': {'name': '山羊肉', 'unit': '天份', 'kind': 'food', 'lb': 2, 'cp': 10, 'shelf_days': 2, 'cat': '食物'},
    })
    assert '｜D510止' in I.expiry_tag(st, st['items']['item-meat'])

    st_next = copy.deepcopy(st)
    st_next['scene']['in_world_time']['campaign_day'] = 511
    assert '｜已腐坏(D510止)' in I.expiry_tag(st_next, st_next['items']['item-meat'])
    assert PR.I._cur_day(st_next) == 511

    st2 = copy.deepcopy(st)
    st2['characters'] = {'pc-001': {'name': '塔莉娅', 'hp_current': 30, 'hp_max': 30}, 'npc-raymond': {'name': '雷蒙德'}}
    ctx = _ctx()
    op = {'op': 'advance', 'to': 'D511 08:00', 'as': '醒着'}
    monkeypatch.setattr(T.WQ, 'first_stop', lambda *a, **kw: None)
    monkeypatch.setattr(T.WQ, 'process', lambda *a, **kw: [])
    monkeypatch.setattr(T.CT, 'away_saves', lambda *a, **kw: (None, []))
    monkeypatch.setattr(T.JV, 'prepare_advance', lambda *a, **kw: (None, None, None))
    monkeypatch.setattr(T.JV, 'finish_advance', lambda *a, **kw: ([], None))
    monkeypatch.setattr(T.SC, 'process', lambda *a, **kw: [])
    monkeypatch.setattr(T.X, 'train_tick', lambda *a, **kw: [])
    monkeypatch.setattr(T, 'wild_nights', lambda *a, **kw: [])
    monkeypatch.setattr(timed, 'snapshot', lambda *a, **kw: {'rows': []})
    out, _ = T.advance_shared(st2, op, ctx, copy.deepcopy(st2), [op])
    assert 'item-meat' not in st2['items']
    assert any('山羊肉' in line and '腐坏自动清理' in line for line in out)
