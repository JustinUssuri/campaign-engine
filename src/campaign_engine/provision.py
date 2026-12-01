"""无状态紧凑场景快照（v5）：每次只读输出约 500–1,500 字的当前场面与人物快照；
不依赖 .session/*/shown 或 persona-shown 猜测，也不在钩子里自动开草稿回合。"""
import json
import re

from . import facts as F, items as I, people as PP, persona as PS, scene as SCENE, schedule as SC, store
from .knowledge import entities, mentioned, topics

LIMIT = None
MAX_NPCS = None
OFFER_PREFIXES = ('【短冒险入口】', '【远方路标】', '【主动来找】')
IGNORED_PREFIXES = (
    '<agent-message',
    '<subagent_notification',
    '<agent_notification',
    '<task-notification',
    'This is an app-generated request for a suggested next user message. The user did not write',
)


def _ignored_prompt(text):
    stripped = (text or '').lstrip()
    return not stripped or stripped.startswith(IGNORED_PREFIXES)


from .config import pov_id, pov_name


def name(ents, x, state=None):
    return pov_name(state, ents) if x == pov_id(state) else ((ents.get(x) or {}).get('names') or [x])[0]


def clean(text):
    return re.sub(r'\s+', ' ', text or '').strip()


def short(text, n=None):
    text = clean(text)
    return text if n is None or len(text) <= n else text[:n - 1] + '…'


def secret_compact(L, nid, state=None, ents=None):
    """只列已知与明确误会，省略未知秘密（不判知情，完整查 recall 人名 --full）。"""
    sec = F.secrets(L, nid)
    pname = pov_name(state, ents)
    parts = []
    if sec['知道']:
        known = '、'.join(clean(re.sub(rf"{re.escape(pname)}(?:'s|’s)?\s*", '', re.split(r'[，（；]', v)[0])) for v in sec['知道'])
        parts.append(f'知:{known}')
    beliefs = []
    for v in sec['不知道']:
        actual, sep, wrong = v.rpartition('（他以为：')
        if sep:
            beliefs.append(f"{clean(re.split(r'[，（；]', actual)[0].replace(pname, ''))}→以为{clean(wrong.removesuffix('）'))}")
    if beliefs:
        parts.append('误:' + '、'.join(beliefs))
    return '；'.join(parts)


def topic_terms(text, ents):
    out = {k: name(ents, k) for k in mentioned(text, ents, ('quest', 'loc'))}
    for tid, names in topics().items():
        if any(n and n in text for n in names):
            out[tid] = next(n for n in names if n and n in text)
    return out


def background_rows(state, at_commit=False, planned=None):
    from . import agenda as WQ, prep
    from .session import host
    how = '开了再发正文，不等它' if at_commit else '这回合照常写，不用等'
    pending = WQ.background(state) if planned is None else WQ.background(state, planned)
    records = prep.task_records() if pending else {}
    is_agy = host() == 'antigravity'
    rows = []
    for key, text in pending:
        if prep.active_claim(records.get(key)):
            continue
        via = (f'运行 tools/.venv/bin/campaign task spawn {key} --json 后台起独立 agy（.agents/rules/antigravity-host.md）'
               if is_agy else '用宿主子代理工具后台开（docs/hosts.md）')
        rows.append((key, f'【世界·后台先备】{text}——{via}，{how}'))
    return rows


def background_line(state, at_commit=False):
    return '\n'.join(text for _, text in background_rows(state, at_commit))


