"""战斗格子几何（2026-10-24 玩家批“以位置为准”，计划 maintenance/plan-combat-geo.md）：格子、占格、距离、直线路径。
纯计算，不碰存档。5 尺一格，斜着走也算一格（SRD p.13）；高度写在格子后面（J14@30，尺），也按 5 尺一格算。
量两个生物的距离：数两边占格之间隔几格（相邻＝5 尺），各轴取最大（SRD p.13 Ranges）。"""
import math
import re

SIZE = {'微型': 1, '小型': 1, '中型': 1, '大型': 2, '巨型': 3, '超巨型': 4}
EN_SIZE = {'tiny': '微型', 'small': '小型', 'medium': '中型', 'large': '大型', 'huge': '巨型', 'gargantuan': '超巨型'}
CELL = re.compile(r'^([A-Z]{1,3})(\d{1,4})(?:@(\d+))?$')


def parse(cell):
    """'J14@30' → (x, y, z)，以格计：列 A=1，行照写，高度尺数 ÷ 5。"""
    m = CELL.match(str(cell).strip())
    if not m:
        raise SystemExit(f'格子写成 C4 或 C4@30（@ 后面是离地高度，尺）：{cell}')
    alt = int(m.group(3) or 0)
    if alt % 5:
        raise SystemExit(f'高度按 5 尺一格写：{cell}')
    x = 0
    for ch in m.group(1):
        x = x * 26 + ord(ch) - 64
    return x, int(m.group(2)), alt // 5


def name(p):
    """(x, y, z) → 'J14@30'。"""
    x, y, z = p
    if x < 1 or y < 1:
        raise SystemExit('走出了地图的左边或上边（A 列、第 1 行以外没有格子）：开打落格时离边留出余地')
    s = ''
    while x:
        x, r = divmod(x - 1, 26)
        s = chr(65 + r) + s
    return f'{s}{y}' + (f'@{z * 5}' if z else '')


def flat(cell):
    """'J14@30' → ('J14', 30)：地图上画的格子和高度。"""
    p = parse(cell)
    return name((p[0], p[1], 0)), p[2] * 5


def squares(size):
    return SIZE.get(size or '中型', 1)


def box(p, size):
    """占格：左上（低）角 p，体型几格见方（长宽高一样）。"""
    n = squares(size)
    return p[0], p[1], p[2], p[0] + n - 1, p[1] + n - 1, p[2] + n - 1


def gap(a, b):
    """两个占格之间隔几格：相邻 1，重叠 0。"""
    return max(max(b[i] - a[i + 3], a[i] - b[i + 3], 0) for i in range(3))


def feet(a, b):
    return gap(a, b) * 5


def overlap(a, b):
    return all(a[i] <= b[i + 3] and b[i] <= a[i + 3] for i in range(3))


def _round(v):
    return int(math.floor(v + 0.5))


def line(a, b):
    """a → b 一步一格的直线（三维，每步每轴最多挪一格；步数＝各轴差的最大值）；不含起点。"""
    d = [b[i] - a[i] for i in range(3)]
    n = max(abs(v) for v in d)
    return [tuple(a[i] + _round(d[i] * k / n) for i in range(3)) for k in range(1, n + 1)]


def center(p, size):
    h = (squares(size) - 1) / 2
    return p[0] + h, p[1] + h, p[2] + h


def heading(a, sa, b, sb, steps, away=False):
    """从 a（体型 sa）朝 b（体型 sb）的方向（away 就背着它）走 steps 格的终点：方向取两边中心连线，主轴走满 steps。"""
    ca, cb = center(a, sa), center(b, sb)
    d = [(ca[i] - cb[i]) if away else (cb[i] - ca[i]) for i in range(3)]
    m = max(abs(v) for v in d)
    if m == 0:
        raise SystemExit('两边在同一处，分不出方向：写目的格子')
    end = [a[i] + _round(d[i] * steps / m) for i in range(3)]
    end[2] = max(0, end[2])
    return tuple(end)


# ---------- 2D .dd2vtt 墙体、门与视线几何（0-based 网格坐标：A1 占据 [0,1]×[0,1]）----------
_EPS = 1e-7


def _orient(a, b, c):
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_seg(a, b, p):
    return (min(a[0], b[0]) - _EPS <= p[0] <= max(a[0], b[0]) + _EPS
            and min(a[1], b[1]) - _EPS <= p[1] <= max(a[1], b[1]) + _EPS)


