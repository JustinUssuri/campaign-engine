"""Standard Universal VTT (.dd2vtt) parser, procedural generator, floorplan compiler, and image cache manager.

Everything flows through the standard Universal VTT (`format: 0.2`) JSON model:
- Importing an external `.dd2vtt` validates and normalizes coordinates to 0-based grid squares `[0..cols, 0..rows]`.
- Generating from structured YAML/JSON (`scene`, `theme`, `rooms`, `walls`, `doors`, `terrain`, `lights`) or from
  `maps/floorplans.json` synthesizes a painted top-down PNG with 2D occluded lighting + standard `.dd2vtt` metadata.
- Wrapping an external raster image (`--image`) produces a standard `.dd2vtt` container with grid & vector metadata.
- Extracting `image` to `maps/battle_bg.<ext>` keeps `maps/positions.json` tiny for 2-second polling in `battle.html`.
"""
import base64
import hashlib
import io
import json
import math
import re
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

from . import floorcheck

FORMAT_VERSION = 0.2
DEFAULT_PPG = 72
CELL_RE = re.compile(r'^([A-Z]{1,3})([1-9]\d*)$')

THEMES = {
    'stone': {'base': (54, 56, 62), 'alt': (44, 46, 52), 'mortar': (28, 30, 35), 'grain': 9},
    'cobble': {'base': (64, 62, 58), 'alt': (52, 50, 47), 'mortar': (30, 29, 27), 'grain': 11},
    'wood': {'base': (88, 63, 42), 'alt': (74, 52, 34), 'mortar': (36, 24, 15), 'grain': 8},
    'mud': {'base': (68, 56, 44), 'alt': (56, 46, 36), 'mortar': (36, 29, 22), 'grain': 12},
    'sand': {'base': (138, 118, 84), 'alt': (122, 102, 71), 'mortar': (94, 78, 54), 'grain': 10},
    'grass': {'base': (52, 74, 44), 'alt': (42, 62, 36), 'mortar': (30, 45, 26), 'grain': 12},
    'rug': {'base': (106, 42, 40), 'alt': (86, 32, 31), 'mortar': (148, 112, 58), 'grain': 6},
    'water': {'base': (30, 62, 84), 'alt': (24, 52, 72), 'mortar': (54, 96, 120), 'grain': 6},
    'deep': {'base': (18, 38, 56), 'alt': (14, 30, 46), 'mortar': (32, 62, 86), 'grain': 5},
}

AMBIENTS = {
    'night': (92, 104, 134),
    'indoor': (102, 108, 128),
    'dim': (135, 138, 152),
    'day': (242, 238, 228),
}

FLOOR_TO_THEME = {
    'hall': 'stone', 'room': 'wood', 'pass': 'stone',
    'yard': 'mud', 'street': 'cobble', 'cave': 'stone',
}


def parse_cell(cell):
    """Parse 'C4' -> (x1, y1) 1-based grid ints."""
    m = CELL_RE.fullmatch(str(cell).strip())
    if not m:
        raise SystemExit(f'格子格式不对（应如 C4）：{cell}')
    x = 0
    for ch in m.group(1):
        x = x * 26 + ord(ch) - 64
    return x, int(m.group(2))


def expand_cells(items):
    """Expand ['C4', 'A1:B3'] into 1-based (x, y) tuples."""
    out = []
    for item in items or []:
        if isinstance(item, dict) and 'cell' in item:
            out.append(parse_cell(item['cell']))
        elif isinstance(item, str) and ':' in item:
            a, b = (parse_cell(p) for p in item.split(':', 1))
            for x in range(min(a[0], b[0]), max(a[0], b[0]) + 1):
                for y in range(min(a[1], b[1]), max(a[1], b[1]) + 1):
                    out.append((x, y))
        elif isinstance(item, str):
            out.append(parse_cell(item))
    return out


def _detect_ext(raw_bytes):
    if raw_bytes.startswith(b'\x89PNG\r\n\x1a\n'):
        return 'png'
    if raw_bytes.startswith(b'RIFF') and raw_bytes[8:12] == b'WEBP':
        return 'webp'
    if raw_bytes.startswith(b'\xff\xd8\xff'):
        return 'jpg'
    return 'png'