def quest_lines(state, ents):
    """当前已知或跟进中的结构化任务摘要（只读公开字段，不泄密）。"""
    live = [q for q in state.get('quests') or [] if q.get('quest_version') == 1 and q.get('status') in ('open', 'active')]
    if not live:
        return []
    from . import quests as Q
    from .quest_defs import definitions
    defs = definitions()
    out = []
    for q in live:
        defn = defs.get(q['id']) or {}
        status = '已知未接（接手用 quest accept）' if q['status'] == 'open' else '跟进中（完结用 quest resolve）'
        sites = [f'{name(ents, s)}({s})' for s in defn.get('sites') or () if s in ents]
        objs = defn.get('objectives') or {}
        todo = []
        for oid, row in (q.get('objectives') or {}).items():
            if row.get('achieved'):
                continue
            fact = ((objs.get(oid) or {}).get('requires') or {}).get('fact') if q['status'] == 'active' else None
            todo.append(f'{oid}[facts:{fact}]' if fact else oid)
        bits = [status]
        if sites:
            bits.append('地点：' + '、'.join(sites))
        if todo:
            bits.append('待办：' + '、'.join(todo))
        if q['status'] == 'active' and (defn.get('outcomes') or {}):
            bits.append('结局：' + Q.outcome_choices(q, defn))
        out.append(f"【任务】{q['id']} {q['title']}（{'｜'.join(bits)}）")
    return out


GARRISON_KEYWORDS = ('守军', '灰骑', '军饷', '公库', '招兵', '入伍', '退伍', '编制')
GARRISON_NPCS = {'npc-madek', 'npc-mira-001', 'npc-grey-ostur'}


def _garrison_supply_line(state, sc, npcs, prompt, terms):
    from . import periodic
    if not periodic.garrison_counts(state):
        return None
    loc = sc.get('location_id')
    if (loc == 'loc-bandit-city' or 'loc-bandit-city' in terms
            or GARRISON_NPCS.intersection(npcs) or any(k in prompt for k in GARRISON_KEYWORDS)):
        return periodic.garrison_hint(state)
    return None


def _npc_ledger_lines(state, nid, pid, ents):
    """直接从 state.ledger 读取未结欠款/应收，不在 schedule 同步镜像 concern。"""
    led = state.get('ledger') or {}
    out = []
    for k, label in (('debts', '欠款'), ('receivables', '应收')):
        for x in led.get(k) or ():
            a, b = SC.party(x.get('from'), ents, state), SC.party(x.get('to'), ents, state)
            if {a, b} != {pid, nid}:
                continue
            amt = x.get('amount') or '金额未定'
            detail = x.get('note') or x.get('when') or ''
            tail = f'（{detail}）' if detail else ''
            out.append(f'【{label}】{x["id"]} {x.get("from")}→{x.get("to")} {amt}{tail}')
    return out


