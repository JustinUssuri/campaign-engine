"""Two-layer battlemap token resolution and asset generator.

Layer 1: Specific character / form / monster tokens (`maps/tokens/actors/`, `maps/tokens/monsters/`).
Layer 2: High-contrast fantasy SVG creature-type emblems (`maps/tokens/types/*.svg`) covering all 15 SRD types.
"""
import re
from pathlib import Path

from .store import ROOT

CREATURE_TYPES = (
    'aberration', 'beast', 'celestial', 'construct', 'dragon',
    'elemental', 'fey', 'fiend', 'giant', 'humanoid',
    'monstrosity', 'ooze', 'plant', 'swarm', 'undead',
)

ZH_TYPE_KEYWORDS = (
    ('beast', ('翼龙',)),
    ('dragon', ('龙', '双足飞龙', '亚龙', '雏龙')),
    ('undead', ('骷髅', '僵尸', '幽灵', '食尸鬼', '吸血鬼', '巫妖', '木乃伊', '亡灵', '怨灵', '阴影')),
    ('fiend', ('魔鬼', '恶魔', '魅魔', '炼狱', '小魔鬼', '夜魔')),
    ('celestial', ('天使', '神使', '天界')),
    ('elemental', ('元素', '火精', '水精', '气灵', '土灵', '魔蝠')),
    ('construct', ('魔像', '构装', '机关', '活铠', '盾卫')),
    ('aberration', ('夺心魔', '眼魔', '异怪', '食腐虫', '史拉蟾')),
    ('fey', ('精类', '树精', '鬼婆', '皮克精', '林精')),
    ('giant', ('巨人', '食人魔', '巨魔', '双头巨人')),
    ('ooze', ('软泥', '胶冻', '史莱姆')),
    ('plant', ('树人', '枯枝怪', '蕈人', '植物')),
    ('swarm', ('虫群', '鼠群', '鸦群', '蝠群', '集群')),
    ('monstrosity', ('怪兽', '蝎狮', '狮鹫', '枭熊', '石化蜥', '美杜莎', '牛头人', '狼人', '蛇怪')),
    ('beast', ('狼', '熊', '鳄', '虎', '豹', '狮', '鹰', '鸦', '蝙蝠', '蜘蛛', '蝎', '蛇', '翼龙', '马', '骡', '驴', '狗', '猪', '鼠', '野兽', '巨蟹')),
    ('humanoid', ('人', '精灵', '矮人', '半身人', '龙裔', '提夫林', '兽人', '地精', '豺狼人', '狗头人', '打手', '头目', '探子', '卫兵', '盗贼', '刺客', '法师', '牧师', '骑士', '平民', '水手', '工头', '强盗')),
)

ZH_CARD_SLUGS = (
    ('双足飞龙', 'wyvern'),
    ('翼龙', 'pteranodon'),
    ('巨型蝙蝠', 'giant-bat'),
    ('巨蝠', 'giant-bat'),
    ('蝙蝠', 'bat'),
    ('巨蝎', 'giant-scorpion'),
    ('食尸鬼', 'ghoul'),
    ('妖鬼', 'ghast'),
    ('骷髅', 'skeleton'),
    ('僵尸', 'zombie'),
    ('黑熊', 'black-bear'),
    ('棕熊', 'brown-bear'),
    ('恐狼', 'dire-wolf'),
    ('冬狼', 'winter-wolf'),
    ('狼人', 'werewolf'),
    ('狼', 'wolf'),
    ('枭熊', 'owlbear'),
    ('狮鹫', 'griffon'),
    ('蝎狮', 'manticore'),
    ('眼魔', 'beholder'),
    ('巫妖', 'lich'),
    ('吸血鬼', 'vampire'),
    ('木乃伊', 'mummy'),
    ('石像鬼', 'gargoyle'),
    ('食人魔', 'ogre'),
    ('巨魔', 'troll'),
    ('牛头人', 'minotaur'),
    ('巨蜘蛛', 'giant-spider'),
    ('巨鹰', 'giant-eagle'),
    ('秃鹫', 'vulture'),
    ('挽马', 'cart-horse'),
    ('战马', 'warhorse'),
    ('骑乘马', 'riding-horse'),
    ('骡', 'mule'),
    ('驴', 'donkey'),
    ('熊地精', 'bugbear-warrior'),
    ('大地精', 'hobgoblin-warrior'),
    ('地精', 'goblin-warrior'),
    ('狗头人', 'kobold-warrior'),
    ('豺狼人', 'gnoll-warrior'),
    ('强盗头目', 'bandit-captain'),
    ('强盗', 'bandit'),
    ('打手', 'tough'),
    ('刺客', 'assassin'),
    ('探子', 'scout'),
    ('卫兵', 'guard'),
    ('骑士', 'knight'),
    ('法师', 'mage'),
    ('牧师', 'priest'),
    ('平民', 'commoner'),
)

