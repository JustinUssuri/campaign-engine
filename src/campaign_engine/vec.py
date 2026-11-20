"""轻量中文句向量 + BM25 混合检索（基于 index.sqlite 的 sent 与未撤回 facts，不存大模型和向量进 sync）。"""
import hashlib
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from . import facts as F, index as IX, oldrec
from .store import ROOT

VERSION = '1'
MODEL_NAME = 'BAAI/bge-small-zh-v1.5'
DIM = 512
MODEL_CACHE = Path(os.environ.get('CAMPAIGN_MODEL_CACHE') or (Path.home() / '.cache' / 'campaign-engine' / 'models'))
_MODEL = None
_MEM = {}


def _load_matrix(con, path, sig):
    """按 (path, sig) 在进程内缓存已解码的 float32 矩阵，避免同进程多次查询重复解包 5 万条向量。"""
    import numpy as np
    key = str(path)
    hit = _MEM.get(key)
    if hit and hit[0] == sig:
        return hit[1]
    rows = con.execute(
        'select idx, key, kind, evno, field, speaker, raw, vec from item where vec is not null'
    ).fetchall()
    if not rows:
        data = ([], {}, np.zeros((0, DIM), dtype=np.float32))
    else:
        mat = np.frombuffer(b''.join(r[7] for r in rows), dtype=np.float16).reshape(len(rows), DIM).astype(np.float32)
        slim = [r[:7] for r in rows]
        key_pos = {r[1]: pos for pos, r in enumerate(slim)}
        data = (slim, key_pos, mat)
    _MEM[key] = (sig, data)
    return data


def db_path(root=None):
    """向量库路径：临时测试目录放进自带 .cache（随 tearDown 删），真存档放 ~/.cache/campaign-engine/indexes/。"""
    if env := os.environ.get('CAMPAIGN_VEC_PATH'):
        return Path(env)
    r = Path(root or ROOT).resolve()
    tmp = Path(tempfile.gettempdir()).resolve()
    if r == tmp or tmp in r.parents:
        return r / '.cache' / 'vec.sqlite'
    base = Path(os.environ.get('CAMPAIGN_VEC_DIR') or (Path.home() / '.cache' / 'campaign-engine' / 'indexes'))
    return base / hashlib.md5(str(r).encode()).hexdigest()[:12] / 'vec.sqlite'


def _enabled():
    return os.environ.get('CAMPAIGN_SEMANTIC', '1') != '0'


def _embedder(require=False):
    global _MODEL
    if not _enabled():
        if require:
            raise SystemExit('CAMPAIGN_SEMANTIC=0 已禁用向量检索')
        return None
    if _MODEL is not None:
        return _MODEL
    try:
        from fastembed import TextEmbedding
    except ImportError as exc:
        if require:
            raise SystemExit(f'缺少 fastembed（先安装 optional dependency semantic）：{exc}')
        return None
    MODEL_CACHE.mkdir(parents=True, exist_ok=True)
    local_dir = MODEL_CACHE / f"models--{MODEL_NAME.replace('BAAI/', 'Qdrant--')}"
    kwargs = {'cache_dir': str(MODEL_CACHE)}
    if local_dir.exists() or os.environ.get('CAMPAIGN_VEC_OFFLINE') == '1':
        kwargs['local_files_only'] = True
    try:
        _MODEL = TextEmbedding(MODEL_NAME, **kwargs)
    except Exception as exc:  # noqa: BLE001
        if require:
            raise SystemExit(f'加载向量模型 {MODEL_NAME} 失败：{exc}')
        return None
    return _MODEL