def supply(state, text=''):
    """无状态、幂等、约 500–1,500 字的当前场面快照。→ (文本, {npcs, topics})。"""
    from . import agenda as WQ, billing, effects as EF, equipment as EQ, opportunities as OP, travel as JV
    from .schema import warnings
    ents = entities()
    sc = state.get('scene') or {}
    pid = pov_id(state)
    present = [x for x in sc.get('present_entity_ids') or [] if x != pid]
    prompt = text or ''
    named = sorted(mentioned(prompt, ents, ('npc',)), key=lambda nid: (
        min((prompt.find(alias) for alias in [nid] + (ents[nid].get('sure') or ents[nid].get('names') or [])
             if alias and alias in prompt), default=len(prompt)), nid))
    npcs = list(dict.fromkeys(named + present))
    terms = topic_terms(prompt, ents)

    lines = [SCENE.summary(state, ents)]
    from .mapcli import scene_hint
    if map_hint := scene_hint(state, prompt):
        lines.append(map_hint)
    pc = (state.get('characters') or {}).get(pid) or {}
    if c := pc.get('control'):
        mode = '受控' if c.get('where', '近') == '近' else '魅惑'
        lines.append(f'【{mode}】{c["by"]}（{c.get("since", "")}；豁免 {c.get("save")} DC {c.get("dc")}）')
    if due := SC.scene_due_summary(state, ents):
        lines.append(due)
    lines.extend(quest_lines(state, ents))
    if bill_hint := billing.hint(state):
        lines.append(bill_hint)
    if (garrison_line := _garrison_supply_line(state, sc, npcs, prompt, terms)):
        lines.append(garrison_line)
    if state.get('effects'):
        lines.append('【效果】' + clean(EF.listing(state, pid)))
    if (state.get('journey') or {}).get('status') in ('进行', '暂停'):
        lines.append('【行程】' + clean(JV.listing(state)))
    if I.in_hand(state):
        lines.append(f'【手里】{I.hand_line(state)}')
    if led := I.led_line(state):
        lines.append(f'【牵着】{led}')
    pc_gear = EQ.summary(state, pid, compact=True)
    if pc_gear and not pc_gear.endswith('无已登记装备'):
        lines.append(clean(pc_gear))
    if habits := state.get('habits'):
        lines.append('【简化习惯】' + '；'.join(f'{k}（{v["when"]}→{v["do"]}）' for k, v in habits.items()))
    expiring = []
    if (cur_day := I._cur_day(state)) is not None:
        watch = set(present) | {pid}
        for iid, it in (state.get('items') or {}).items():
            exp = it.get('expires_day')
            if exp is not None and int(exp) <= cur_day + 1 and I.chain(state, iid)[-1] in watch:
                tag = f'已腐坏D{exp}止' if cur_day > int(exp) else ('今日到期' if int(exp) == cur_day else f'D{exp}止')
                expiring.append(f'{I.label(it)}({tag})')
    if expiring:
        lines.append('【临期食物】' + '、'.join(expiring))

    planned = None
    if getattr(WQ.todo, '__module__', '') == WQ.__name__ and getattr(WQ.background, '__module__', '') == WQ.__name__:
        from . import prep
        planned = prep.plan(state)
    if world := (WQ.todo(state) if planned is None else WQ.todo(state, planned)):
        lines.append('【世界·先交给子代理】' + clean('；'.join(world)))
    for _k, bg in background_rows(state, planned=planned):
        lines.append(clean(bg))

    L = F.ledger(state)
    events = store.read_events(state)
    if npcs:
        for nid in npcs:
            spot = '在场' if nid in present else ('不在场:' + clean(str((sc.get('off_scene_npcs') or {}).get(nid) or '未定')))
            bits = []
            for row in PP.npc_lines(state, L, nid, ents, events, npcs):
                if row.startswith('【关系】还没记'):
                    continue
                if row.startswith(('【关系】', '【心里】')):
                    bits.append(clean(row))
            for row in _npc_ledger_lines(state, nid, pid, ents):
                bits.append(clean(row))
            if pers := PS.brief(nid):
                bits.append('性格:' + clean(pers))
            if sec := secret_compact(L, nid, state, ents):
                bits.append(sec)
            gear = EQ.summary(state, nid, compact=True)
            if gear and not gear.endswith('无已登记装备'):
                bits.append(clean(gear))
            lines.append(f'【{name(ents, nid, state)}·{spot}】' + ('｜'.join(bits) or '无特记；查 recall --full'))
        lines.append('（秘密省略不判知情；核实查 recall 人名 --full）')

    scene = WQ.scene_lines(state, npcs, ents, lambda _line: False)
    for x in scene:
        if x.startswith(('【现场】', '【初见', '【可发现】', '【这里在传】', *OFFER_PREFIXES)):
            lines.append(clean(x))
    if pub := OP.provision(state):
        lines.append(clean(pub))
    if warns := warnings(state):
        lines.append(f'【警告 {len(warns)}】' + clean('；'.join(warns)))

    return '\n'.join(line for line in lines if line), {'npcs': npcs, 'topics': list(terms.values())}


def hook(state, raw):
    """UserPromptSubmit 钩子：只读输出紧凑快照；不自动开草稿回合、不写 .session/shown。"""
    from .session import role
    if role() != '主持':
        return None
    try:
        data = json.loads(raw) if raw.strip() else {}
    except ValueError:
        data = {}
    text = str(data.get('prompt') or '').strip()
    if _ignored_prompt(text):
        return None
    block, _info = supply(state, text)
    print(json.dumps({'hookSpecificOutput': {'hookEventName': 'UserPromptSubmit', 'additionalContext': block}}, ensure_ascii=False))
    return None


def record_bare(state, raw):
    """出错退路：只放行，不替玩家建脏草稿。"""
    return None