def decode_image(image_str):
    """Decode base64 (or data URI) image string to (bytes, ext)."""
    if not isinstance(image_str, str) or not image_str.strip():
        raise SystemExit('.dd2vtt 缺少 image 字段')
    payload = image_str.strip()
    if payload.startswith('data:'):
        _, _, payload = payload.partition(',')
    try:
        raw = base64.b64decode(payload, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise SystemExit(f'.dd2vtt 的 image base64 解码失败：{exc}') from None
    if len(raw) < 16:
        raise SystemExit('.dd2vtt 的 image 内容为空或损坏')
    return raw, _detect_ext(raw)


def _norm_pt(pt, ox, oy):
    return {'x': round(float(pt['x']) - ox, 4), 'y': round(float(pt['y']) - oy, 4)}


def _norm_color(c, default='f0a04b'):
    if not c:
        return default
    s = str(c).strip().lstrip('#')
    if len(s) == 8:  # RRGGBBAA / AARRGGBB -> keep RGB hex
        s = s[:6]
    return s if re.fullmatch(r'[0-9a-fA-F]{6}', s) else default


def _hex_rgb(c, default=(240, 160, 75)):
    h = _norm_color(c, '')
    if not h:
        return default
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def parse_vtt(raw):
    """Parse and validate a standard .dd2vtt dict or JSON text, returning normalized dict."""
    if isinstance(raw, Path):
        raw = raw.read_text(encoding='utf-8')
    data = json.loads(raw) if isinstance(raw, str) else dict(raw)
    if not isinstance(data, dict):
        raise SystemExit('.dd2vtt 顶层须为 JSON 对象')
    res = data.get('resolution')
    if not isinstance(res, dict) or not isinstance(res.get('map_size'), dict):
        raise SystemExit('.dd2vtt 缺少 resolution.map_size')
    size = res['map_size']
    sx, sy = float(size.get('x', 0)), float(size.get('y', 0))
    ppg = int(res.get('pixels_per_grid') or DEFAULT_PPG)
    if sx <= 0 or sy <= 0 or ppg <= 0:
        raise SystemExit('.dd2vtt 的 map_size 和 pixels_per_grid 须大于 0')
    origin = res.get('map_origin') or {'x': 0.0, 'y': 0.0}
    ox, oy = float(origin.get('x', 0.0)), float(origin.get('y', 0.0))
    raw_bytes, ext = decode_image(data.get('image'))

    def norm_chains(chains):
        out = []
        for ch in chains or []:
            pts = [_norm_pt(p, ox, oy) for p in ch if isinstance(p, dict) and 'x' in p and 'y' in p]
            if len(pts) >= 2:
                out.append(pts)
        return out

    portals = []
    for idx, p in enumerate(data.get('portals') or []):
        if not isinstance(p, dict):
            continue
        bounds = [_norm_pt(b, ox, oy) for b in (p.get('bounds') or []) if isinstance(b, dict)]
        if len(bounds) < 2:
            continue
        pos = _norm_pt(p['position'], ox, oy) if isinstance(p.get('position'), dict) else {
            'x': round((bounds[0]['x'] + bounds[1]['x']) / 2, 4),
            'y': round((bounds[0]['y'] + bounds[1]['y']) / 2, 4),
        }
        portals.append({
            'index': idx + 1,
            'position': pos,
            'bounds': bounds[:2],
            'rotation': float(p.get('rotation') or 0.0),
            'closed': bool(p.get('closed', True)),
            'freestanding': bool(p.get('freestanding', False)),
        })

    lights = []
    for lt in data.get('lights') or []:
        if not isinstance(lt, dict) or not isinstance(lt.get('position'), dict):
            continue
        lights.append({
            'position': _norm_pt(lt['position'], ox, oy),
            'range': max(0.5, float(lt.get('range') or 4.0)),
            'intensity': max(0.05, float(lt.get('intensity') or 0.8)),
            'color': _norm_color(lt.get('color'), 'f0a04b'),
            'shadows': bool(lt.get('shadows', True)),
        })

    env_in = data.get('environment') or {}
    env = {
        'baked_lighting': bool(env_in.get('baked_lighting', False)),
        'ambient_light': _norm_color(env_in.get('ambient_light'), '1a2030'),
    }

    normalized = {
        'format': float(data.get('format') or FORMAT_VERSION),
        'resolution': {
            'map_origin': {'x': 0.0, 'y': 0.0},
            'map_size': {'x': sx, 'y': sy},
            'pixels_per_grid': ppg,
        },
        'line_of_sight': norm_chains(data.get('line_of_sight')),
        'objects_line_of_sight': norm_chains(data.get('objects_line_of_sight')),
        'portals': portals,
        'environment': env,
        'lights': lights,
        'image': data['image'],
    }
    return normalized, raw_bytes, ext


def vtt_meta(vtt, bg_url):
    """Build lightweight vtt metadata block for maps/positions.json (no base64 blob)."""
    res = vtt['resolution']
    return {
        'format': vtt.get('format', FORMAT_VERSION),
        'file': 'maps/battle.dd2vtt',
        'bg': bg_url,
        'pixels_per_grid': res['pixels_per_grid'],
        'origin': res['map_origin'],
        'size': res['map_size'],
        'walls': vtt.get('line_of_sight') or [],
        'objects': vtt.get('objects_line_of_sight') or [],
        'portals': vtt.get('portals') or [],
        'lights': vtt.get('lights') or [],
        'environment': vtt.get('environment') or {'baked_lighting': True, 'ambient_light': '1a2030'},
    }


def write_bytes_atomic(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f'.{path.name}.tmp'
    tmp.write_bytes(data)
    tmp.replace(path)


def extract_bg(root: Path, vtt_or_text):
    """Decode `image` from a .dd2vtt doc/text into maps/battle_bg.<ext> and return cache-busted URL."""
    doc = json.loads(vtt_or_text) if isinstance(vtt_or_text, str) else vtt_or_text
    raw_bytes, ext = decode_image(doc.get('image'))
    digest = hashlib.sha256(raw_bytes).hexdigest()[:10]
    maps_dir = root / 'maps'
    maps_dir.mkdir(parents=True, exist_ok=True)
    target = maps_dir / f'battle_bg.{ext}'
    for old in maps_dir.glob('battle_bg.*'):
        if old.name != target.name:
            old.unlink(missing_ok=True)
    if not target.exists() or hashlib.sha256(target.read_bytes()).hexdigest()[:10] != digest:
        write_bytes_atomic(target, raw_bytes)
    return f'/maps/battle_bg.{ext}?v={digest}'


# ---------- Procedural texture & top-down renderer ----------
def _rng(seed_text):
    seed = int.from_bytes(hashlib.sha256(seed_text.encode('utf-8')).digest()[:4], 'little')
    return np.random.default_rng(seed)


def _texture(w, h, theme_name, ppg, seed_text='bg'):
    spec = THEMES.get(theme_name) or THEMES['stone']
    rng = _rng(f'{seed_text}:{theme_name}:{w}x{h}')
    base = np.array(spec['base'], dtype=np.float32)
    alt = np.array(spec['alt'], dtype=np.float32)
    mortar = np.array(spec['mortar'], dtype=np.float32)
    arr = np.broadcast_to(base, (h, w, 3)).copy()

    # Macro organic variation using coarse random grid bilinearly upscaled
    cw, ch = max(4, w // max(12, ppg // 3)), max(4, h // max(12, ppg // 3))
    coarse = rng.uniform(0.0, 1.0, (ch, cw)).astype(np.float32)
    macro = np.asarray(Image.fromarray((coarse * 255).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR),
                       dtype=np.float32) / 255.0
    arr = arr * (1.0 - macro[..., None] * 0.55) + alt * (macro[..., None] * 0.55)

    if theme_name in ('stone', 'cobble'):
        tile = max(14, ppg // (2 if theme_name == 'stone' else 3))
        yy, xx = np.mgrid[0:h, 0:w]
        row_idx = yy // tile
        x_off = (row_idx % 2) * (tile // 2)
        col_idx = (xx + x_off) // tile
        cell_hash = ((row_idx * 73856093) ^ (col_idx * 19349663)) & 255
        tone = (cell_hash.astype(np.float32) / 255.0 - 0.5) * 18.0
        arr += tone[..., None]
        seam = ((yy % tile) < 2) | (((xx + x_off) % tile) < 2)
        arr[seam] = arr[seam] * 0.45 + mortar * 0.55
    elif theme_name == 'wood':
        plank_h = max(8, ppg // 5)
        yy, xx = np.mgrid[0:h, 0:w]
        p_idx = yy // plank_h
        joint_x = (xx + ((p_idx * 37) % max(24, ppg))) % max(48, ppg * 2)
        p_hash = ((p_idx * 83492791) ^ ((xx // max(48, ppg * 2)) * 2971215073)) & 255
        arr += ((p_hash.astype(np.float32) / 255.0 - 0.5) * 16.0)[..., None]
        # Subtle plank streaks
        streak = np.sin(yy * 0.45 + p_idx * 1.7) * 3.0
        arr += streak[..., None]
        seam = (yy % plank_h == 0) | (joint_x < 2)
        arr[seam] = arr[seam] * 0.35 + mortar * 0.65
    elif theme_name in ('water', 'deep'):
        yy, xx = np.mgrid[0:h, 0:w]
        ripple = (np.sin(xx * 0.08 + yy * 0.05) + np.cos(xx * 0.05 - yy * 0.09)) * 5.0
        arr += ripple[..., None]
    elif theme_name == 'sand':
        yy, xx = np.mgrid[0:h, 0:w]
        dune = np.sin(xx * 0.03 + yy * 0.025) * 8.0
        arr += dune[..., None]
    elif theme_name == 'rug':
        border = min(w, h) // 10
        if border >= 4:
            arr[:border, :] = arr[:border, :] * 0.4 + mortar * 0.6
            arr[-border:, :] = arr[-border:, :] * 0.4 + mortar * 0.6
            arr[:, :border] = arr[:, :border] * 0.4 + mortar * 0.6
            arr[:, -border:] = arr[:, -border:] * 0.4 + mortar * 0.6

    grain = rng.normal(0.0, spec['grain'], (h, w, 1)).astype(np.float32)
    arr = np.clip(arr + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(arr, mode='RGB')


def _seg_intersect_ray(ox, oy, dx, dy, ax, ay, bx, by):
    """Ray (ox,oy)+t*(dx,dy) vs segment (ax,ay)-(bx,by); return t > 0 or None."""
    sx, sy = bx - ax, by - ay
    denom = dx * sy - dy * sx
    if abs(denom) < 1e-9:
        return None
    qpx, qpy = ax - ox, ay - oy
    t = (qpx * sy - qpy * sx) / denom
    u = (qpx * dy - qpy * dx) / denom
    if t > 1e-4 and -1e-4 <= u <= 1.0 + 1e-4:
        return t
    return None


def _light_mask(cols, rows, scale, light, occluders):
    """Compute soft 2D visibility polygon + radial light mask in pixel space."""
    w, h = int(round(cols * scale)), int(round(rows * scale))
    lx, ly = light['position']['x'], light['position']['y']
    rad = float(light['range'])
    angles = []
    for (ax, ay), (bx, by) in occluders:
        for px, py in ((ax, ay), (bx, by)):
            if (px - lx) ** 2 + (py - ly) ** 2 <= (rad + 2.0) ** 2:
                ang = math.atan2(py - ly, px - lx)
                angles.extend((ang - 0.002, ang, ang + 0.002))
    for k in range(96):
        angles.append(-math.pi + 2 * math.pi * k / 96.0)
    angles.sort()

    poly_pts = []
    for ang in angles:
        dx, dy = math.cos(ang), math.sin(ang)
        best = rad + 1.5
        if light.get('shadows', True):
            for (ax, ay), (bx, by) in occluders:
                t = _seg_intersect_ray(lx, ly, dx, dy, ax, ay, bx, by)
                if t is not None and t < best:
                    best = t
        poly_pts.append(((lx + dx * best) * scale, (ly + dy * best) * scale))

    vis = Image.new('L', (w, h), 0)
    if len(poly_pts) >= 3:
        ImageDraw.Draw(vis).polygon(poly_pts, fill=255)
    vis = vis.filter(ImageFilter.GaussianBlur(radius=max(2, int(scale * 0.22))))

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    dist = np.hypot(xx - lx * scale, yy - ly * scale) / (rad * scale)
    falloff = np.clip(1.0 - dist, 0.0, 1.0) ** 1.65 * float(light.get('intensity', 0.8))
    vis_arr = np.asarray(vis, dtype=np.float32) / 255.0
    return np.clip(falloff * vis_arr, 0.0, 1.2)


def _apply_lighting(img: Image.Image, cols, rows, ppg, lights, occluders, ambient_name):
    w, h = img.size
    amb_rgb = np.array(AMBIENTS.get(ambient_name, AMBIENTS['indoor']), dtype=np.float32) / 255.0
    lw, lh = max(64, w // 3), max(64, h // 3)
    scale = lw / cols
    light_map = np.broadcast_to(amb_rgb, (lh, lw, 3)).copy()
    bloom = np.zeros((lh, lw, 3), dtype=np.float32)

    for lt in lights:
        mask = _light_mask(cols, rows, scale, lt, occluders)
        col = np.array(_hex_rgb(lt.get('color')), dtype=np.float32) / 255.0
        contrib = mask[..., None] * col * 1.15
        light_map = np.maximum(light_map, np.minimum(1.35, light_map * 0.35 + contrib))
        bloom += (mask ** 2.4)[..., None] * col * 0.18

    lm_full = np.asarray(
        Image.fromarray(np.clip(light_map / 1.35 * 255, 0, 255).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR),
        dtype=np.float32,
    ) / 255.0 * 1.35
    bl_full = np.asarray(
        Image.fromarray(np.clip(bloom * 255, 0, 255).astype(np.uint8)).resize((w, h), Image.Resampling.BILINEAR),
        dtype=np.float32,
    )
    arr = np.asarray(img, dtype=np.float32)
    lit = np.clip(arr * lm_full + bl_full, 0, 255).astype(np.uint8)
    return Image.fromarray(lit, mode='RGB')


def _draw_prop(img: Image.Image, kind, cx, cy, ppg, seed):
    rng = _rng(f'{kind}:{cx}:{cy}:{seed}')
    overlay = Image.new('RGBA', img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    r = ppg * 0.42
    if kind == 'cliff':
        d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(20, 16, 14, 110))
        pts = []
        for k in range(8):
            ang = 2 * math.pi * k / 8.0 + rng.uniform(-0.2, 0.2)
            rr = r * rng.uniform(0.75, 1.0)
            pts.append((cx + math.cos(ang) * rr, cy + math.sin(ang) * rr))
        d.polygon(pts, fill=(84, 72, 66, 255), outline=(36, 30, 27, 255))
        inner = [(cx + (px - cx) * 0.55 - 2, cy + (py - cy) * 0.55 - 2) for px, py in pts]
        d.polygon(inner, fill=(108, 94, 86, 255))
    elif kind == 'wagon':
        w0, h0 = ppg * 0.44, ppg * 0.34
        d.rounded_rectangle((cx - w0 + 3, cy - h0 + 4, cx + w0 + 3, cy + h0 + 4), radius=6, fill=(12, 10, 8, 120))
        d.rounded_rectangle((cx - w0, cy - h0, cx + w0, cy + h0), radius=5, fill=(116, 82, 48, 255), outline=(42, 28, 16, 255), width=2)
        d.rounded_rectangle((cx - w0 * 0.8, cy - h0 * 0.85, cx + w0 * 0.8, cy + h0 * 0.85), radius=5, fill=(205, 190, 155, 255), outline=(90, 74, 52, 255))
        for rx in (-w0 * 0.4, 0, w0 * 0.4):
            d.line((cx + rx, cy - h0 * 0.85, cx + rx, cy + h0 * 0.85), fill=(155, 140, 110, 255), width=2)
        for wx in (-w0 * 0.65, w0 * 0.65):
            for wy in (-h0 - 2, h0 - 2):
                d.rectangle((cx + wx - 4, cy + wy, cx + wx + 4, cy + wy + 4), fill=(36, 28, 22, 255))
    elif kind == 'mule':
        d.ellipse((cx - r * 0.7, cy - r * 0.35 + 3, cx + r * 0.6, cy + r * 0.45 + 3), fill=(15, 12, 10, 100))
        d.ellipse((cx - r * 0.65, cy - r * 0.38, cx + r * 0.55, cy + r * 0.38), fill=(138, 118, 96, 255), outline=(56, 44, 34, 255))
        d.ellipse((cx + r * 0.38, cy - r * 0.25, cx + r * 0.88, cy + r * 0.22), fill=(128, 108, 86, 255), outline=(56, 44, 34, 255))
        d.rectangle((cx - r * 0.35, cy - r * 0.45, cx + r * 0.15, cy + r * 0.45), fill=(96, 68, 44, 255))
    elif kind == 'boat':
        pts = [(cx - r, cy), (cx - r * 0.55, cy - r * 0.55), (cx + r * 0.6, cy - r * 0.5),
               (cx + r * 1.05, cy), (cx + r * 0.6, cy + r * 0.5), (cx - r * 0.55, cy + r * 0.55)]
        d.polygon(pts, fill=(118, 82, 50, 255), outline=(44, 28, 16, 255))
        for bx in (-r * 0.35, 0, r * 0.35):
            d.line((cx + bx, cy - r * 0.42, cx + bx, cy + r * 0.42), fill=(86, 58, 34, 255), width=3)
    elif kind in ('fire', 'hearth'):
        if kind == 'hearth':
            d.rounded_rectangle((cx - r, cy - r, cx + r, cy + r), radius=6, fill=(76, 72, 70, 255), outline=(34, 32, 32, 255), width=2)
        else:
            for k in range(7):
                ang = 2 * math.pi * k / 7.0
                sx, sy = cx + math.cos(ang) * r * 0.55, cy + math.sin(ang) * r * 0.55
                d.ellipse((sx - 5, sy - 5, sx + 5, sy + 5), fill=(92, 86, 80, 255), outline=(36, 32, 30, 255))
        d.line((cx - r * 0.45, cy - r * 0.25, cx + r * 0.45, cy + r * 0.25), fill=(72, 42, 22, 255), width=5)
        d.line((cx - r * 0.45, cy + r * 0.25, cx + r * 0.45, cy - r * 0.25), fill=(58, 34, 18, 255), width=5)
        d.ellipse((cx - r * 0.36, cy - r * 0.36, cx + r * 0.36, cy + r * 0.36), fill=(240, 128, 36, 235))
        d.ellipse((cx - r * 0.2, cy - r * 0.2, cx + r * 0.2, cy + r * 0.2), fill=(255, 228, 138, 255))
    elif kind == 'table':
        d.rounded_rectangle((cx - r * 0.8 + 3, cy - r * 0.6 + 4, cx + r * 0.8 + 3, cy + r * 0.6 + 4), radius=4, fill=(12, 10, 8, 120))
        d.rounded_rectangle((cx - r * 0.8, cy - r * 0.6, cx + r * 0.8, cy + r * 0.6), radius=4, fill=(134, 90, 52, 255), outline=(48, 30, 18, 255), width=2)
    elif kind == 'bed':
        d.rectangle((cx - r * 0.8 + 3, cy - r * 0.55 + 3, cx + r * 0.8 + 3, cy + r * 0.55 + 3), fill=(12, 10, 8, 115))
        d.rectangle((cx - r * 0.8, cy - r * 0.55, cx + r * 0.8, cy + r * 0.55), fill=(104, 68, 42, 255), outline=(42, 26, 16, 255), width=2)
        d.rectangle((cx - r * 0.65, cy - r * 0.42, cx + r * 0.35, cy + r * 0.42), fill=(164, 72, 64, 255))
        d.rounded_rectangle((cx + r * 0.35, cy - r * 0.36, cx + r * 0.68, cy + r * 0.36), radius=3, fill=(224, 214, 194, 255))
    elif kind == 'pillar':
        d.ellipse((cx - r * 0.72 + 4, cy - r * 0.72 + 4, cx + r * 0.72 + 4, cy + r * 0.72 + 4), fill=(10, 10, 12, 130))
        d.ellipse((cx - r * 0.7, cy - r * 0.7, cx + r * 0.7, cy + r * 0.7), fill=(118, 116, 114, 255), outline=(38, 38, 40, 255), width=2)
        d.ellipse((cx - r * 0.45, cy - r * 0.45, cx + r * 0.45, cy + r * 0.45), fill=(142, 140, 138, 255))
    elif kind == 'tree':
        d.ellipse((cx - r * 1.15 + 6, cy - r * 1.15 + 6, cx + r * 1.15 + 6, cy + r * 1.15 + 6), fill=(10, 14, 8, 110))
        for dx, dy, rad, col in [(0, 0, r * 1.1, (44, 78, 38, 250)), (-r * 0.3, -r * 0.25, r * 0.75, (58, 98, 48, 240)),
                                 (r * 0.25, -r * 0.15, r * 0.65, (68, 110, 54, 235))]:
            d.ellipse((cx + dx - rad, cy + dy - rad, cx + dx + rad, cy + dy + rad), fill=col, outline=(26, 44, 22, 180))
    elif kind in ('crate', 'barrel'):
        if kind == 'barrel':
            d.ellipse((cx - r * 0.52 + 3, cy - r * 0.52 + 3, cx + r * 0.52 + 3, cy + r * 0.52 + 3), fill=(12, 10, 8, 110))
            d.ellipse((cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5), fill=(128, 88, 50, 255), outline=(44, 30, 18, 255), width=2)
            d.ellipse((cx - r * 0.32, cy - r * 0.32, cx + r * 0.32, cy + r * 0.32), outline=(66, 68, 72, 255), width=2)
        else:
            d.rectangle((cx - r * 0.5 + 3, cy - r * 0.5 + 3, cx + r * 0.5 + 3, cy + r * 0.5 + 3), fill=(12, 10, 8, 110))
            d.rectangle((cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5), fill=(132, 96, 56, 255), outline=(46, 32, 18, 255), width=2)
            d.line((cx - r * 0.5, cy - r * 0.5, cx + r * 0.5, cy + r * 0.5), fill=(76, 52, 28, 255), width=2)
    img.alpha_composite(overlay) if img.mode == 'RGBA' else img.paste(overlay, (0, 0), overlay)


def _wall_points(raw_wall):
    pts = []
    for p in raw_wall or []:
        if isinstance(p, dict) and 'x' in p and 'y' in p:
            pts.append({'x': float(p['x']), 'y': float(p['y'])})
        elif isinstance(p, (list, tuple)) and len(p) >= 2:
            pts.append({'x': float(p[0]), 'y': float(p[1])})
    return pts


def _portal_record(raw_door, idx):
    if isinstance(raw_door, dict):
        b = raw_door.get('bounds') or raw_door.get('line') or []
        pts = _wall_points(b)
        closed = bool(raw_door.get('closed', True))
        freestanding = bool(raw_door.get('freestanding', False))
    else:
        pts = _wall_points(raw_door)
        closed = True
        freestanding = False
    if len(pts) < 2:
        return None
    a, b = pts[0], pts[1]
    return {
        'index': idx,
        'position': {'x': round((a['x'] + b['x']) / 2, 4), 'y': round((a['y'] + b['y']) / 2, 4)},
        'bounds': [a, b],
        'rotation': round(math.atan2(b['y'] - a['y'], b['x'] - a['x']), 4),
        'closed': closed,
        'freestanding': freestanding,
    }


def build_vtt(spec: dict):
    """Synthesize a complete standard .dd2vtt (format 0.2) dict from a structured battlemap spec."""
    cols = int(spec.get('cols') or 16)
    rows = int(spec.get('rows') or 12)
    ppg = int(spec.get('ppg') or spec.get('pixels_per_grid') or DEFAULT_PPG)
    ppg = max(32, min(256, ppg))
    theme = str(spec.get('theme') or 'stone').lower()
    if theme not in THEMES:
        theme = 'stone'
    rooms = spec.get('rooms') or []
    walls_in = [_wall_points(w) for w in (spec.get('walls') or []) if len(_wall_points(w)) >= 2]
    objs_in = [_wall_points(w) for w in (spec.get('objects') or []) if len(_wall_points(w)) >= 2]
    portals = []
    for raw_d in (spec.get('portals') or spec.get('doors') or []):
        rec = _portal_record(raw_d, len(portals) + 1)
        if rec:
            portals.append(rec)

    terrain = spec.get('terrain') or {}
    lights = []
    for lt in spec.get('lights') or []:
        if not isinstance(lt, dict):
            continue
        if 'cell' in lt:
            gx, gy = parse_cell(lt['cell'])
            pos = {'x': gx - 0.5, 'y': gy - 0.5}
        elif isinstance(lt.get('position'), dict):
            pos = {'x': float(lt['position']['x']), 'y': float(lt['position']['y'])}
        elif 'x' in lt and 'y' in lt:
            pos = {'x': float(lt['x']), 'y': float(lt['y'])}
        else:
            continue
        lights.append({
            'position': pos,
            'range': max(1.0, float(lt.get('range') or 6.0)),
            'intensity': max(0.1, float(lt.get('intensity') or 0.9)),
            'color': _norm_color(lt.get('color'), 'f0a04b'),
            'shadows': bool(lt.get('shadows', True)),
        })

    # Convert fire terrain entries into warm flickering lights too
    fire_cells = []
    for f in terrain.get('fire') or []:
        if isinstance(f, dict) and f.get('cell'):
            gx, gy = parse_cell(f['cell'])
            fire_cells.append((gx, gy))
            rng_ft = float(f.get('bright', 20)) + float(f.get('dim', 20))
            lights.append({
                'position': {'x': gx - 0.5, 'y': gy - 0.5},
                'range': max(2.0, rng_ft / 5.0),
                'intensity': 0.95,
                'color': _norm_color(f.get('color'), 'f0a04b'),
                'shadows': True,
            })
        elif isinstance(f, str):
            for gx, gy in expand_cells([f]):
                fire_cells.append((gx, gy))
                lights.append({'position': {'x': gx - 0.5, 'y': gy - 0.5}, 'range': 6.0, 'intensity': 0.9,
                               'color': 'f0a04b', 'shadows': True})

    ambient = str(spec.get('ambient') or '').lower()
    if ambient not in AMBIENTS:
        ambient = 'indoor' if (rooms or walls_in) else ('night' if lights else 'day')

    # Compile room outlines into walls with door gaps if rooms are provided
    if rooms:
        room_walls_in = []
        door_segs = [[(p['bounds'][0]['x'], p['bounds'][0]['y']), (p['bounds'][1]['x'], p['bounds'][1]['y'])] for p in portals]
        for rm in rooms:
            if rm.get('kind') in ('fixture', 'table'):
                continue
            pts = floorcheck.poly(rm)
            room_walls_in.extend(floorcheck.walls([{'kind': rm.get('kind', 'room'), 'poly': pts}], door_segs))
        for a, b in room_walls_in:
            walls_in.append([{'x': round(a[0], 4), 'y': round(a[1], 4)}, {'x': round(b[0], 4), 'y': round(b[1], 4)}])

    # Render raster map
    w, h = cols * ppg, rows * ppg
    seed_key = str(spec.get('scene') or f'{cols}x{rows}')
    canvas = _texture(w, h, theme, ppg, seed_key).convert('RGBA')

    # Fill room floor materials with inner shadow
    for idx, rm in enumerate(rooms):
        rkind = rm.get('kind', 'room')
        pts = [(px * ppg, py * ppg) for px, py in floorcheck.poly(rm)]
        if len(pts) < 3:
            continue
        if rkind in ('fixture', 'table'):
            d = ImageDraw.Draw(canvas)
            d.polygon(pts, fill=(124, 84, 48, 255), outline=(42, 28, 16, 255))
            if rkind == 'fixture':
                objs_in.append([{'x': round(px / ppg, 4), 'y': round(py / ppg, 4)} for px, py in pts + [pts[0]]])
            continue
        ftheme = rm.get('floor') or FLOOR_TO_THEME.get(rkind, 'wood')
        tex = _texture(w, h, ftheme, ppg, f'{seed_key}:rm{idx}').convert('RGBA')
        mask = Image.new('L', (w, h), 0)
        ImageDraw.Draw(mask).polygon(pts, fill=255)
        canvas = Image.composite(tex, canvas, mask)

    # Paint cell-based floor terrains (water, deep, rug)
    for tname in ('water', 'deep', 'rug'):
        cells = expand_cells(terrain.get(tname))
        if not cells:
            continue
        tex = _texture(w, h, tname, ppg, f'{seed_key}:{tname}').convert('RGBA')
        mask = Image.new('L', (w, h), 0)
        md = ImageDraw.Draw(mask)
        for gx, gy in cells:
            md.rectangle(((gx - 1) * ppg, (gy - 1) * ppg, gx * ppg, gy * ppg), fill=255)
        canvas = Image.composite(tex, canvas, mask)
        if tname in ('water', 'deep'):
            shore = Image.new('RGBA', (w, h), (0, 0, 0, 0))
            sd = ImageDraw.Draw(shore)
            cset = set(cells)
            for gx, gy in cells:
                x0, y0, x1, y1 = (gx - 1) * ppg, (gy - 1) * ppg, gx * ppg, gy * ppg
                for dx, dy, edge in ((-1, 0, (x0, y0, x0, y1)), (1, 0, (x1, y0, x1, y1)),
                                     (0, -1, (x0, y0, x1, y0)), (0, 1, (x0, y1, x1, y1))):
                    if (gx + dx, gy + dy) not in cset:
                        sd.line(edge, fill=(138, 182, 200, 110), width=max(2, ppg // 18))
            canvas.alpha_composite(shore)

    # Paint props
    for kind in ('boat', 'cliff', 'wagon', 'mule', 'table', 'bed', 'pillar', 'tree', 'crate', 'barrel', 'hearth'):
        for gx, gy in expand_cells(terrain.get(kind)):
            _draw_prop(canvas, kind, (gx - 0.5) * ppg, (gy - 0.5) * ppg, ppg, seed_key)
    for gx, gy in fire_cells:
        _draw_prop(canvas, 'fire', (gx - 0.5) * ppg, (gy - 0.5) * ppg, ppg, seed_key)
    for prop in spec.get('props') or []:
        if isinstance(prop, dict) and prop.get('cell') and prop.get('kind'):
            gx, gy = parse_cell(prop['cell'])
            _draw_prop(canvas, prop['kind'], (gx - 0.5) * ppg, (gy - 0.5) * ppg, ppg, seed_key)

    # Draw architectural walls (drop shadow + stone/timber stroke)
    wall_layer = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wall_layer)
    wall_w = max(5, ppg // 8)
    for chain in walls_in:
        pts = [(p['x'] * ppg, p['y'] * ppg) for p in chain]
        s_pts = [(px + 4, py + 4) for px, py in pts]
        wd.line(s_pts, fill=(10, 10, 14, 130), width=wall_w + 4, joint='curve')
        wd.line(pts, fill=(32, 30, 34, 255), width=wall_w + 2, joint='curve')
        wd.line(pts, fill=(96, 92, 98, 255), width=max(3, wall_w - 2), joint='curve')
    for p in portals:
        a, b = p['bounds']
        ax, ay, bx, by = a['x'] * ppg, a['y'] * ppg, b['x'] * ppg, b['y'] * ppg
        for jx, jy in ((ax, ay), (bx, by)):
            wd.ellipse((jx - 4, jy - 4, jx + 4, jy + 4), fill=(120, 92, 62, 255), outline=(36, 26, 18, 255))
    canvas.alpha_composite(wall_layer)

    # Apply 2D occluded lighting pass
    occluders = []
    for chain in walls_in + objs_in:
        for a, b in zip(chain, chain[1:]):
            occluders.append(((a['x'], a['y']), (b['x'], b['y'])))
    for p in portals:
        if p.get('closed', True):
            a, b = p['bounds']
            occluders.append(((a['x'], a['y']), (b['x'], b['y'])))

    rgb = canvas.convert('RGB')
    baked = False
    if ambient != 'day' or lights:
        rgb = _apply_lighting(rgb, cols, rows, ppg, lights, occluders, ambient)
        baked = True

    buf = io.BytesIO()
    rgb.save(buf, format='PNG', optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode('ascii')
    amb_hex = '{:02x}{:02x}{:02x}'.format(*AMBIENTS[ambient])

    return {
        'format': FORMAT_VERSION,
        'resolution': {
            'map_origin': {'x': 0.0, 'y': 0.0},
            'map_size': {'x': float(cols), 'y': float(rows)},
            'pixels_per_grid': ppg,
        },
        'line_of_sight': walls_in,
        'objects_line_of_sight': objs_in,
        'portals': portals,
        'environment': {'baked_lighting': baked, 'ambient_light': amb_hex},
        'lights': lights,
        'image': b64,
    }


def wrap_image(raw_bytes: bytes, cols: int, rows: int, spec: dict | None = None):
    """Wrap an external raster map (PNG/WebP/JPG) into a standard .dd2vtt container."""
    spec = spec or {}
    im = Image.open(io.BytesIO(raw_bytes))
    ppg = int(spec.get('ppg') or max(16, round(im.width / cols)))
    walls_in = [_wall_points(w) for w in (spec.get('walls') or []) if len(_wall_points(w)) >= 2]
    objs_in = [_wall_points(w) for w in (spec.get('objects') or []) if len(_wall_points(w)) >= 2]
    portals = []
    for raw_d in (spec.get('portals') or spec.get('doors') or []):
        rec = _portal_record(raw_d, len(portals) + 1)
        if rec:
            portals.append(rec)
    lights = []
    for lt in spec.get('lights') or []:
        if isinstance(lt, dict) and 'cell' in lt:
            gx, gy = parse_cell(lt['cell'])
            lights.append({'position': {'x': gx - 0.5, 'y': gy - 0.5},
                           'range': float(lt.get('range') or 6.0),
                           'intensity': float(lt.get('intensity') or 0.8),
                           'color': _norm_color(lt.get('color'), 'f0a04b'),
                           'shadows': bool(lt.get('shadows', True))})
    b64 = base64.b64encode(raw_bytes).decode('ascii')
    return {
        'format': FORMAT_VERSION,
        'resolution': {
            'map_origin': {'x': 0.0, 'y': 0.0},
            'map_size': {'x': float(cols), 'y': float(rows)},
            'pixels_per_grid': ppg,
        },
        'line_of_sight': walls_in,
        'objects_line_of_sight': objs_in,
        'portals': portals,
        'environment': {'baked_lighting': bool(spec.get('baked_lighting', True)),
                        'ambient_light': _norm_color(spec.get('ambient_light'), '1a2030')},
        'lights': lights,
        'image': b64,
    }


def from_floorplan(plan: dict, floor_name: str | None = None, spec: dict | None = None):
    """Compile a floorplans.json floor entry (in feet) into a standard .dd2vtt (5 ft/grid)."""
    floors = plan.get('floors') or []
    if not floors:
        raise SystemExit('该平面图没有 floors 结构（只有 SVG 图纸）')
    fl = next((f for f in floors if not floor_name or f.get('name') == floor_name), None)
    if not fl:
        raise SystemExit(f'找不到楼层：{floor_name}')
    rooms = fl.get('rooms') or []
    if not rooms:
        raise SystemExit(f'楼层 {fl.get("name")} 没有房间')
    all_pts = [p for rm in rooms for p in floorcheck.poly(rm)]
    min_x, min_y = min(p[0] for p in all_pts), min(p[1] for p in all_pts)
    max_x, max_y = max(p[0] for p in all_pts), max(p[1] for p in all_pts)
    ox, oy = math.floor(min_x / 5.0) - 1, math.floor(min_y / 5.0) - 1
    cols = max(8, math.ceil(max_x / 5.0) - ox + 1)
    rows = max(8, math.ceil(max_y / 5.0) - oy + 1)

    grid_rooms = []
    lights = []
    for rm in rooms:
        pts = [(round(px / 5.0 - ox, 4), round(py / 5.0 - oy, 4)) for px, py in floorcheck.poly(rm)]
        grid_rooms.append({'name': rm.get('name', ''), 'kind': rm.get('kind', 'room'), 'poly': pts})
        if rm.get('kind') in ('hall', 'room') and pts:
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            span = max(max(p[0] for p in pts) - min(p[0] for p in pts),
                       max(p[1] for p in pts) - min(p[1] for p in pts))
            lights.append({'x': round(cx, 3), 'y': round(cy, 3), 'range': max(3.5, span * 0.8),
                           'intensity': 0.85, 'color': 'f0a04b', 'shadows': True})

    grid_doors = []
    for d in fl.get('doors') or []:
        if len(d) >= 2:
            grid_doors.append([[round(d[0][0] / 5.0 - ox, 4), round(d[0][1] / 5.0 - oy, 4)],
                               [round(d[1][0] / 5.0 - ox, 4), round(d[1][1] / 5.0 - oy, 4)]])

    merged = dict(spec or {})
    merged.setdefault('scene', f"{plan.get('title', '平面')}·{fl.get('name', '')}".strip('·'))
    merged.setdefault('cols', cols)
    merged.setdefault('rows', rows)
    merged.setdefault('theme', 'stone')
    merged.setdefault('ambient', 'indoor')
    merged['rooms'] = grid_rooms
    merged['doors'] = grid_doors
    if not merged.get('lights'):
        merged['lights'] = lights
    return build_vtt(merged)


def sync_portals_in_vtt(vtt: dict, portals_state: list | None):
    """Apply live open/closed states from combat/positions onto a .dd2vtt dict."""
    if not portals_state or not isinstance(vtt, dict):
        return vtt
    out = dict(vtt)
    by_idx = {int(p.get('index', i + 1)): bool(p.get('closed', True)) for i, p in enumerate(portals_state)}
    updated = []
    for i, p in enumerate(vtt.get('portals') or []):
        item = dict(p)
        idx = int(item.get('index', i + 1))
        if idx in by_idx:
            item['closed'] = by_idx[idx]
        updated.append(item)
    out['portals'] = updated
    return out