TYPE_PALETTES = {
    'aberration': ('#251934', '#9b6dd6'),
    'beast': ('#2b2116', '#d19852'),
    'celestial': ('#262436', '#f2cf78'),
    'construct': ('#232830', '#a9b7c6'),
    'dragon': ('#331b16', '#e07b42'),
    'elemental': ('#1a2b34', '#5ec7e6'),
    'fey': ('#182d26', '#7bd9a6'),
    'fiend': ('#36141a', '#e35656'),
    'giant': ('#2b2420', '#c7a483'),
    'humanoid': ('#1f2733', '#b8c4d4'),
    'monstrosity': ('#2e1e26', '#d67e63'),
    'ooze': ('#192d22', '#70d67a'),
    'plant': ('#192919', '#83c458'),
    'swarm': ('#29221d', '#ccb07c'),
    'undead': ('#1c2026', '#9ab8c4'),
}

TYPE_GLYPHS = {
    'humanoid': (
        '<path d="M50 18 C38 18 30 28 30 41 C30 49 33 55 37 59 L22 82 L78 82 L63 59 C67 55 70 49 70 41 C70 28 62 18 50 18 Z" fill="currentColor" opacity="0.92"/>'
        '<path d="M40 38 L50 48 L60 38 C59 30 55 25 50 25 C45 25 41 30 40 38 Z" fill="{bg}"/>'
    ),
    'beast': (
        '<path d="M24 30 L34 46 L42 38 L50 47 L58 38 L66 46 L76 30 L74 56 L62 76 L50 82 L38 76 L26 56 Z" fill="currentColor"/>'
        '<path d="M36 52 L44 56 L39 62 Z M64 52 L56 56 L61 62 Z M43 68 L46 77 L50 69 L54 77 L57 68 Z" fill="{bg}"/>'
    ),
    'dragon': (
        '<path d="M50 16 L60 30 L78 24 L68 42 L84 54 L64 58 L58 76 L50 84 L42 76 L36 58 L16 54 L32 42 L22 24 L40 30 Z" fill="currentColor"/>'
        '<path d="M41 44 L47 50 L40 52 Z M59 44 L53 50 L60 52 Z M46 62 L50 72 L54 62 Z" fill="{bg}"/>'
    ),
    'undead': (
        '<path d="M50 17 C33 17 24 29 24 44 C24 55 30 62 34 66 L34 78 L42 78 L42 70 L47 70 L47 78 L53 78 L53 70 L58 70 L58 78 L66 78 L66 66 C70 62 76 55 76 44 C76 29 67 17 50 17 Z" fill="currentColor"/>'
        '<circle cx="38" cy="45" r="7" fill="{bg}"/><circle cx="62" cy="45" r="7" fill="{bg}"/>'
        '<path d="M50 53 L45 62 L55 62 Z" fill="{bg}"/>'
    ),
    'fiend': (
        '<path d="M22 20 C22 34 29 41 36 44 L24 62 L40 60 L50 82 L60 60 L76 62 L64 44 C71 41 78 34 78 20 C71 29 64 33 56 32 L50 24 L44 32 C36 33 29 29 22 20 Z" fill="currentColor"/>'
        '<path d="M38 46 L46 51 L39 54 Z M62 46 L54 51 L61 54 Z" fill="{bg}"/>'
    ),
    'celestial': (
        '<circle cx="50" cy="24" r="9" fill="none" stroke="currentColor" stroke-width="4"/>'
        '<path d="M50 34 L55 50 L82 40 L63 58 L74 78 L50 66 L26 78 L37 58 L18 40 L45 50 Z" fill="currentColor"/>'
    ),
    'elemental': (
        '<path d="M52 15 C60 28 74 34 74 52 C74 68 63 82 50 82 C37 82 26 70 26 55 C26 42 34 33 41 28 C39 38 44 43 49 40 C44 31 46 22 52 15 Z" fill="currentColor"/>'
        '<path d="M50 48 C56 54 60 60 60 66 C60 72 55 76 50 76 C45 76 40 72 40 66 C40 59 45 54 50 48 Z" fill="{bg}"/>'
    ),
    'construct': (
        '<path d="M44 17 L56 17 L58 25 L67 28 L73 23 L81 31 L76 37 L79 46 L86 48 L86 58 L78 60 L74 69 L79 75 L71 82 L65 77 L56 80 L54 86 L46 86 L44 80 L35 77 L29 82 L21 75 L26 69 L22 60 L14 58 L14 48 L21 46 L24 37 L19 31 L27 23 L33 28 L42 25 Z" fill="currentColor"/>'
        '<rect x="34" y="42" width="32" height="16" rx="4" fill="{bg}"/><line x1="38" y1="50" x2="62" y2="50" stroke="currentColor" stroke-width="3"/>'
    ),
    'aberration': (
        '<circle cx="50" cy="48" r="18" fill="currentColor"/>'
        '<circle cx="50" cy="48" r="9" fill="{bg}"/><circle cx="50" cy="48" r="4" fill="currentColor"/>'
        '<path d="M50 30 C46 18 35 16 32 22 M50 30 C56 16 66 16 68 23 M33 53 C20 55 18 68 25 74 M67 53 C80 55 82 68 75 74 M42 64 C37 78 44 84 50 82 M58 64 C63 78 56 84 50 82" fill="none" stroke="currentColor" stroke-width="4.5" stroke-linecap="round"/>'
    ),
    'fey': (
        '<path d="M50 26 C38 18 20 22 22 38 C24 48 36 52 46 52 C35 55 26 63 30 74 C34 82 45 77 50 66 C55 77 66 82 70 74 C74 63 65 55 54 52 C64 52 76 48 78 38 C80 22 62 18 50 26 Z" fill="currentColor"/>'
        '<rect x="47" y="24" width="6" height="50" rx="3" fill="{bg}"/>'
    ),
    'giant': (
        '<path d="M26 30 L38 22 L50 32 L62 22 L74 30 L70 46 L30 46 Z" fill="currentColor"/>'
        '<path d="M28 50 L72 50 L66 80 L34 80 Z" fill="currentColor"/>'
        '<path d="M40 58 L60 58 L50 72 Z" fill="{bg}"/>'
    ),
    'monstrosity': (
        '<path d="M20 26 C28 24 35 30 38 38 L50 28 L62 38 C65 30 72 24 80 26 C78 38 72 46 66 50 L72 68 L50 82 L28 68 L34 50 C28 46 22 38 20 26 Z" fill="currentColor"/>'
        '<path d="M38 52 L46 56 L41 62 Z M62 52 L54 56 L59 62 Z M44 68 L50 75 L56 68 Z" fill="{bg}"/>'
    ),
    'ooze': (
        '<path d="M24 62 C18 46 32 32 42 36 C46 24 62 22 68 34 C80 38 82 58 72 68 C64 78 34 78 24 62 Z" fill="currentColor"/>'
        '<circle cx="42" cy="48" r="5" fill="{bg}"/><circle cx="60" cy="54" r="7" fill="{bg}"/><circle cx="52" cy="39" r="3.5" fill="{bg}"/>'
    ),
    'plant': (
        '<path d="M50 18 C62 28 68 42 54 56 L54 82 L46 82 L46 56 C32 42 38 28 50 18 Z" fill="currentColor"/>'
        '<path d="M46 52 C32 52 22 44 22 32 C32 32 42 38 46 52 Z M54 46 C68 46 78 38 78 26 C68 26 58 32 54 46 Z" fill="currentColor"/>'
    ),
    'swarm': (
        '<path d="M24 34 L36 30 L32 42 Z M52 20 L64 24 L54 32 Z M72 38 L82 46 L68 48 Z M34 56 L46 50 L42 64 Z M56 58 L70 56 L62 70 Z M26 72 L38 70 L32 82 Z M48 76 L58 74 L52 86 Z" fill="currentColor"/>'
    ),
}

