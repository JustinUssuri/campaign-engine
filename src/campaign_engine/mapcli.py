"""地图给引擎用：campaign.py map route|where|slots|add|build|check|floors|floor-set|battle|battle-set，
和回合供给的【路程】（turn open --route 甲>乙）。

坐标、边由 mapgen.layer_graph 从 world/map.yaml 求出，缓存在 .cache/map-graph.json（map.yaml 变了自动重算）。
路程：先走记过的路程（world/journeys.yaml / world/routes.md 来的边），再查本地图（layers）与费伦全图（region.routes）。
"""
import hashlib
import heapq
import io
import json
import math
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

import yaml

from . import dd2vtt, floorcheck, mapgen
from .store import cached, read_text

CACHE = mapgen.ROOT / '.cache' / 'map-graph.json'
FLOORS = mapgen.ROOT / 'maps' / 'floorplans.json'
POSITIONS = mapgen.ROOT / 'maps' / 'positions.json'

DIR_ANGLES = {
    'N': 0.0, '北': 0.0, '正北': 0.0,
    'NNE': 22.5, '北偏东': 22.5, '东北偏北': 22.5,
    'NE': 45.0, '东北': 45.0,
    'ENE': 67.5, '东偏北': 67.5, '东北偏东': 67.5,
    'E': 90.0, '东': 90.0, '正东': 90.0,
    'ESE': 112.5, '东偏南': 112.5, '东南偏东': 112.5,
    'SE': 135.0, '东南': 135.0,
    'SSE': 157.5, '南偏东': 157.5, '东南偏南': 157.5,
    'S': 180.0, '南': 180.0, '正南': 180.0,
    'SSW': 202.5, '南偏西': 202.5, '西南偏南': 202.5,
    'SW': 225.0, '西南': 225.0,
    'WSW': 247.5, '西偏南': 247.5, '西南偏西': 247.5,
    'W': 270.0, '西': 270.0, '正西': 270.0,
    'WNW': 292.5, '西偏北': 292.5, '西北偏西': 292.5,
    'NW': 315.0, '西北': 315.0,
    'NNW': 337.5, '北偏西': 337.5, '西北偏北': 337.5,
}


def graph():
    """{层: {'title', 'nodes': {id: {...,'x','y'}}, 'edges': [...]}}，按 map.yaml 内容缓存。"""
    if not mapgen.MAP.exists():
        return {}
    text = mapgen.MAP.read_text(encoding='utf-8')
    code = Path(mapgen.__file__).read_bytes() + Path(__file__).read_bytes()  # 算法或缓存字段改了也重算
    key = hashlib.sha1(text.encode() + code).hexdigest()
    if CACHE.exists():
        try:
            c = json.loads(CACHE.read_text(encoding='utf-8'))
            if c.get('key') == key:
                return c['layers']
        except ValueError:
            pass
    cfg = mapgen.yaml.safe_load(text)
    out = {}
    for lid, layer in cfg['layers'].items():
        nodes, edges, pos, _, _ = mapgen.layer_graph(lid, layer)
        out[lid] = {'title': layer.get('title', lid), 'pace': layer.get('pace'), 'display': layer.get('display', True),
                    'nodes': {k: {**{f: v.get(f) for f in ('name', 'loc', 'aliases', 'kind', 'near', 'note')},
                                  'x': round(pos[k][0], 4), 'y': round(pos[k][1], 4)} for k, v in nodes.items()},
                    'edges': [{f: e[f] for f in ('a', 'b', 'min', 'mi', 'raw', 'src', 'mode', 'straight_miles', 'time_source')} for e in edges]}
    CACHE.parent.mkdir(exist_ok=True)
    mapgen.write_map_file(CACHE, json.dumps({'key': key, 'layers': out}, ensure_ascii=False))
    return out


def names_of(node, aliases):
    t = [node.get('name') or ''] + list(node.get('aliases') or [])
    if node.get('loc'):
        t += [node['loc']] + aliases.get(node['loc'], [])
    return {x for x in t if x}


def resolve(g, term, aliases=None):
    """名字、别名、地点 ID、节点 ID → [(层, 点)]；整名先，没有再找包含的。"""
    aliases = mapgen.entity_aliases() if aliases is None else aliases
    term = term.strip()
    exact, part = [], []
    for lid, L in g.items():
        for k, v in L['nodes'].items():
            if v['kind'] in ('junction', 'slot') and term != k:
                continue
            ns = names_of(v, aliases) | {k}
            if term in ns:
                exact.append((lid, k))
            elif len(term) >= 2 and any(term in n for n in ns if not n.startswith('loc-')):
                part.append((lid, k))
    return exact or part


def path(L, a, b):
    """只沿地面边寻路；纯英里换出的分钟仅作路径权重。"""
    adj = {}
    for e in L['edges']:
        if e.get('mode', 'ground') != 'ground':
            continue
        adj.setdefault(e['a'], []).append((e['b'], e))
        adj.setdefault(e['b'], []).append((e['a'], e))
    best, prev = {a: 0.0}, {}
    q = [(0.0, a)]
    while q:
        d, n = heapq.heappop(q)
        if n == b:
            break
        if d > best[n]:
            continue
        for m, e in adj.get(n, []):
            if m not in best or d + e['min'] < best[m]:
                best[m] = d + e['min']
                prev[m] = (n, e)
                heapq.heappush(q, (best[m], m))
    if b not in best:
        return None
    steps, k = [], b
    while k != a:
        k0, e = prev[k]
        steps.append(e)
        k = k0
    return best[b], list(reversed(steps))


def fmt_trip(minutes, miles, pace, time_sources=()):
    if 'distance' in time_sources:
        return f'路程约 {miles:.3g} 英里（按旅行规则计算）'
    if pace == 'caravan' and miles > 15:
        return f'商队约 {max(1, round(miles / 20 * 2) / 2):g} 天、约 {round(miles)} 英里'
    if minutes < 90:
        return f'步行约 {max(1, round(minutes))} 分钟、约 {miles:.2g} 英里'
    return f'步行约 {minutes / 60:.1f} 小时、约 {miles:.3g} 英里'


def here_layer(g):
    try:
        parents, _ = mapgen.places_tree()
        chain, _ = mapgen.current_loc(parents)
    except Exception:  # noqa: BLE001
        return None
    for loc in chain:
        for lid, L in g.items():
            if any(v.get('loc') == loc for v in L['nodes'].values()):
                return lid
    return None


def map_config():
    return cached(('world-map',), [mapgen.MAP], lambda: yaml.safe_load(read_text(mapgen.MAP)) or {})