def seg_intersect(a1, a2, b1, b2):
    """2D 闭线段相交判定（含端点/角点碰撞）。"""
    if (max(a1[0], a2[0]) + _EPS < min(b1[0], b2[0]) or max(b1[0], b2[0]) + _EPS < min(a1[0], a2[0])
            or max(a1[1], a2[1]) + _EPS < min(b1[1], b2[1]) or max(b1[1], b2[1]) + _EPS < min(a1[1], a2[1])):
        return False
    o1, o2 = _orient(a1, a2, b1), _orient(a1, a2, b2)
    o3, o4 = _orient(b1, b2, a1), _orient(b1, b2, a2)
    if ((o1 > _EPS and o2 < -_EPS) or (o1 < -_EPS and o2 > _EPS)) and ((o3 > _EPS and o4 < -_EPS) or (o3 < -_EPS and o4 > _EPS)):
        return True
    if abs(o1) <= _EPS and _on_seg(a1, a2, b1):
        return True
    if abs(o2) <= _EPS and _on_seg(a1, a2, b2):
        return True
    if abs(o3) <= _EPS and _on_seg(b1, b2, a1):
        return True
    if abs(o4) <= _EPS and _on_seg(b1, b2, a2):
        return True
    return False


def vtt_blockers(vtt, *, include_walls=True, include_objects=True, include_portals=True):
    """从 vtt 元数据提取当前生效的 2D 阻挡线段列表：[((x1,y1), (x2,y2)), ...]。"""
    if not vtt:
        return []
    segs = []
    chains = []
    if include_walls:
        chains.extend(vtt.get('walls') or vtt.get('line_of_sight') or [])
    if include_objects:
        chains.extend(vtt.get('objects') or vtt.get('objects_line_of_sight') or [])
    for ch in chains:
        for a, b in zip(ch, ch[1:]):
            segs.append(((float(a['x']), float(a['y'])), (float(b['x']), float(b['y']))))
    if include_portals:
        for p in vtt.get('portals') or []:
            if p.get('closed', True) and len(p.get('bounds') or []) >= 2:
                a, b = p['bounds'][0], p['bounds'][1]
                segs.append(((float(a['x']), float(a['y'])), (float(b['x']), float(b['y']))))
    return segs


def box_blocked(p, size, segments):
    """占格内部是否穿过墙体（允许紧贴外边缘，不允许跨墙或压墙）。"""
    if not segments:
        return False
    n = squares(size)
    x0, y0 = p[0] - 1.0 + 0.05, p[1] - 1.0 + 0.05
    x1, y1 = p[0] - 1.0 + n - 0.05, p[1] - 1.0 + n - 0.05
    edges = (((x0, y0), (x1, y0)), ((x1, y0), (x1, y1)), ((x1, y1), (x0, y1)), ((x0, y1), (x0, y0)))
    for sa, sb in segments:
        if (x0 <= sa[0] <= x1 and y0 <= sa[1] <= y1) or (x0 <= sb[0] <= x1 and y0 <= sb[1] <= y1):
            return True
        if any(seg_intersect(sa, sb, ea, eb) for ea, eb in edges):
            return True
    return False


def step_blocked(cur, nxt, size, segments):
    """从 cur 走到相邻 nxt 这一步，是否穿过任何墙体或关着的门。"""
    if not segments:
        return False
    n = squares(size)
    for dx in range(n):
        for dy in range(n):
            c1 = (cur[0] + dx - 0.5, cur[1] + dy - 0.5)
            c2 = (nxt[0] + dx - 0.5, nxt[1] + dy - 0.5)
            if any(seg_intersect(c1, c2, sa, sb) for sa, sb in segments):
                return True
    return box_blocked(nxt, size, segments)


def _sample_points(p, size):
    n = squares(size)
    x0, y0 = p[0] - 1.0, p[1] - 1.0
    x1, y1 = x0 + n, y0 + n
    cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
    pad = 0.15
    return [(cx, cy), (x0 + pad, y0 + pad), (x1 - pad, y0 + pad), (x0 + pad, y1 - pad), (x1 - pad, y1 - pad)]


def has_los(a_pos, a_size, b_pos, b_size, segments):
    """检查视线与遮蔽：(visible, cover_note)。全被挡返回 (False, '全遮蔽')。"""
    if not segments:
        return True, None
    pts_a = _sample_points(a_pos, a_size)
    pts_b = _sample_points(b_pos, b_size)
    center_clear = not any(seg_intersect(pts_a[0], pts_b[0], sa, sb) for sa, sb in segments)
    clear_rays, total_rays = 0, 0
    for pa in pts_a[1:]:
        for pb in pts_b[1:]:
            total_rays += 1
            if not any(seg_intersect(pa, pb, sa, sb) for sa, sb in segments):
                clear_rays += 1
    if center_clear and clear_rays == total_rays:
        return True, None
    if center_clear or clear_rays > 0:
        return True, '掩护'
    return False, '全遮蔽'