def _connect(path, rebuild=False):
    if rebuild and path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.execute('pragma busy_timeout=10000')
    con.execute('pragma journal_mode=wal')
    con.execute('pragma synchronous=off')
    meta = dict(con.execute('select k, v from meta').fetchall()) if _has_table(con, 'meta') else {}
    if meta.get('version') != VERSION or meta.get('model') != MODEL_NAME or meta.get('dim') != str(DIM):
        con.executescript('''
            drop table if exists meta;
            drop table if exists item;
            drop table if exists item_fts;
            create table meta(k text primary key, v text);
            create table item(
                idx integer primary key autoincrement,
                key text unique,
                kind text,
                evno int,
                field text,
                speaker text,
                raw text,
                text text,
                text_hash text,
                vec blob
            );
            create index item_evno on item(evno);
            create virtual table item_fts using fts5(grams, detail='column');
        ''')
        con.executemany('insert into meta(k, v) values (?, ?)',
                        [('version', VERSION), ('model', MODEL_NAME), ('dim', str(DIM))])
        con.commit()
    return con


def _has_table(con, name):
    return con.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone() is not None


def _compose(title, raw):
    title, raw = (title or '').strip(), (raw or '').strip()
    return f'{title}：{raw}' if title and title not in raw else raw


def _hash_text(text):
    return hashlib.md5(text.encode('utf-8')).hexdigest()[:16]


def _corpus_rows(state):
    """从 index.sqlite 的 sent + 未撤回 facts 组装统一短句池：[(key, kind, evno, field, speaker, raw, text, text_hash)]。"""
    ix_con = IX.sync(state)
    titles = {evno: title or '' for evno, title in ix_con.execute('select evno, title from evx')}
    rows = []
    for sid, evno, field, speaker, raw, title in ix_con.execute(
            'select s.sid, s.evno, s.field, s.speaker, s.text, e.title from sent s left join evx e on e.evno = s.evno'):
        raw = (raw or '').strip()
        if not raw:
            continue
        text = _compose(title, raw)
        rows.append((f's:{sid}', 'sent', evno, field, speaker, raw, text, _hash_text(text)))
    ledger = F.ledger(state)
    for fid, f in ledger.facts.items():
        raw = (f.value or '').strip()
        if f.retracted or not raw:
            continue
        eno = IX.evno(f.src) if f.src else -1
        text = _compose(titles.get(eno, ''), raw)
        rows.append((f'f:{fid}', 'fact', eno if eno > 0 else 0, f.kind, None, raw, text, _hash_text(text)))
    return rows


def sync(state, *, create=False, rebuild=False, require_model=False):
    """增量同步向量与 BM25 索引。create=False 且缓存不存在时直接返回 None，不触发全库冷建。"""
    if not _enabled():
        return None
    path = db_path()
    if not create and not rebuild and not path.exists():
        return None
    sig = json.dumps(IX.signature(state), ensure_ascii=False)
    if not rebuild and path.exists():
        con = _connect(path, rebuild=False)
        meta = dict(con.execute('select k, v from meta').fetchall())
        if meta.get('sig') == sig:
            return con
    else:
        con = _connect(path, rebuild=rebuild)

    target = _corpus_rows(state)
    target_map = {r[0]: r for r in target}
    existing = {k: (idx, th, has_vec) for idx, k, th, has_vec in
                con.execute('select idx, key, text_hash, vec is not null from item')}
    stale_idxs = [(idx,) for k, (idx, _th, _hv) in existing.items() if k not in target_map]
    todo = [r for r in target if r[0] not in existing or existing[r[0]][1] != r[7] or not existing[r[0]][2]]

    if not stale_idxs and not todo:
        con.execute("insert or replace into meta(k, v) values ('sig', ?)", (sig,))
        con.commit()
        return con

    model = _embedder(require=require_model)
    if model is None and todo:
        con.close()
        return None

    import numpy as np

    with con:
        if stale_idxs:
            con.executemany('delete from item_fts where rowid = ?', stale_idxs)
            con.executemany('delete from item where idx = ?', stale_idxs)
        for i in range(0, len(todo), 128):
            chunk = todo[i:i + 128]
            vecs = list(model.embed([r[6] for r in chunk], batch_size=64))
            for r, vec in zip(chunk, vecs):
                key, kind, evno, field, speaker, raw, text, th = r
                blob = np.asarray(vec, dtype=np.float16).tobytes()
                old = existing.get(key)
                if old:
                    idx = old[0]
                    con.execute(
                        'update item set kind=?, evno=?, field=?, speaker=?, raw=?, text=?, text_hash=?, vec=? where idx=?',
                        (kind, evno, field, speaker, raw, text, th, blob, idx),
                    )
                    con.execute('delete from item_fts where rowid = ?', (idx,))
                else:
                    cur = con.execute(
                        'insert into item(key, kind, evno, field, speaker, raw, text, text_hash, vec) values (?,?,?,?,?,?,?,?,?)',
                        (key, kind, evno, field, speaker, raw, text, th, blob),
                    )
                    idx = cur.lastrowid
                con.execute('insert into item_fts(rowid, grams) values (?, ?)', (idx, oldrec.bigrams(text)))
        con.execute("insert or replace into meta(k, v) values ('sig', ?)", (sig,))
    return con