def scene_hint(state, prompt='', *, arrived=False, ents=None):
    from . import contact
    from .knowledge import ancestors

    if (state.get('combat') or {}).get('active') and not arrived:
        return '【战场地图】/maps/battle.html｜站位用 turn do pos / go，布置地形用 map battle-set（docs/maps.md）'
    wants_map = any(word in prompt for word in ('地图', '平面图', '战场图', '画个图', '怎么走', '怎么去', '有多远'))
    if not (arrived or wants_map):
        return None
    if contact.cruise(state):
        return '【地图】/maps/atlas.html｜查地标用 map where，沿路里程用 map route（docs/maps.md）' if wants_map else None
    loc = (state.get('scene') or {}).get('location_id')
    try:
        config = map_config()
    except (OSError, yaml.YAMLError):
        return '【地图】地图数据暂时无法读取，按 docs/maps.md 检查' if wants_map else None
    if not loc or not config:
        return None
    chain = ancestors(loc)
    region = config.get('region') or {}
    links = {}
    for pid, pin in (region.get('pins') or {}).items():
        floor = pin.get('layer') or ''
        links[pin.get('loc')] = f'#region:{pid}' + (f'，平面图 #{floor}' if floor.startswith('floor-') else '')
        for detail in pin.get('details') or []:
            floor = detail.get('layer') or ''
            links.setdefault(detail.get('loc'), f'#region:{pid}' + (f'，平面图 #{floor}' if floor.startswith('floor-') else ''))
    for waypoint in region.get('route_waypoints') or []:
        links.setdefault(waypoint.get('loc'), f"#region:{waypoint['id']}")
    for lid, layer in (config.get('layers') or {}).items():
        if layer.get('display') is not False:
            for key, node in (layer.get('nodes') or {}).items():
                links[node.get('loc')] = f'#{lid}:{key}'
    for ancestor in chain:
        if ancestor in links:
            if wants_map:
                return f'【地图】/maps/atlas.html{links[ancestor]}｜查点用 map where，更新见 docs/maps.md'
            return None
    if arrived and (ents or {}).get(loc):
        return '【地图】这处已抵达地点暂无地图条目。有已确认的公开点位或路程时，用 map add 登图（docs/maps.md）'
    if wants_map:
        return '【地图】/maps/atlas.html｜用 map where 查点、map route 查路；补图见 docs/maps.md'
    return None


def region_graph():
    """从 world/map.yaml 的 region 构建全图节点（pins、details、route_waypoints）与折线路网。"""
    cfg = map_config().get('region') or {}
    px_per_mile = float(cfg.get('px_per_mile') or 1.25)
    nodes = {}
    coord_nodes = {}
    for pid, p in (cfg.get('pins') or {}).items():
        at = p.get('at') or [0.0, 0.0]
        nodes[pid] = {
            'id': pid, 'name': p.get('name', pid), 'loc': p.get('loc'),
            'aliases': list(p.get('aliases') or []), 'kind': 'pin',
            'x': float(at[0]), 'y': float(at[1]), 'note': p.get('note', ''),
            'layer': p.get('layer'), 'target': p.get('target'),
        }
        coord_nodes[pid] = (float(at[0]), float(at[1]))
        for d in p.get('details') or []:
            did = f"{pid}:{d['id']}"
            nodes[did] = {
                'id': did, 'short_id': d['id'], 'parent': pid, 'parent_name': p.get('name', pid),
                'name': d.get('name', d['id']), 'loc': d.get('loc'),
                'aliases': list(d.get('aliases') or []), 'kind': 'detail',
                'x': float(at[0]), 'y': float(at[1]), 'note': d.get('note', ''),
                'layer': d.get('layer'), 'target': d.get('target'),
            }
    for w in cfg.get('route_waypoints') or []:
        wid = w['id']
        at = w.get('at') or [0.0, 0.0]
        nodes[wid] = {
            'id': wid, 'name': w.get('name', wid), 'loc': w.get('loc'),
            'aliases': list(w.get('aliases') or []), 'kind': 'waypoint',
            'x': float(at[0]), 'y': float(at[1]), 'note': w.get('note', ''),
        }
        coord_nodes[wid] = (float(at[0]), float(at[1]))

    def match_pt(pt):
        if not coord_nodes:
            return None
        best_id, best_xy = min(coord_nodes.items(), key=lambda kv: math.dist(kv[1], pt))
        return best_id if math.dist(best_xy, pt) <= 2.5 else None

    edges = []
    for r in cfg.get('routes') or []:
        if not isinstance(r, dict):
            continue
        pts = r.get('points') or []
        a = r.get('from') or r.get('a') or (match_pt(pts[0]) if pts else None)
        b = r.get('to') or r.get('b') or (match_pt(pts[-1]) if pts else None)
        if a not in nodes or b not in nodes or a == b:
            continue
        minutes = r.get('minutes')
        mi = r.get('distance_miles')
        if mi is None and minutes is None:
            continue  # 像素线位与直线距离不能代替沿路里程
        mi = float(mi) if mi is not None else float(minutes) * mapgen.MI_PER_MIN
        edges.append({
            'id': r.get('id', f'{a}-{b}'), 'name': r.get('name', ''),
            'a': a, 'b': b, 'mi': mi, 'min': minutes if minutes is not None else mi / mapgen.MI_PER_MIN,
            'src': str(r.get('source') or '费伦全图'), 'kind': r.get('kind', 'road'),
            'mode': r.get('mode', 'ground'), 'time_source': 'distance' if minutes is None else 'minutes',
            'straight_miles': r.get('straight_miles'),
        })
    return {'title': cfg.get('title', '费伦全图'), 'px_per_mile': px_per_mile, 'nodes': nodes, 'edges': edges}


def resolve_region(rg, term, aliases=None):
    """在费伦全图（pins、details、route_waypoints）里按名字/别名/loc/ID 检索。"""
    aliases = mapgen.entity_aliases() if aliases is None else aliases
    term = term.strip()
    exact, part = [], []
    for k, v in rg['nodes'].items():
        ns = names_of(v, aliases) | {k}
        if v.get('short_id'):
            ns.add(v['short_id'])
        if term in ns:
            exact.append(k)
        elif len(term) >= 2 and any(term in n for n in ns if not n.startswith('loc-')):
            part.append(k)
    return exact or part


def region_route(a, b):
    rg = region_graph()
    aliases = mapgen.entity_aliases()
    ra, rb = resolve_region(rg, a, aliases), resolve_region(rg, b, aliases)
    if not ra or not rb:
        return None
    connected = {e[k] for e in rg['edges'] if e['mode'] == 'ground' for k in ('a', 'b')}
    na = next((key for key in ra if key in connected), ra[0])
    nb = next((key for key in rb if key in connected), rb[0])
    A, B = rg['nodes'][na], rg['nodes'][nb]
    found = path(rg, na, nb)
    if not found:
        return None
    minutes, steps = found
    miles = sum(e['mi'] for e in steps)
    seq, cur = [], na
    for e in steps[:-1]:
        cur = e['b'] if e['a'] == cur else e['a']
        seq.append(cur)
    via = list(dict.fromkeys(rg['nodes'][k]['name'] for k in seq if rg['nodes'].get(k, {}).get('name')))[:4]
    time_sources = {e['time_source'] for e in steps}
    water = '；含水路，须乘船' if any(e['kind'] == 'water' for e in steps) else ''
    return (f"{A['name']} → {B['name']}（{rg['title']}）：{fmt_trip(minutes, miles, 'caravan', time_sources)}；"
            f"全图已登记路网" + (f"；经 {'、'.join(via)}" if via else '') + water)


