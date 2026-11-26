"""例行审计（v5 零人工维护）：只报真正需要关注的异常（过期安排、git 散对象、state 体积、人物/性格覆盖）；
不再保留废弃的 inbox / maintenance-review / 未登场 / 长线任务静态催办。"""
import re
import subprocess

from .config import pov_id
from .store import ROOT, read_events

LOOSE_LIMIT = 2000


def overdue(state, days=30):
    """过期超过 days 天还开着的一次性安排。"""
    from .clock import split_clock
    day = split_clock(state, state['scene']['in_world_time']['elapsed_minutes_from_opening'])[0]
    return [f"{sid}（{s['kind']}，第{s['due_day']}天）" for sid, s in (state.get('schedule') or {}).items()
            if s.get('kind') == 'once' and s.get('status') in ('active', 'due')
            and s.get('due_day') is not None and s['due_day'] < day - days]


def loose_objects():
    if not (ROOT / '.git').exists():
        return None
    try:
        out = subprocess.run(['git', 'count-objects', '-v'], cwd=ROOT, capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'^count: (\d+)', out, re.M)
    return int(m.group(1)) if m else None


def auto_gc():
    """散对象超阈值时自动运行 git gc --quiet；非 git 目录或失败返回 False。"""
    n = loose_objects()
    if n is None or n <= LOOSE_LIMIT:
        return False
    try:
        r = subprocess.run(['git', 'gc', '--quiet'], cwd=ROOT, capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def report(state, rebuild=False):
    """audit [--rebuild]：维护会话的审计清单。--rebuild 删派生缓存（下次读命令自动重建）。"""
    from . import style
    from .knowledge import entities
    from .store import recent_events
    from .world import text as world_text

    out = []
    if o := overdue(state):
        out.append(f'过期一个月以上还开着的安排 {len(o)}：' + '、'.join(o[:15]) + '（看日志：结了 done，不提了 drop）')
    if (n := loose_objects()) is not None and n > LOOSE_LIMIT:
        out.append(f'git 散对象 {n}——超过 2,000：git gc')
    size = (ROOT / 'state.yaml').stat().st_size // 1024 if (ROOT / 'state.yaml').exists() else 0
    if size > 400:
        out.append(f'state.yaml {size} KB——超过 400 KB：看哪段该归档')
    if rebuild:
        gone = [p.name for p in (ROOT / '.cache').glob('*.sqlite')]
        for p in (ROOT / '.cache').glob('*.sqlite'):
            p.unlink()
        out.append(f'缓存：删了 {"、".join(gone) or "（没有）"}，下次读命令自动重建')
    out += world_people(state)
    out.append(persona_line(state))
    if repeated := style.saturated(recent_events(state, 120), entities(), style.world_grams(world_text())):
        out.append('近期重复措辞：' + '、'.join(repeated[:15]))
    out.append('还要看：stats（每道检查的命中和只补字率）')
    return '\n'.join(out)


def world_people(state):
    """v4 世界层和人物：只报数（幕后内容不给玩家看）。"""
    from . import agenda as WQ, facts as F, people as PP
    from .store import read_events
    out = []
    w = WQ.world()
    if not w.get('v4'):
        out.append('世界层 v4：还没迁移')
        return out
    secrets = WQ.load(WQ.SECRETS)
    thin = [k for k, v in secrets.items() if v.get('状态', '备着') == '备着' and len(v.get('路') or []) < 3]
    out.append(f'世界层：旧势力线已归档；秘密 {len(secrets)} 条，'
               f'路不够 3 条的 {len(thin)}；传闻 {len(WQ.load(WQ.RUMORS))} 条；遭遇表 {len(WQ.load(WQ.REGIONS))} 个；'
               f'要交给子代理的 {len(WQ.todo(state))} 件')
    ents = PP.ents_now()
    now = WQ.now_of(state)
    recent = [e for e in read_events(state) if (e.get('elapsed_to') or 0) > now - 20 * 1440]
    cnt = {}
    for e in recent:
        for nid in PP.judged(e, ents):
            cnt[nid] = cnt.get(nid, 0) + 1
    rels = PP.relations()
    pid = pov_id(state)
    missing = [PP.name(ents, k) for k, n in sorted(cnt.items(), key=lambda kv: -kv[1])
               if n >= PP.NEED and not PP.pair(rels, k, pid)[0]]
    out.append(f'人物：两旬内来往满 {PP.NEED} 回却没记关系的 {len(missing)}：' + ('、'.join(missing[:12]) or '无'))
    long_moods = {}
    for f in F.ledger(state).facts.values():
        if f.kind == '心境' and f.lasting == '长' and f.active(now, state):
            for h in f.about:
                long_moods[h] = long_moods.get(h, 0) + 1
    crowded = [f'{PP.name(ents, k)}({n})' for k, n in sorted(long_moods.items(), key=lambda kv: -kv[1]) if n > 5]
    if crowded:
        out.append('长心境偏多（>5 条，核对已翻篇的 resolve）：' + '、'.join(crowded[:12]))
    out.append(f'人物整理排着 {len(PP.queue_open())} 条')
    return out


def persona_line(state):
    """性格（engine/persona.py）：写了底卡的、只有骰的骨架的、都没有的；两旬内来往满 5 回还只有骨架的列名字（维护时写成底卡）。"""
    from . import persona as PS, people as PP
    from .agenda import now_of
    ents = PP.ents_now()
    now = now_of(state)
    cnt = {}
    for e in read_events(state):
        if (e.get('elapsed_to') or 0) > now - 20 * 1440:
            for nid in PP.judged(e, ents):
                cnt[nid] = cnt.get(nid, 0) + 1
    npcs = [k for k in ents if k.startswith('npc-')]
    written = [k for k in npcs if PS.written(k)]
    reg = PS.registry()
    rolled = [k for k in npcs if k not in written and k in reg]
    none = [k for k in npcs if k not in written and k not in reg]
    busy = [PP.name(ents, k) for k in rolled if cnt.get(k, 0) >= PP.NEED]
    return (f'性格：底卡写了 {len(written)} 人，只有骰的骨架 {len(rolled)} 人，都没有 {len(none)} 人'
            + (f'；两旬内来往满 {PP.NEED} 回还只有骨架的：' + '、'.join(busy[:12]) + '（维护时写成底卡：表、里、露出来）' if busy else ''))