def load_token_specs(root: Path) -> dict:
    """Load optional per-campaign portrait/cutout specs from `world/tokens.yaml`."""
    path = Path(root) / 'world' / 'tokens.yaml'
    if not path.is_file():
        return {}
    import yaml
    return yaml.safe_load(path.read_text(encoding='utf-8')) or {}


def slugify(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', str(text or '').strip().lower()).strip('-')


def infer_creature_type(card_or_name) -> str | None:
    """Infer one of the 15 SRD creature types from card metadata or Chinese/English name."""
    if isinstance(card_or_name, dict):
        raw = str(card_or_name.get('生物类型') or card_or_name.get('creature_type') or '').strip().lower()
        if raw in CREATURE_TYPES:
            return raw
        text = ' '.join(str(card_or_name.get(k) or '') for k in ('卡名', 'name', '形态', 'src'))
    else:
        text = str(card_or_name or '')
    low = text.lower()
    for ct in CREATURE_TYPES:
        if re.search(rf'\b{ct}\b', low):
            return ct
    for ct, kws in ZH_TYPE_KEYWORDS:
        if any(kw in text for kw in kws):
            return ct
    return None


def _find_token_file(root: Path, subdir: str, stem: str):
    if not stem:
        return None
    base = root / 'maps' / 'tokens' / subdir
    for ext in ('webp', 'png', 'jpg', 'svg'):
        p = base / f'{stem}.{ext}'
        if p.is_file():
            return f'/maps/tokens/{subdir}/{stem}.{ext}'
    return None


def resolve_avatar(root: Path | None, *, actor_id='', form='', card_name='', name='', creature_type='', explicit=None) -> str | None:
    """Two-layer token resolution: specific actor/form/monster art first, SRD creature-type emblem fallback."""
    if explicit:
        return explicit
    r = root or ROOT
    if actor_id and form:
        for fkey in {str(form).strip(), slugify(form)}:
            hit = _find_token_file(r, 'actors', f'{actor_id}-{fkey}')
            if hit:
                return hit
    if actor_id:
        hit = _find_token_file(r, 'actors', actor_id)
        if hit:
            return hit
    for candidate in (card_name, name, form):
        s = slugify(candidate)
        if s:
            hit = _find_token_file(r, 'monsters', s)
            if hit:
                return hit
    for candidate in (card_name, form, name):
        text = str(candidate or '')
        if not text:
            continue
        for kw, slug in ZH_CARD_SLUGS:
            if kw in text:
                hit = _find_token_file(r, 'monsters', slug)
                if hit:
                    return hit
    ct = infer_creature_type({'生物类型': creature_type, '卡名': card_name, 'name': name, '形态': form})
    if ct:
        hit = _find_token_file(r, 'types', ct)
        if hit:
            return hit
    return None


def render_type_svg(creature_type: str) -> str:
    bg, fg = TYPE_PALETTES.get(creature_type, ('#1f2733', '#b8c4d4'))
    glyph = TYPE_GLYPHS[creature_type].format(bg=bg)
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">\n'
        '  <defs>\n'
        '    <radialGradient id="g" cx="50%" cy="42%" r="60%">\n'
        f'      <stop offset="0%" stop-color="{bg}" stop-opacity="1"/>\n'
        '      <stop offset="100%" stop-color="#0d1016" stop-opacity="1"/>\n'
        '    </radialGradient>\n'
        '  </defs>\n'
        '  <circle cx="50" cy="50" r="50" fill="url(#g)"/>\n'
        f'  <g color="{fg}">{glyph}</g>\n'
        '</svg>\n'
    )