def route(a, b):
    """甲到乙：同一张图上的路（记过的路程优先，没有就沿生成的城图或全图路网量）。返回一行，查不到返回 None。"""
    from . import travel as JV
    a, b = a.strip(), b.strip()
    explicit = JV.matching(a, b)
    if explicit:
        return '\n'.join(JV.describe(k) for k in explicit)
    g = graph()
    aliases = mapgen.entity_aliases()
    ra, rb = resolve(g, a, aliases), resolve(g, b, aliases)
    layers = [lid for lid, _ in ra if lid in {l2 for l2, _ in rb}]
    if not layers:
        return region_route(a, b)
    hl = here_layer(g)
    lid = hl if hl in layers else layers[0]
    L = g[lid]
    na = next(k for l2, k in ra if l2 == lid)
    nb = next(k for l2, k in rb if l2 == lid)
    A, B = L['nodes'][na], L['nodes'][nb]
    found = path(L, na, nb) if na != nb else (0.0, [])
    if found:
        minutes, steps = found
        miles = sum(e['mi'] for e in steps)
        time_sources = {e['time_source'] for e in steps}
        by_map = any(e['src'] == '图' for e in steps)
        srcs = sorted({e['src'] for e in steps if e['src'] != '图'})
        seq, cur = [], na
        for e in steps[:-1]:
            cur = e['b'] if e['a'] == cur else e['a']
            seq.append(cur)
        via = [L['nodes'][k]['name'] for k in seq if L['nodes'][k]['name'] and L['nodes'][k]['kind'] not in ('junction', 'slot')]
        via = list(dict.fromkeys(via))[:3]
        how = ('沿生成的城图量（说出口就照这个为准）' if by_map and not srcs else
               '记过的路程' + (f'（{"、".join(srcs[:4])}）' if srcs else '') + ('，有一段按图量' if by_map else ''))
        return (f"{A['name']} → {B['name']}（{L['title']}）：{fmt_trip(minutes, miles, L.get('pace'), time_sources)}；{how}"
                + (f"；经 {'、'.join(via)}" if via else ''))
    reg = region_route(a, b)
    if reg:
        return reg
    return f"{A['name']} → {B['name']}（{L['title']}）：没有已登记的地面路线"


def where(term):
    g = graph()
    aliases = mapgen.entity_aliases()
    hits = resolve(g, term, aliases)
    rg = region_graph()
    rhits = resolve_region(rg, term, aliases)
    out = []
    for lid, k in hits[:4]:
        L, v = g[lid], g[lid]['nodes'][k]
        if L.get('display') is False:
            if rhits:
                continue
            out.append(f"{v['name']}：旧地图已下架，相关地点资料见费伦全图；沿路距离用 map route 查询"
                       + (f"；{v['note']}" if v.get('note') else ''))
            continue
        named = [(math.dist((v['x'], v['y']), (w['x'], w['y'])), w['name']) for k2, w in L['nodes'].items()
                 if k2 != k and w['name'] and w['kind'] not in ('junction', 'slot')]
        near = '、'.join(f'{n}（直线约 {d:.2g} 英里）' for d, n in sorted(named)[:3])
        out.append(f"{v['name']}（{L['title']}，{k}）：坐标 {v['x']:.3f},{v['y']:.3f} 英里；挨着 {near}" + (f"；{v['note']}" if v.get('note') else ''))
    if out:
        return '\n'.join(out)
    if not rhits:
        return f'地图上没有“{term}”'
    scale = rg['px_per_mile']
    for k in rhits[:4]:
        v = rg['nodes'][k]
        if v['kind'] == 'detail':
            line = f"{v['name']}（{rg['title']}·{v['parent_name']}细项，{k}）"
            if v.get('layer'):
                line += f"；入口 #{v['layer']}"
            if v.get('note'):
                line += f"；{v['note']}"
            out.append(line)
            continue
        tag = f"{rg['title']}·途经点" if v['kind'] == 'waypoint' else rg['title']
        line = f"{v['name']}（{tag}，{k}）：像素 [{v['x']:.1f}, {v['y']:.1f}]"
        if v.get('layer'):
            line += f"；入口 #{v['layer']}"
        legs = []
        for e in rg['edges']:
            if e['mode'] == 'ground' and k in (e['a'], e['b']):
                other = rg['nodes'][e['b'] if e['a'] == k else e['a']]['name']
                label = '水路' if e['kind'] == 'water' else '沿路'
                legs.append(f"{other}（{label} {e['mi']:g} 英里）")
        if legs:
            line += f"；已连路段：{'、'.join(legs[:4])}"
        else:
            named = [(math.dist((v['x'], v['y']), (w['x'], w['y'])) / scale, w['name'])
                     for k2, w in rg['nodes'].items() if k2 != k and w['kind'] == 'pin' and w.get('name')]
            near = '、'.join(f'{n}（图上约 {d:.0f} 英里）' for d, n in sorted(named)[:3])
            if near:
                line += f"；邻近图钉：{near}"
        if v.get('note'):
            line += f"；{v['note']}"
        out.append(line)
    return '\n'.join(out)


def slots(lid=None, near=None):
    g = graph()
    if not g:
        return '没有地图图层（先建 world/map.yaml）'
    if not lid:
        slot_layers = [k for k, ly in g.items() if any(n.get('kind') == 'slot' for n in ly['nodes'].values())]
        if len(slot_layers) == 1:
            lid = slot_layers[0]
        elif slot_layers:
            return f'请指定城图名（可用空位图层：{"、".join(slot_layers)}）：map slots <图ID>'
        else:
            lid = next(iter(g))
    if lid not in g:
        return f'没有这张图：{lid}（有 {"、".join(g)}）'
    L = g[lid]
    used = {v.get('near') for v in L['nodes'].values()}
    free = [(k, v) for k, v in L['nodes'].items() if v['kind'] == 'slot' and k not in used]
    if not free:
        return f'{L["title"]}没有空位（这张图不是生成的，或者都用完了）'
    if near:
        hit = resolve({lid: L}, near)
        if hit:
            c = L['nodes'][hit[0][1]]
            free.sort(key=lambda kv: math.dist((kv[1]['x'], kv[1]['y']), (c['x'], c['y'])))
    rows = []
    for k, v in free[:12]:
        named = sorted((math.dist((v['x'], v['y']), (w['x'], w['y'])), w['name']) for w in L['nodes'].values()
                       if w['name'] and w['kind'] not in ('junction', 'slot'))[:2]
        rows.append(f"{k}  {v['name']}：挨着 {'、'.join(n for _, n in named)}")
    return f'{L["title"]}空位 {len(free)} 个' + (f'（按离{near}近排）' if near else '') + '：\n' + '\n'.join(rows)