def status(state):
    """查看向量索引状态与待同步条数。"""
    path = db_path()
    ix_con = IX.sync(state)
    total_sent = ix_con.execute('select count(*) from sent').fetchone()[0]
    total_fact = sum(1 for f in F.ledger(state).facts.values() if not f.retracted and (f.value or '').strip())
    out = {
        'path': str(path),
        'model': MODEL_NAME,
        'model_cached': (MODEL_CACHE / f"models--{MODEL_NAME.replace('BAAI/', 'Qdrant--')}").exists(),
        'exists': path.exists(),
        'corpus_sent': total_sent,
        'corpus_fact': total_fact,
    }
    if path.exists():
        con = _connect(path)
        try:
            out['indexed'] = con.execute('select count(*) from item where vec is not null').fetchone()[0]
            out['size_mb'] = round(path.stat().st_size / (1024 * 1024), 2)
            out['sig_match'] = dict(con.execute('select k, v from meta').fetchall()).get('sig') == json.dumps(
                IX.signature(state), ensure_ascii=False)
        finally:
            con.close()
    return out


def search(state, query, *, allowed_keys=None, limit=8, min_cos=0.44, per_event=False):
    """混合检索（bge-small 句向量 + FTS5 BM25 RRF）；per_event=True 时按事件号去重后再算 RRF，避免单条长事件刷屏。"""
    query = (query or '').strip()
    if not query or (allowed_keys is not None and not allowed_keys):
        return []
    con = sync(state, create=False)
    if con is None:
        return []
    try:
        model = _embedder(require=False)
        if model is None:
            return []
        import numpy as np

        sig = dict(con.execute('select k, v from meta').fetchall()).get('sig')
        all_rows, key_pos, all_mat = _load_matrix(con, db_path(), sig)
        if not all_rows:
            return []
        if allowed_keys is None:
            rows, mat = all_rows, all_mat
        else:
            sel = [key_pos[k] for k in allowed_keys if k in key_pos]
            if not sel:
                return []
            sel.sort()
            rows = [all_rows[i] for i in sel]
            mat = all_mat[sel]

        q_vec = np.asarray(list(model.embed([query]))[0], dtype=np.float32)
        sims = mat @ q_vec

        cand_n = min(len(rows), max(limit * 120, 2500))
        top_pos = np.argpartition(sims, -cand_n)[-cand_n:] if len(rows) > cand_n else np.arange(len(rows))
        top_pos = top_pos[np.argsort(sims[top_pos])[::-1]]

        idx_map = {r[0]: (pos, r) for pos, r in enumerate(rows)}
        grams = list(dict.fromkeys(oldrec.bigrams(query).split()))[:40]
        fts_q = ' OR '.join(f'"{g}"' for g in grams) if grams else None
        out = []

        if per_event:
            vec_ev, bm_ev = {}, {}
            for pos in top_pos:
                r = rows[pos]
                eno = r[3]
                if eno > 0 and eno not in vec_ev:
                    vec_ev[eno] = (len(vec_ev), r, float(sims[pos]))
                    if len(vec_ev) >= max(limit * 20, 200):
                        break
            if fts_q:
                for idx, score in con.execute(
                        'select rowid, bm25(item_fts) from item_fts where item_fts match ? order by bm25(item_fts) limit ?',
                        (fts_q, max(limit * 120, 2500))):
                    if idx not in idx_map:
                        continue
                    r = idx_map[idx][1]
                    eno = r[3]
                    if eno > 0 and eno not in bm_ev:
                        bm_ev[eno] = (len(bm_ev), r, float(-score), float(sims[idx_map[idx][0]]))
                        if len(bm_ev) >= max(limit * 20, 200):
                            break
            for eno in set(vec_ev) | set(bm_ev):
                ve = vec_ev.get(eno)
                be = bm_ev.get(eno)
                cos = ve[2] if ve else be[3]
                if be is None and cos < min_cos:
                    continue
                if ve is None and cos < 0.30:
                    continue
                rrf = (1.0 / (60 + ve[0]) if ve else 0.0) + (1.0 / (60 + be[0]) if be else 0.0)
                best_row = be[1] if (ve is None or (be is not None and be[0] < ve[0])) else ve[1]
                out.append({
                    'idx': best_row[0], 'key': best_row[1], 'kind': best_row[2], 'evno': eno,
                    'field': best_row[4], 'speaker': best_row[5], 'raw': best_row[6],
                    'cos': round(cos, 4), 'bm25': round(be[2], 3) if be else 0.0, 'rrf': round(rrf, 6),
                })
            out.sort(key=lambda x: (x['rrf'], x['cos'], x['evno']), reverse=True)
            return out[:limit * 2]

        vec_rank = {rows[pos][0]: (rank, float(sims[pos])) for rank, pos in enumerate(top_pos[:max(limit * 20, 200)])}
        bm25_rank = {}
        if fts_q:
            for idx, score in con.execute(
                    'select rowid, bm25(item_fts) from item_fts where item_fts match ? order by bm25(item_fts) limit ?',
                    (fts_q, max(limit * 60, 1200))):
                if idx in idx_map:
                    bm25_rank[idx] = (len(bm25_rank), float(-score))
                    if len(bm25_rank) >= max(limit * 20, 200):
                        break

        for idx in set(vec_rank) | set(bm25_rank):
            pos, row = idx_map[idx]
            cos = float(sims[pos])
            vr = vec_rank.get(idx)
            br = bm25_rank.get(idx)
            # 纯向量无词面命中时要过最低相似度门槛；只有 1 个常见二元组碰巧重合但语义极远（cos < 0.30）的噪音也过滤掉
            if br is None and cos < min_cos:
                continue
            if vr is None and cos < 0.30:
                continue
            rrf = (1.0 / (60 + vr[0]) if vr else 0.0) + (1.0 / (60 + br[0]) if br else 0.0)
            out.append({
                'idx': idx,
                'key': row[1],
                'kind': row[2],
                'evno': row[3],
                'field': row[4],
                'speaker': row[5],
                'raw': row[6],
                'cos': round(cos, 4),
                'bm25': round(br[1], 3) if br else 0.0,
                'rrf': round(rrf, 6),
            })
        out.sort(key=lambda x: (x['rrf'], x['cos'], x['evno']), reverse=True)
        return out[:limit * 4]
    finally:
        con.close()


def search_events(state, query, limit=8, min_cos=0.44):
    """按事件号去重返回全局命中：[{evno, eid, hits: [...], rrf, cos}]。"""
    hits = search(state, query, limit=max(limit * 2, 12), min_cos=min_cos, per_event=True)
    by_ev = {}
    for h in hits:
        eno = h['evno']
        if eno <= 0:
            continue
        slot = by_ev.setdefault(eno, {'evno': eno, 'eid': f'E{eno:04d}', 'hits': [], 'rrf': h['rrf'], 'cos': h['cos']})
        if len(slot['hits']) < 3:
            slot['hits'].append(h)
    return list(by_ev.values())[:limit]