def ensure_type_tokens(target_dir: Path):
    target_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for ct in CREATURE_TYPES:
        out = target_dir / f'{ct}.svg'
        out.write_text(render_type_svg(ct), encoding='utf-8')
        written.append(out)
    return written


def build_actor_tokens(root: Path, out_dir: Path | None = None, size: int = 256):
    """Crop per-campaign portraits and optional cutout tokens declared in `world/tokens.yaml`."""
    from PIL import Image, ImageDraw

    specs = load_token_specs(root)
    actors = specs.get('actors') or {}
    cutouts = specs.get('cutouts') or {}
    if not actors and not cutouts:
        return []

    out_dir = out_dir or (root / 'maps' / 'tokens' / 'actors')
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []

    for token_id, row in actors.items():
        if isinstance(row, (list, tuple)) and len(row) == 2:
            rel, box = row
        elif isinstance(row, dict):
            rel, box = row.get('src'), row.get('crop')
        else:
            continue
        if not rel:
            continue
        src = root / str(rel)
        if not src.is_file():
            continue
        im = Image.open(src).convert('RGB')
        if box and len(box) == 4:
            im = im.crop(tuple(int(v) for v in box))
        im = im.resize((size, size), Image.Resampling.LANCZOS)
        dst = out_dir / f'{token_id}.webp'
        im.save(dst, format='WEBP', quality=90)
        written.append(dst)

    for token_id, row in cutouts.items():
        if not isinstance(row, dict) or not row.get('src'):
            continue
        src = root / str(row['src'])
        if not src.is_file():
            continue
        import numpy as np
        im = Image.open(src).convert('RGBA')
        if (box := row.get('crop')) and len(box) == 4:
            im = im.crop(tuple(int(v) for v in box))
        if (mirror_y := row.get('mirror_left_from_y')) is not None:
            half_w = im.width // 2
            wing_l = im.crop((0, int(mirror_y), half_w, im.height))
            im.paste(wing_l.transpose(Image.Transpose.FLIP_LEFT_RIGHT), (half_w, int(mirror_y)))
        arr = np.asarray(im, dtype=np.uint8).copy()
        rgb_min = arr[..., :3].min(axis=-1)
        white = rgb_min > 238
        soft = (rgb_min > 215) & ~white
        arr[white, 3] = 0
        arr[soft, 3] = ((240 - rgb_min[soft]).clip(0, 25) / 25.0 * arr[soft, 3]).astype(np.uint8)
        im = Image.fromarray(arr, mode='RGBA')
        bg = Image.new('RGBA', (size, size), (22, 26, 34, 255))
        draw = ImageDraw.Draw(bg)
        draw.ellipse((14, 14, size - 14, size - 14), fill=(36, 30, 28, 255))
        fg = im.resize((int(size * 0.92), int(size * 0.92)), Image.Resampling.LANCZOS)
        bg.alpha_composite(fg, ((size - fg.width) // 2, (size - fg.height) // 2))
        dst = out_dir / f'{token_id}.webp'
        bg.convert('RGB').save(dst, format='WEBP', quality=90)
        written.append(dst)

    return written