def add(lid, nid, name, near, loc=None, aliases=None, note=None, tier=2, minutes=None, src='主持定'):
    """新地点挂到图上：near 写空位（slot-…）或已有的点；挂到已有的点要给 --min（几分钟路）。写 world/map.yaml。"""
    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap, CommentedSeq
    g = graph()
    if lid not in g:
        raise SystemExit(f'没有这张图：{lid}（有 {"、".join(g)}）')
    if not near:
        raise SystemExit(f'城图加点须用 --near 指定附近地点或空位（map slots {lid}）')
    L = g[lid]
    if nid in L['nodes']:
        raise SystemExit(f'{lid} 已经有 {nid}')
    if near not in L['nodes']:
        hit = resolve({lid: L}, near)
        if not hit:
            raise SystemExit(f'{lid} 上找不到 {near}（空位用 map slots {lid} 看）')
        near = hit[0][1]
    target = L['nodes'][near]
    if target['kind'] == 'slot' and any(v.get('near') == near for v in L['nodes'].values()):
        raise SystemExit(f'{near} 已经有地方了')
    if target['kind'] != 'slot' and minutes is None:
        raise SystemExit('挂到已有的点上要写 --min 几分钟（不然位置定不下来）；或者挑个空位：map slots ' + lid)
    y = YAML()
    y.width = 4096
    y.preserve_quotes = True
    doc = y.load(mapgen.MAP.read_text(encoding='utf-8'))
    layer = doc['layers'][lid]
    m = CommentedMap()
    m['name'] = name
    if loc:
        m['loc'] = loc
    if aliases:
        s = CommentedSeq(aliases)
        s.fa.set_flow_style()
        m['aliases'] = s
    m['near'] = near
    a = CommentedSeq([0, 0])
    a.fa.set_flow_style()
    m['anchor'] = a
    m['tier'] = tier
    if note:
        m['note'] = note
    m.fa.set_flow_style()
    layer['nodes'][nid] = m
    if minutes is not None:
        e = CommentedSeq([nid, near, f'{minutes}min', src])
        e.fa.set_flow_style()
        if layer.get('edges') is None:
            layer['edges'] = CommentedSeq()
        layer['edges'].append(e)
    save_map(y, doc)
    return f'已登记：{name} 挂在 {lid} 的 {target["name"] or near}；路程现在可以 map route 查\n{build_atlas()}'


def save_map(yaml_writer, data):
    buf = io.StringIO()
    yaml_writer.dump(data, buf)
    mapgen.write_map_file(mapgen.MAP, buf.getvalue())


def _parse_angle(direction):
    if direction is None:
        return None
    s = str(direction).strip().upper()
    if s in DIR_ANGLES:
        return DIR_ANGLES[s]
    raw = str(direction).strip()
    if raw in DIR_ANGLES:
        return DIR_ANGLES[raw]
    try:
        angle = float(raw)
        if math.isfinite(angle):
            return angle % 360.0
    except ValueError:
        pass
    raise SystemExit(f'方向 {direction!r} 不认识；用 N/NE/E/SE/S/SW/W/NW（或中文 北/东北/东…）或角度 0..360')


def add_region(nid, name, near=None, at=None, direction=None, miles=None, straight_miles=None,
               kind='pin', road='road', group=None, loc=None, aliases=None, note=None,
               src='主持定', layer=None, always=False):
    """在 world/map.yaml 的 region 下新增或更新 pin / waypoint / detail 及可选连接路段，并重生成 atlas.json。"""
    from ruamel.yaml import YAML
    from ruamel.yaml.comments import CommentedMap, CommentedSeq

    if kind not in ('pin', 'waypoint', 'detail'):
        raise SystemExit('--kind 只用 pin（默认，图钉）、waypoint（途经点）或 detail（挂在 --near 图钉弹窗下的细项）')
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', nid):
        raise SystemExit('点位 ID 用小写字母、数字和连字符')
    if road not in ('road', 'pack', 'water', 'none'):
        raise SystemExit('--road 只用 road（可通轻车）、pack（仅步行驮行）、water（船程）或 none（不画路）')
    if any(d is not None and (not math.isfinite(d) or d <= 0) for d in (miles, straight_miles)):
        raise SystemExit('--mi 和 --straight-mi 须为正数英里')
    rg = region_graph()
    near_id = None
    if near:
        hits = resolve_region(rg, near)
        if not hits:
            raise SystemExit(f'费伦全图上找不到参考点 {near!r}（先用 campaign map where 查）')
        references = {rg['nodes'][key].get('parent') or key for key in hits}
        if near in rg['nodes']:
            near_id = rg['nodes'][near].get('parent') or near
        elif len(references) == 1:
            near_id = references.pop()
        else:
            raise SystemExit(f'全图参考点 {near!r} 有多个结果，请用 map where 查 ID')
    if kind == 'detail':
        if not near_id or rg['nodes'][near_id]['kind'] != 'pin':
            raise SystemExit('登记 detail 细项必须用 --near 指定所属的全图主图钉（pin）')
    else:
        if nid in rg['nodes']:
            raise SystemExit(f'费伦全图已经有 {nid}')
        if at:
            try:
                parts = [float(x.strip()) for x in str(at).split(',')]
                if len(parts) != 2 or not all(map(math.isfinite, parts)):
                    raise ValueError
                xy = [round(parts[0], 2), round(parts[1], 2)]
            except ValueError:
                raise SystemExit('--at 写成 X,Y（全图像素坐标，如 3520.4,1962.6）')
        elif near_id and direction is not None and (miles is not None or straight_miles is not None):
            angle = math.radians(_parse_angle(direction))
            base = rg['nodes'][near_id]
            dist_mi = float(straight_miles if straight_miles is not None else miles)
            px = dist_mi * rg['px_per_mile']
            xy = [round(base['x'] + px * math.sin(angle), 2), round(base['y'] - px * math.cos(angle), 2)]
        else:
            raise SystemExit('全图新增点位须给 --at X,Y，或同时给 --near 参考点 --dir 方向（如 NE）--mi 英里数')

    y = YAML()
    y.width = 4096
    y.preserve_quotes = True
    doc = y.load(mapgen.MAP.read_text(encoding='utf-8'))
    reg = doc['region']
    if kind != 'detail' and (size := reg.get('size')) and not all(0 <= a <= b for a, b in zip(xy, size)):
        raise SystemExit(f'点位在底图范围 {size[0]}×{size[1]} 之外')

    def flow_seq(items):
        s = CommentedSeq(items)
        s.fa.set_flow_style()
        return s

    if kind == 'detail':
        pin_doc = reg['pins'][near_id]
        details = pin_doc.setdefault('details', CommentedSeq())
        if any(d.get('id') == nid for d in details):
            raise SystemExit(f'{near_id} 下已经有 detail {nid}')
        d = CommentedMap({'id': nid, 'name': name})
        if loc:
            d['loc'] = loc
        if aliases:
            d['aliases'] = flow_seq(aliases)
        if note:
            d['note'] = note
        if layer:
            d['layer'] = layer
        details.append(d)
    elif kind == 'waypoint':
        wps = reg.setdefault('route_waypoints', CommentedSeq())
        w = CommentedMap({'id': nid, 'name': name})
        if loc:
            w['loc'] = loc
        if aliases:
            w['aliases'] = flow_seq(aliases)
        w['at'] = flow_seq(xy)
        if note:
            w['note'] = note
        if not always:
            w['known_only'] = True
        wps.append(w)
    else:
        pins = reg.setdefault('pins', CommentedMap())
        p = CommentedMap({'name': name})
        if loc:
            p['loc'] = loc
        if aliases:
            p['aliases'] = flow_seq(aliases)
        p['at'] = flow_seq(xy)
        if always:
            p['always'] = True
        p['approx'] = True
        p['tier'] = 1
        p['min_zoom'] = -1
        if layer:
            p['layer'] = layer
        if note:
            p['note'] = note
        if src:
            p['placement_source'] = src
        pins[nid] = p

    route_msg = ''
    if kind in ('pin', 'waypoint') and near_id and miles is not None and road != 'none':
        rgroup = group or ('water' if road == 'water' else 'shared')
        base = rg['nodes'][near_id]
        rid = f'{near_id}-{nid}'
        routes = reg.setdefault('routes', CommentedSeq())
        if not any(isinstance(r, dict) and r.get('id') == rid for r in routes):
            p0 = [round(base['x'], 2), round(base['y'], 2)]
            pts = CommentedSeq([flow_seq(p0), flow_seq(xy)])
            rt = CommentedMap({
                'id': rid,
                'name': f"{base['name']}至{name}",
                'kind': road,
                'group': rgroup,
                'geometry': 'polyline',
                'from': near_id,
                'to': nid,
                'points': pts,
                'requires': flow_seq([near_id, nid]),
                'distance_miles': int(miles) if float(miles).is_integer() else float(miles),
            })
            if src:
                rt['source'] = src
            routes.append(rt)
            route_msg = f'，并连上路段 {rid}（{miles:g} 英里）'

    save_map(y, doc)
    where_desc = f"{near_id} 细项" if kind == 'detail' else f"像素 {xy}"
    return f'已登记到费伦全图：{name}（{nid}，{where_desc}）{route_msg}\n{build_atlas()}'


def build_atlas(fit=False):
    buf = io.StringIO()
    with redirect_stdout(buf):
        mapgen.main(['--fit'] if fit else [])
    return buf.getvalue().strip()


def floors_cmd(pid=None):
    if not FLOORS.exists():
        return '还没有登记楼层平面图（可用 map floor-set 添加）'
    data = json.loads(FLOORS.read_text(encoding='utf-8'))
    plans = data.get('plans') or {}
    if pid:
        pid = pid.removeprefix('floor-')
        if pid not in plans:
            raise SystemExit(f'没有这张平面图：{pid}（有 {"、".join(plans)}）')
        p = plans[pid]
        bad, lines = floorcheck.validate_plan(p)
        fl_desc = '、'.join(f"{fl['name']}（{len(fl.get('rooms') or [])} 处空间）" for fl in p.get('floors') or [])
        head = f"{pid}：{p.get('title', pid)}｜楼层：{fl_desc or '图纸模式'}｜说明：{p.get('note', '')}"
        return head + ('\n' + '\n'.join(lines) if lines else '') + (f'\n（通行检查未通过：{bad} 处）' if bad else '')
    rows = []
    for k, p in plans.items():
        fls = '、'.join(f"{fl['name']}({len(fl.get('rooms') or [])})" for fl in p.get('floors') or []) or 'SVG图纸'
        bad, lines = floorcheck.validate_plan(p)
        status = f'✗ {bad}处不通' if bad else f'✓ {len(lines)}条动线通过'
        rows.append(f"  floor-{k:<24} {p.get('title', k)}｜{fls}｜{status}")
    return f'楼层与据点平面图（共 {len(plans)} 张，网址 /maps/atlas.html#floor-图ID）：\n' + '\n'.join(rows)


def check_cmd(pid=None):
    bad, lines = floorcheck.check_all([pid.removeprefix('floor-')] if pid else None)
    out = '\n'.join(lines) if lines else '（无动线检查项）'
    if bad:
        raise SystemExit(out + f'\n平面图动线检查失败：{bad} 处走不通（过道须留足 2.4 尺净宽，门须与墙共线）')
    return out


def floor_set(pid, raw_text, link=None):
    """从标准输入读单张平面图（YAML 或 JSON），校验结构与 floorcheck 动线后写入 maps/floorplans.json。"""
    pid = pid.removeprefix('floor-').strip()
    if not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', pid):
        raise SystemExit('平面图 ID 用小写字母、数字和连字符（如 broken-fort）')
    if not (raw_text or '').strip():
        raise SystemExit('从标准输入传入平面图 YAML 或 JSON（含 title、note、floors、checks）')
    plan = read_patch(raw_text, '平面图')
    if not isinstance(plan.get('title'), str) or not plan['title'].strip():
        raise SystemExit('平面图须包含 title（标题）')
    plan.setdefault('floors', [])
    if not isinstance(plan['floors'], list) or not (plan['floors'] or plan.get('sheets')):
        raise SystemExit('平面图须包含 floors（楼层列表）或 sheets（SVG 图纸列表）')
    if sheets := plan.get('sheets'):
        if not isinstance(sheets, list) or any(
            not isinstance(sheet, dict) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', str(sheet.get('id', '')))
            or not isinstance(sheet.get('title'), str) or not re.fullmatch(r'/maps/studies/[\w.-]+\.svg', str(sheet.get('src', '')))
            or not (mapgen.ROOT / sheet['src'].lstrip('/')).is_file() for sheet in sheets
        ):
            raise SystemExit('图纸写成 {id, title, src: /maps/studies/文件.svg, note?}，文件须已存在')
        if len({sheet['id'] for sheet in sheets}) != len(sheets):
            raise SystemExit('同一平面图的图纸 ID 必须唯一')
    plan.setdefault('note', '')
    for fl in plan['floors']:
        if not isinstance(fl, dict) or not fl.get('name') or not isinstance(fl.get('rooms'), list):
            raise SystemExit('每层须包含 name（层名）与 rooms（空间列表）')
        fl.setdefault('dx', 0)
        for r in fl['rooms']:
            if not isinstance(r, dict) or not r.get('name') or not r.get('kind'):
                raise SystemExit(f"房间 {r!r} 须包含 name 与 kind（hall/room/pass/yard/street/cave/stair/loft/fixture/table/water）")
            if 'rect' not in r and 'poly' not in r:
                raise SystemExit(f"房间 {r['name']!r} 须有 rect: [x0, y0, x1, y1] 或 poly: [[x, y], ...]")
    try:
        bad, lines = floorcheck.validate_plan(plan)
    except (KeyError, TypeError, ValueError) as exc:
        raise SystemExit(f'平面图 {pid} 的动线或坐标格式不对：{exc}') from None
    if bad:
        raise SystemExit('\n'.join(lines) + f'\n平面图 {pid} 有 {bad} 条动线走不通，未写入 maps/floorplans.json')
    doc = json.loads(FLOORS.read_text(encoding='utf-8')) if FLOORS.exists() else {}
    doc.setdefault('plans', {})[pid] = plan
    linked_msg = ''
    if link:
        from ruamel.yaml import YAML
        y = YAML()
        y.width = 4096
        y.preserve_quotes = True
        mdoc = y.load(mapgen.MAP.read_text(encoding='utf-8'))
        pins = mdoc['region'].get('pins') or {}
        target_key = link.removeprefix('region:')
        if target_key in pins:
            targets = [pins[target_key]]
        else:
            targets = [d for key, pin in pins.items() for d in pin.get('details') or []
                       if target_key in (d['id'], f"{key}:{d['id']}")]
        if len(targets) != 1:
            raise SystemExit(f'全图链接 {link!r} 须对应一个图钉或细项；细项可用 图钉ID:细项ID')
        targets[0]['layer'] = f'floor-{pid}'
        linked_msg = f'，已挂接全图 {target_key} → #floor-{pid}'
    mapgen.write_map_file(FLOORS, json.dumps(doc, ensure_ascii=False, indent=1) + '\n')
    if link:
        save_map(y, mdoc)
        linked_msg += '\n' + build_atlas()
    return f"已更新平面图 floor-{pid}（{plan['title']}，{len(plan['floors'])} 层，{len(lines)} 条动线检查通过）{linked_msg}"


def read_patch(raw_text, label):
    try:
        data = yaml.safe_load(raw_text)
    except yaml.YAMLError as exc:
        raise SystemExit(f'{label} YAML/JSON 解析失败：{exc}') from None
    if not isinstance(data, dict):
        raise SystemExit(f'{label}输入须为 YAML/JSON 对象')
    return data


def _battle_vtt_path():
    return POSITIONS.parent / 'battle.dd2vtt'


def _load_json_safe(path: Path):
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except ValueError:
        return None


def _write_vtt_bundle(root: Path, vtt_doc: dict):
    vtt_path = _battle_vtt_path()
    vtt_path.parent.mkdir(parents=True, exist_ok=True)
    mapgen.write_map_file(vtt_path, json.dumps(vtt_doc, ensure_ascii=False, indent=1) + '\n')
    bg_url = dd2vtt.extract_bg(root, vtt_doc)
    return dd2vtt.vtt_meta(vtt_doc, bg_url)


def battle_cmd(clear=False, export_path=None, open_door=None, close_door=None):
    root = POSITIONS.parent.parent
    vtt_path = _battle_vtt_path()
    if export_path:
        vtt_doc = _load_json_safe(vtt_path)
        if not vtt_doc:
            raise SystemExit('maps/battle.dd2vtt 尚未生成，先用 map battle-set 生成或导入')
        pos_doc = _load_json_safe(POSITIONS) or {}
        vtt_doc = dd2vtt.sync_portals_in_vtt(vtt_doc, (pos_doc.get('vtt') or {}).get('portals'))
        out_p = Path(export_path).expanduser()
        out_p.parent.mkdir(parents=True, exist_ok=True)
        mapgen.write_map_file(out_p, json.dumps(vtt_doc, ensure_ascii=False, indent=1) + '\n')
        return f'已导出标准 .dd2vtt：{out_p}'
    if open_door is not None or close_door is not None:
        st = yaml.safe_load((mapgen.ROOT / 'state.yaml').read_text(encoding='utf-8')) or {}
        if (st.get('combat') or {}).get('active'):
            raise SystemExit('战斗中开关门请用 turn do door 编号 open|close')
        d = _load_json_safe(POSITIONS)
        if not d or not (d.get('vtt') or {}).get('portals'):
            raise SystemExit('当前战场地图没有登记门（portals）')
        idx = int(open_door) if open_door is not None else int(close_door or 0)
        closed = open_door is None
        portals = d['vtt']['portals']
        hit = next((p for p in portals if int(p.get('index', 0)) == idx), None)
        if not hit:
            raise SystemExit(f'找不到 #{idx} 门（共有 {len(portals)} 扇）')
        hit['closed'] = closed
        vtt_doc = _load_json_safe(vtt_path)
        if vtt_doc:
            vtt_doc = dd2vtt.sync_portals_in_vtt(vtt_doc, portals)
            mapgen.write_map_file(vtt_path, json.dumps(vtt_doc, ensure_ascii=False, indent=1) + '\n')
        mapgen.write_map_file(POSITIONS, json.dumps(d, ensure_ascii=False, indent=1) + '\n')
        return f"#{idx} 门已{'关闭' if closed else '打开'}"
    if clear:
        st = yaml.safe_load((mapgen.ROOT / 'state.yaml').read_text(encoding='utf-8')) or {}
        if (st.get('combat') or {}).get('active'):
            raise SystemExit('当前正在战斗中，不能清空战场地图')
        from .config import is_en
        en = is_en()
        scene = (st.get('scene') or {}).get('location_description') or (st.get('scene') or {}).get('location_id') or ('Out of combat' if en else '未进入战斗')
        vtt_doc = dd2vtt.build_vtt({'scene': scene, 'cols': 12, 'rows': 12, 'theme': 'stone', 'ambient': 'day'})
        vtt_meta = _write_vtt_bundle(root, vtt_doc)
        d = {'scale': 5, 'scene': scene, 'round': None, 'time': 'Out of combat' if en else '未进入战斗', 'tokens': [],
             'cols': 12, 'rows': 12, 'vtt': vtt_meta}
        mapgen.write_map_file(POSITIONS, json.dumps(d, ensure_ascii=False, indent=1) + '\n')
        return f'已清空 maps/positions.json 并重置 maps/battle.dd2vtt（当前场景：{scene}）'
    from .config import is_en
    en = is_en()
    if not POSITIONS.exists():
        return 'maps/positions.json has not been generated yet' if en else 'maps/positions.json 尚未生成'
    d = json.loads(POSITIONS.read_text(encoding='utf-8'))
    sep = ', ' if en else '、'
    toks = sep.join(f"{t['name']}@{t['cell']}" + (f"↑{t['alt']}" if t.get('alt') else '') for t in d.get('tokens') or []) or ('none' if en else '无')
    terr = sep.join(f"{k}({len(v)})" for k, v in (d.get('terrain') or {}).items() if v) or ('none' if en else '无')
    v = d.get('vtt') or {}
    vtt_line = ''
    if v:
        doors = sep.join(f"#{p.get('index', i + 1)}({('closed' if p.get('closed', True) else 'open') if en else ('关' if p.get('closed', True) else '开')})"
                         for i, p in enumerate(v.get('portals') or [])) or ('none' if en else '无')
        if en:
            vtt_line = (f"\n  dd2vtt: {v.get('file', 'maps/battle.dd2vtt')} | walls {len(v.get('walls') or [])}"
                        f" | doors {doors} | lights {len(v.get('lights') or [])}")
        else:
            vtt_line = (f"\n  dd2vtt：{v.get('file', 'maps/battle.dd2vtt')}｜墙段 {len(v.get('walls') or [])}"
                        f"｜门 {doors}｜光源 {len(v.get('lights') or [])}")
    if en:
        return (f"Battlemap (/maps/battle.html): {d.get('scene', '')} | {d.get('time', '')} | "
                f"{d.get('cols', 0)}x{d.get('rows', 0)} grid ({d.get('scale', 5)}ft/sq)\n"
                f"  Tokens: {toks}\n  Terrain: {terr}{vtt_line}")
    return (f"战场地图（/maps/battle.html）：{d.get('scene', '')}｜{d.get('time', '')}｜"
            f"{d.get('cols', 0)}×{d.get('rows', 0)} 格（{d.get('scale', 5)}尺/格）\n"
            f"  在场：{toks}\n  地形：{terr}{vtt_line}")


def battle_set(raw_text, *, vtt_path=None, image_path=None, floor_id=None, layer_name=None):
    """更新战场地图：支持直接导入 .dd2vtt、包装外部图片、从 floorplans.json 编译，或按 YAML/JSON 规格程序化生成 .dd2vtt。"""
    root = POSITIONS.parent.parent
    raw_stripped = (raw_text or '').strip()
    if not raw_stripped and not vtt_path and not image_path and not floor_id:
        raise SystemExit('传入 .dd2vtt（--vtt 文件）、平面图（--floor 图ID）、图片（--image 图文件）或标准输入 YAML/JSON')

    patch = {}
    raw_vtt = None
    if vtt_path:
        p = Path(vtt_path).expanduser()
        if not p.is_file():
            raise SystemExit(f'找不到 .dd2vtt 文件：{vtt_path}')
        raw_vtt = p.read_text(encoding='utf-8')
        if raw_stripped:
            patch = read_patch(raw_text, '战场地图')
    elif raw_stripped.startswith('{'):
        try:
            probe = json.loads(raw_stripped)
        except ValueError:
            probe = None
        if isinstance(probe, dict) and 'resolution' in probe and 'image' in probe:
            raw_vtt = probe
        else:
            patch = read_patch(raw_text, '战场地图')
    elif raw_stripped:
        patch = read_patch(raw_text, '战场地图')

    editable = ('scene', 'terrain', 'legend', 'note', 'offmap', 'cols', 'rows', 'tokens',
                'theme', 'ambient', 'rooms', 'walls', 'doors', 'portals', 'lights', 'objects', 'props', 'ppg', 'baked_lighting')
    if unknown := patch.keys() - set(editable):
        raise SystemExit('战场地图由引擎维护或未知字段：' + '、'.join(sorted(map(str, unknown))))
    if 'terrain' in patch and not isinstance(patch['terrain'], dict):
        raise SystemExit('terrain 须为地形类别到格子列表的字典')
    cell_re = re.compile(r'[A-Z]{1,3}[1-9]\d*')
    terrain_re = re.compile(r'[A-Z]{1,3}[1-9]\d*(?::[A-Z]{1,3}[1-9]\d*)?')

    def valid_cell(kind, cell):
        if isinstance(cell, str):
            return terrain_re.fullmatch(cell)
        return (kind == 'fire' and isinstance(cell, dict) and cell_re.fullmatch(str(cell.get('cell', '')))
                and all(type(cell.get(k)) in (int, float) and math.isfinite(cell[k]) and cell[k] >= 0 for k in ('bright', 'dim')))

    for kind, cells in patch.get('terrain', {}).items():
        if not isinstance(cells, list) or not all(valid_cell(kind, c) for c in cells):
            raise SystemExit(f'地形 {kind!r} 的格子列表格式不对（须如 ["C4", "A1:B6"]）')
    for k, limit in (('cols', 702), ('rows', None)):
        if k in patch and (type(patch[k]) is not int or patch[k] < 1 or (limit is not None and patch[k] > limit)):
            raise SystemExit(f'{k} 须为战场网格的正整数' + (f'（最大 {limit}）' if limit else ''))
    if 'tokens' in patch and (not isinstance(patch['tokens'], list) or any(
        not isinstance(t, dict) or not t.get('id') or not t.get('name') or not cell_re.fullmatch(str(t.get('cell', '')))
        for t in patch['tokens']
    )):
        raise SystemExit('tokens 须为含 id、name、cell 的列表（例如 {id: wagon, name: 货车, cell: C4}）')

    old = _load_json_safe(POSITIONS) or {}
    st = yaml.safe_load((mapgen.ROOT / 'state.yaml').read_text(encoding='utf-8')) or {}
    cb = st.get('combat') or {}
    loc_id = (st.get('scene') or {}).get('location_id') or ''
    loc_desc = (st.get('scene') or {}).get('location_description') or loc_id
    active = cb.get('active')
    if active or (loc_desc and old.get('prepared_for') == loc_desc):
        d = dict(old)
    else:
        from .config import is_en
        d = {'scale': 5, 'scene': loc_desc, 'round': None, 'time': 'Terrain Preview' if is_en() else '地形预览'}
    combat_ids = {e['id'] for e in cb.get('initiative_order') or []} if active else set()
    if any(t['id'] in combat_ids for t in patch.get('tokens', [])):
        raise SystemExit('参战者位置用 turn do pos / go 更新；tokens 仅填写公开旁观者和地物')

    geom_keys = {'cols', 'rows', 'theme', 'ambient', 'rooms', 'walls', 'doors', 'portals',
                 'lights', 'objects', 'props', 'terrain', 'ppg', 'baked_lighting'}
    vtt_doc = None
    if raw_vtt is not None:
        vtt_doc, _, _ = dd2vtt.parse_vtt(raw_vtt)
    elif floor_id:
        fid = floor_id.removeprefix('floor-').strip()
        plans = json.loads(read_text(FLOORS))['plans']
        if fid not in plans:
            raise SystemExit(f'没有平面图 {fid}（可选：{"、".join(plans)}）')
        vtt_doc = dd2vtt.from_floorplan(plans[fid], floor_name=layer_name, spec=patch)
    elif image_path:
        ip = Path(image_path).expanduser()
        if not ip.is_file():
            raise SystemExit(f'找不到图片文件：{image_path}')
        cols = int(patch.get('cols') or d.get('cols') or 16)
        rows = int(patch.get('rows') or d.get('rows') or 12)
        vtt_doc = dd2vtt.wrap_image(ip.read_bytes(), cols, rows, patch)
    elif (patch.keys() & geom_keys) or not d.get('vtt') or not _battle_vtt_path().exists():
        merged_spec = {
            'scene': patch.get('scene') or d.get('scene') or loc_desc,
            'cols': patch.get('cols') or d.get('cols') or 16,
            'rows': patch.get('rows') or d.get('rows') or 12,
            'terrain': patch['terrain'] if 'terrain' in patch else d.get('terrain') or {},
            **{k: v for k, v in patch.items() if k not in ('scene', 'cols', 'rows', 'terrain')},
        }
        vtt_doc = dd2vtt.build_vtt(merged_spec)

    d.update({k: v for k, v in patch.items() if k in ('scene', 'terrain', 'legend', 'note', 'offmap', 'cols', 'rows', 'tokens')})
    if 'tokens' in patch:
        from . import tokens as TK
        resolved = []
        for t in d.get('tokens') or []:
            item = dict(t)
            if not item.get('avatar'):
                av = TK.resolve_avatar(root, actor_id=item.get('id') or '', form=item.get('form') or '',
                                       card_name=item.get('kind') or '', name=item.get('name') or '',
                                       creature_type=item.get('type') or '')
                if av:
                    item['avatar'] = av
            resolved.append(item)
        d['tokens'] = resolved
    if vtt_doc is not None:
        vtt_meta = _write_vtt_bundle(root, vtt_doc)
        d['vtt'] = vtt_meta
        d['cols'] = int(round(vtt_meta['size']['x']))
        d['rows'] = int(round(vtt_meta['size']['y']))
        if not d.get('scene'):
            d['scene'] = loc_desc or Path(vtt_path).stem if vtt_path else '战场地图'
    if active:
        from .clock import clock
        from .combat import map_json
        d.pop('prepared_for', None)
        d = map_json(dict(st, _clock=clock(st).split(' ')[-1]), d)
    elif loc_desc:
        d['prepared_for'] = loc_desc
    d.setdefault('tokens', [])
    d.setdefault('cols', 16)
    d.setdefault('rows', 12)
    mapgen.write_map_file(POSITIONS, json.dumps(d, ensure_ascii=False, indent=1) + '\n')
    from .config import is_en
    v = d.get('vtt') or {}
    if is_en():
        return (f"Updated battlemap (.dd2vtt: {d.get('cols')}x{d.get('rows')} grid, "
                f"{len(v.get('walls') or [])} walls, {len(v.get('portals') or [])} doors, "
                f"{len(v.get('lights') or [])} lights, {len(d.get('tokens') or [])} tokens)")
    return (f"已更新战场地图（.dd2vtt：{d.get('cols')}×{d.get('rows')} 格，"
            f"墙段 {len(v.get('walls') or [])}，门 {len(v.get('portals') or [])}，光源 {len(v.get('lights') or [])}，"
            f"在场：{len(d.get('tokens') or [])} 个）")


def cmd(a):
    if a.action == 'route':
        a_, _, b_ = ' '.join(a.args).replace('→', '>').partition('>')
        if not b_:
            raise SystemExit('写成：map route 甲>乙')
        return route(a_, b_) or f'{a_} 和 {b_} 不在同一张地图上（或地图上还没有）；先查 world/routes.md'
    if a.action == 'where':
        if not a.args:
            raise SystemExit('写成：map where 地点名')
        return where(' '.join(a.args))
    if a.action == 'slots':
        return slots(a.args[0] if a.args else None, a.near)
    if a.action == 'add':
        if len(a.args) < 3:
            raise SystemExit(
                '写成：\n'
                '  全图：map add region 新点ID 名字 --near 参考图钉 --dir NE --mi 18 [--loc loc-…] [--road road|pack|water|none] [--layer floor-…] [--note …] [--src E####]\n'
                '  城图：map add 图ID 新点ID 名字 --near 空位或点 [--min N --src E####] [--loc loc-…] [--alias 别名 …] [--note …]'
            )
        lid, nid, name = a.args[0], a.args[1], a.args[2]
        if lid in ('region', 'faerun', '全图'):
            return add_region(
                nid, name, near=a.near, at=getattr(a, 'at', None),
                direction=getattr(a, 'dir', None), miles=getattr(a, 'mi', None),
                straight_miles=getattr(a, 'straight_mi', None),
                kind=getattr(a, 'kind', None) or 'pin',
                road=getattr(a, 'road', None) or 'road',
                group=getattr(a, 'group', None),
                loc=a.loc, aliases=a.alias, note=a.note,
                src=a.src or '主持定', layer=getattr(a, 'layer', None),
                always=bool(getattr(a, 'always', False)),
            )
        return add(lid, nid, name, a.near, loc=a.loc, aliases=a.alias, note=a.note,
                   minutes=a.min, src=a.src or '主持定')
    if a.action == 'build':
        return build_atlas(fit=bool(getattr(a, 'fit', False)))
    if a.action == 'floors':
        return floors_cmd(a.args[0] if a.args else None)
    if a.action == 'check':
        return check_cmd(a.args[0] if a.args else None)
    if a.action == 'floor-set':
        if not a.args:
            raise SystemExit('写成：map floor-set 图ID [--link 全图pinID] <<\'EOF\' ... EOF')
        return floor_set(a.args[0], sys.stdin.read(), link=getattr(a, 'link', None))
    if a.action == 'battle':
        return battle_cmd(
            clear=bool(getattr(a, 'clear', False)),
            export_path=getattr(a, 'export', None),
            open_door=getattr(a, 'open', None),
            close_door=getattr(a, 'close', None),
        )
    if a.action == 'battle-set':
        raw = '' if (getattr(a, 'vtt', None) or getattr(a, 'floor', None) or getattr(a, 'image', None)) and sys.stdin.isatty() else sys.stdin.read()
        return battle_set(
            raw,
            vtt_path=getattr(a, 'vtt', None),
            image_path=getattr(a, 'image', None),
            floor_id=getattr(a, 'floor', None),
            layer_name=getattr(a, 'layer', None),
        )
    raise SystemExit('map route|where|slots|add|build|floors|check|floor-set|battle|battle-set')
