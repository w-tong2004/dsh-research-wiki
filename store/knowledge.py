"""Curated topic aliases and version-sensitive disagreement notes."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
import unicodedata
from uuid import uuid4


ALIAS_TYPES = ('problem', 'method')
STATUS_LABELS = {
    'candidate': '候选分歧',
    'different_conditions': '条件差异',
    'comparable_opposite': '可比且方向相反',
    'insufficient_evidence': '证据不足',
    'needs_review': '须复核',
}
DIRECTIONS = {
    'positive': '正向', 'negative': '反向', 'neutral': '无明显变化', 'unclear': '方向未定',
}
CONDITION_LABELS = {'dataset_or_task': '任务或数据集', 'metric': '指标', 'baseline': '基线', 'budget': '预算'}
ASSESSMENT_LABELS = {'match': '匹配', 'different': '不同', 'unknown': '不清楚', 'not_applicable': '不适用'}
_ALIAS_SQL = """
    CREATE TABLE IF NOT EXISTS wiki_label_aliases (
        label_type TEXT NOT NULL CHECK(label_type IN ('problem', 'method')),
        alias_key TEXT NOT NULL,
        alias_label TEXT NOT NULL,
        target_key TEXT NOT NULL,
        target_label TEXT NOT NULL,
        created_at INTEGER NOT NULL,
        PRIMARY KEY (label_type, alias_key),
        CHECK(alias_key <> target_key)
    )
"""
_DISAGREEMENT_SQL = """
    CREATE TABLE IF NOT EXISTS wiki_disagreements (
        disagreement_id TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        status TEXT NOT NULL CHECK(status IN (
            'candidate', 'different_conditions', 'comparable_opposite', 'insufficient_evidence'
        )),
        reason TEXT NOT NULL,
        conditions TEXT NOT NULL,
        reference_set TEXT NOT NULL UNIQUE,
        created_at INTEGER NOT NULL,
        updated_at INTEGER NOT NULL
    )
"""
_REFERENCE_SQL = """
    CREATE TABLE IF NOT EXISTS wiki_disagreement_references (
        disagreement_id TEXT NOT NULL REFERENCES wiki_disagreements(disagreement_id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        source_id TEXT NOT NULL,
        digest TEXT NOT NULL,
        ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
        direction TEXT NOT NULL CHECK(direction IN ('positive', 'negative', 'neutral', 'unclear')),
        entry_hash TEXT NOT NULL,
        PRIMARY KEY (disagreement_id, position),
        UNIQUE (disagreement_id, source_id, digest, ordinal)
    )
"""
_REFERENCE_LOOKUP = """
    CREATE INDEX IF NOT EXISTS wiki_disagreement_ref_source
    ON wiki_disagreement_references (source_id, digest, ordinal)
"""
_NEGATIVE_EVIDENCE_REVIEWS = {'contradicted', 'insufficient'}
_VOCABULARY_LABEL_LIMIT = 240
_VOCABULARY_ALIAS_LIMIT = 6


def label_key(value: str) -> str:
    normalized = unicodedata.normalize('NFKC', value).casefold()
    return ' '.join(normalized.split()).strip(' .。!?;:、,，')


class LabelResolver:
    def __init__(self, rows):
        self.routes = {(row['label_type'], row['alias_key']): row['target_key'] for row in rows}
        self.alias_names = {(row['label_type'], row['alias_key']): row['alias_label'] for row in rows}
        self.preferred = {}
        for row in rows:
            self.preferred.setdefault((row['label_type'], row['target_key']), row['target_label'])

    def key(self, label_type: str, value: str) -> str:
        current = label_key(value)
        seen = set()
        while (label_type, current) in self.routes:
            if current in seen:
                raise ValueError(f'Invalid alias cycle in {label_type}')
            seen.add(current)
            current = self.routes[label_type, current]
        return current

    def display(self, label_type: str, value: str) -> str:
        return self.preferred.get((label_type, self.key(label_type, value)), value)


def _has_table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def label_resolver(conn: sqlite3.Connection | None) -> LabelResolver:
    rows = []
    if conn is not None and _has_table(conn, 'wiki_label_aliases'):
        rows = conn.execute('SELECT * FROM wiki_label_aliases ORDER BY created_at, label_type, alias_key').fetchall()
    return LabelResolver(rows)


def _text(value: object, name: str, maximum: int | None = 500) -> str:
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError(f'{name} must be nonblank text')
    if maximum is not None and len(value) > maximum:
        raise ValueError(f'{name} cannot exceed {maximum} characters')
    return value


def _pagination(limit: int, offset: int) -> None:
    if type(limit) is not int or not 1 <= limit <= 200:
        raise ValueError('limit must be an integer from 1 to 200')
    if type(offset) is not int or not 0 <= offset < 2**63:
        raise ValueError('offset must be a nonnegative SQLite integer')


def _alias_type(label_type: object) -> None:
    if label_type not in ALIAS_TYPES:
        raise ValueError('label_type must be problem or method')


def _known_label_types(conn: sqlite3.Connection, key: str) -> set[str]:
    known = {row['label_type'] for row in conn.execute(
        'SELECT label_type FROM wiki_label_aliases WHERE alias_key = ? OR target_key = ?', (key, key)
    )}
    for label_type in ALIAS_TYPES:
        if conn.execute(f'SELECT 1 FROM entries WHERE {label_type}_key = ? LIMIT 1', (key,)).fetchone():
            known.add(label_type)
    return known


def _alias_view(row, labels: LabelResolver) -> dict:
    label_type = row['label_type']
    target_label = row['target_label']
    return {'label_type': label_type, 'alias': row['alias_label'], 'target': target_label,
            'canonical': labels.display(label_type, target_label), 'canonical_key': labels.key(label_type, target_label)}


def add_alias(db: str, label_type: str, alias: str, canonical: str) -> dict:
    from . import library

    _alias_type(label_type)
    alias, canonical = _text(alias, 'alias').strip(), _text(canonical, 'canonical').strip()
    alias_key, target_key = label_key(alias), label_key(canonical)
    if not alias_key or not target_key or alias_key == target_key:
        raise ValueError('Alias and canonical label must have distinct, nonblank normalized keys')
    with library._connection(db, write=True, create=True) as conn:
        conn.execute(_ALIAS_SQL)
        for value, key in ((alias, alias_key), (canonical, target_key)):
            types = _known_label_types(conn, key)
            if types and label_type not in types:
                raise ValueError(f'{value!r} is known only in the other label type; cross-type merges are not allowed')

        lookup = 'SELECT * FROM wiki_label_aliases WHERE label_type = ? AND alias_key = ?'
        existing = conn.execute(lookup, (label_type, alias_key)).fetchone()
        if existing:
            if existing['target_key'] != target_key:
                raise ValueError('The alias already has a different target. Remove the existing mapping before reassigning it.')
            return {**_alias_view(existing, label_resolver(conn)), 'changed': False}
        if label_resolver(conn).key(label_type, canonical) == alias_key:
            raise ValueError('This mapping would create an alias cycle')
        conn.execute('INSERT INTO wiki_label_aliases VALUES (?, ?, ?, ?, ?, ?)',
                     (label_type, alias_key, alias, target_key, canonical, time.time_ns()))
        saved = conn.execute(lookup, (label_type, alias_key)).fetchone()
        return {**_alias_view(saved, label_resolver(conn)), 'changed': True}


def remove_alias(db: str, label_type: str, alias: str) -> dict:
    from . import library

    _alias_type(label_type)
    key = label_key(_text(alias, 'alias'))
    if not key:
        raise ValueError('alias must have a nonblank normalized key')
    with library._connection(db, write=True) as conn:
        if conn is None or not _has_table(conn, 'wiki_label_aliases'):
            return {'removed': False}
        result = conn.execute('DELETE FROM wiki_label_aliases WHERE label_type = ? AND alias_key = ?', (label_type, key))
        return {'removed': bool(result.rowcount)}


def list_aliases(db: str, label_type: str | None = None, limit: int = 50, offset: int = 0) -> dict:
    from . import library

    if label_type is not None:
        _alias_type(label_type)
    _pagination(limit, offset)
    with library._connection(db) as conn:
        if conn is None or not _has_table(conn, 'wiki_label_aliases'):
            return {'aliases': [], 'next_offset': None}
        rows = conn.execute('''
            SELECT * FROM wiki_label_aliases WHERE (? IS NULL OR label_type = ?)
            ORDER BY label_type, alias_key LIMIT ? OFFSET ?
        ''', (label_type, label_type, limit + 1, offset)).fetchall()
        labels = label_resolver(conn)
        return {'aliases': [_alias_view(row, labels) for row in rows[:limit]],
                'next_offset': offset + limit if len(rows) > limit else None}


def vocabulary(db: str, limit: int = 40) -> dict:
    """Return frequent canonical labels and explicitly linked aliases for future distillation."""
    from . import library

    _pagination(limit, 0)
    result = {'problems': [], 'methods': [], 'truncated': False}
    with library._connection(db) as conn:
        if conn is None:
            return result
        labels = label_resolver(conn)
        conn.create_function('wiki_vocabulary_key', 2, labels.key, deterministic=True)
        for label_type in ALIAS_TYPES:
            groups = {}
            for (kind, _), alias in sorted(labels.alias_names.items()):
                if kind == label_type:
                    groups.setdefault(labels.key(kind, alias), []).append(alias)
            rows = conn.execute(f'''
                WITH label_rows AS (
                    SELECT wiki_vocabulary_key(?, e.{label_type}) AS canonical_key,
                           e.{label_type} AS original_label, e.source_id
                    FROM entries AS e JOIN {library._published_sources(conn)} AS s ON s.source_id = e.source_id
                )
                SELECT canonical_key, min(original_label) AS sample, count(DISTINCT source_id) AS source_count
                FROM label_rows WHERE canonical_key <> '' AND length(canonical_key) <= ? GROUP BY canonical_key
                ORDER BY source_count DESC, canonical_key LIMIT ?
            ''', (label_type, _VOCABULARY_LABEL_LIMIT, limit + 1)).fetchall()
            ranked = [(row['canonical_key'], row['sample'], row['source_count']) for row in rows]
            seen = {key for key, _, _ in ranked}
            ranked.extend((key, aliases[0], 0) for key, aliases in sorted(groups.items()) if key not in seen)
            bucket = result[f'{label_type}s']
            for key, sample, source_count in ranked:
                if len(bucket) == limit:
                    result['truncated'] = True
                    break
                canonical = labels.display(label_type, sample)
                if len(key) > _VOCABULARY_LABEL_LIMIT:
                    result['truncated'] = True
                    continue
                if len(canonical) > _VOCABULARY_LABEL_LIMIT:
                    canonical = key
                aliases = groups.get(key, [])
                visible = [alias for alias in aliases if len(alias) <= _VOCABULARY_LABEL_LIMIT][:_VOCABULARY_ALIAS_LIMIT]
                result['truncated'] |= len(visible) != len(aliases)
                bucket.append({'canonical': canonical, 'canonical_key': key, 'source_count': source_count, 'aliases': visible})
    return result


def _entry_hash(entry: dict) -> str:
    fields = ('kind', 'problem', 'method', 'claim', 'gap', 'condition', 'evidence', 'evidence_start', 'evidence_page', 'interpretation')
    values = [entry.get(field) for field in fields]
    return hashlib.sha256(json.dumps(values, ensure_ascii=False).encode('utf-8')).hexdigest()


def _validate_references(entries: list[dict]) -> list[tuple[str, str, int, str]]:
    if not isinstance(entries, list) or not 2 <= len(entries) <= 20:
        raise ValueError('entries must contain 2 to 20 exact source/entry references')
    references = []
    seen = set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) - {'source_id', 'digest', 'ordinal', 'direction'}:
            raise ValueError('Each reference must contain source_id, digest, ordinal, and optional direction')
        source_id = _text(entry.get('source_id'), 'source_id', maximum=None)
        digest = _text(entry.get('digest'), 'digest', 64).lower()
        ordinal = entry.get('ordinal')
        direction = entry.get('direction', 'unclear')
        if not re.fullmatch(r'[0-9a-f]{64}', digest) or type(ordinal) is not int or not 0 <= ordinal < 2**63:
            raise ValueError('Each reference needs a SHA-256 digest and an exact nonnegative ordinal')
        if not isinstance(direction, str) or direction not in DIRECTIONS:
            raise ValueError('direction must be positive, negative, neutral, or unclear')
        item = (source_id, digest, ordinal)
        if item in seen:
            raise ValueError('The same entry cannot appear twice in a disagreement')
        seen.add(item)
        references.append((*item, direction))
    if len({source_id for source_id, *_ in references}) < 2:
        raise ValueError('A disagreement needs at least two different sources')
    return references


def _require_opposite_papers(entries: list[tuple[dict, str]]) -> None:
    if any(entry.get('review_status') in _NEGATIVE_EVIDENCE_REVIEWS for entry, _ in entries):
        raise ValueError('Comparable opposite findings cannot rely on an entry reviewed as contradicted or insufficient')
    qualified = {'positive': [], 'negative': []}
    for entry, direction in entries:
        if entry['kind'] != 'paper' or direction not in qualified:
            continue
        if not entry.get('claim') or not entry.get('condition'):
            continue
        qualified[direction].append(entry)
    if not any(positive['source_id'] != negative['source_id'] and positive['digest'] != negative['digest']
               for positive in qualified['positive'] for negative in qualified['negative']):
        raise ValueError('Comparable opposite findings need explicit positive and negative entries from two different paper sources, each with a finding and conditions')


def _comparison_conditions(conditions: dict | None, status: str) -> dict:
    conditions = {} if conditions is None else conditions
    if not isinstance(conditions, dict) or set(conditions) - CONDITION_LABELS.keys():
        raise ValueError('conditions must be an object with dataset_or_task, metric, baseline, or budget keys')
    normalized = {}
    for key, item in conditions.items():
        if not isinstance(item, dict) or item.keys() != {'assessment', 'detail'}:
            raise ValueError(f'conditions.{key} must provide assessment and detail')
        assessment = item['assessment']
        if not isinstance(assessment, str) or assessment not in ASSESSMENT_LABELS:
            raise ValueError(f'conditions.{key}.assessment must be match, different, unknown, or not_applicable')
        normalized[key] = {'assessment': assessment, 'detail': _text(item['detail'], f'conditions.{key}.detail', 2000)}
    if status == 'comparable_opposite':
        for key in CONDITION_LABELS:
            assessment = normalized.get(key, {}).get('assessment')
            allowed = {'match'} if key in {'dataset_or_task', 'metric'} else {'match', 'not_applicable'}
            if assessment not in allowed:
                raise ValueError(f'Comparable opposite findings require an explicit matched or applicable condition for {key}')
    return normalized


def save_disagreement(db: str, title: str, status: str, reason: str, entries: list[dict],
                      disagreement_id: str | None = None, conditions: dict | None = None) -> dict:
    from . import library

    with library._connection(db, write=True) as conn:
        if conn is None:
            raise ValueError('Publish the referenced source entries before saving a disagreement')
        return _save_disagreement(conn, title, status, reason, entries, disagreement_id, conditions)


def _save_disagreement(conn, title: str, status: str, reason: str, entries: list[dict],
                       disagreement_id: str | None = None, conditions: dict | None = None) -> dict:
    from . import library

    title, reason = _text(title, 'title'), _text(reason, 'reason', 10000)
    if not isinstance(status, str) or status not in STATUS_LABELS or status == 'needs_review':
        raise ValueError('status must be candidate, different_conditions, comparable_opposite, or insufficient_evidence')
    references = _validate_references(entries)
    reference_set = hashlib.sha256(json.dumps(sorted(ref[:3] for ref in references), ensure_ascii=False).encode('utf-8')).hexdigest()
    if disagreement_id is not None:
        disagreement_id = _text(disagreement_id, 'disagreement_id', 100)
    conn.execute(_DISAGREEMENT_SQL)
    conn.execute(_REFERENCE_SQL)
    conn.execute(_REFERENCE_LOOKUP)
    existing = conn.execute('SELECT disagreement_id FROM wiki_disagreements WHERE reference_set = ?', (reference_set,)).fetchone()
    if existing is not None:
        existing_id = existing['disagreement_id']
        if disagreement_id is None:
            return {**_read_disagreement(conn, existing_id), 'changed': False}
        if existing_id != disagreement_id:
            raise ValueError(f'This evidence group already belongs to disagreement {existing_id}')
    resolved = []
    for source_id, digest, ordinal, direction in references:
        entry = library.entry_at(conn, source_id, digest, ordinal)
        if entry is None or library.source_stale(conn, source_id, digest):
            raise ValueError(f'Entry {source_id} #{ordinal} is unavailable or the source needs review. Select a current published reference.')
        resolved.append((entry, direction))
    if status == 'comparable_opposite':
        _require_opposite_papers(resolved)
    comparison = _comparison_conditions(conditions, status)
    comparison_json = json.dumps(comparison, ensure_ascii=False)

    now = time.time_ns() // 1_000_000
    if disagreement_id is None:
        disagreement_id = uuid4().hex
        conn.execute('INSERT INTO wiki_disagreements VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                     (disagreement_id, title, status, reason, comparison_json, reference_set, now, now))
    else:
        result = conn.execute('''
            UPDATE wiki_disagreements SET title = ?, status = ?, reason = ?, conditions = ?, reference_set = ?, updated_at = ?
            WHERE disagreement_id = ?
        ''', (title, status, reason, comparison_json, reference_set, now, disagreement_id))
        if not result.rowcount:
            raise ValueError('Disagreement page not found')
        conn.execute('DELETE FROM wiki_disagreement_references WHERE disagreement_id = ?', (disagreement_id,))

    conn.executemany('INSERT INTO wiki_disagreement_references VALUES (?, ?, ?, ?, ?, ?, ?)', (
        (disagreement_id, position, *reference, _entry_hash(entry))
        for position, (reference, (entry, _)) in enumerate(zip(references, resolved))
    ))
    return {**_read_disagreement(conn, disagreement_id), 'changed': True}


def _record_data(record: sqlite3.Row) -> dict:
    result = dict(record)
    result.pop('reference_set')
    result['conditions'] = json.loads(result['conditions'])
    return result


def _resolve_references(conn: sqlite3.Connection, record: sqlite3.Row) -> list[dict]:
    from . import library

    references = []
    for reference in conn.execute('''
        SELECT source_id, digest, ordinal, direction, entry_hash FROM wiki_disagreement_references
        WHERE disagreement_id = ? ORDER BY position
    ''', (record['disagreement_id'],)):
        ref = dict(reference)
        entry = library.entry_at(conn, ref['source_id'], ref['digest'], ref['ordinal'])
        expected = ref.pop('entry_hash')
        if entry is None:
            ref.update(entry=None, issue='entry_missing')
        elif _entry_hash(entry) != expected:
            ref.update(entry=None, issue='entry_changed')
        else:
            issue = 'source_updated' if library.source_stale(conn, ref['source_id'], ref['digest']) else None
            if issue is None and entry.get('review_status') in _NEGATIVE_EVIDENCE_REVIEWS:
                issue = 'evidence_review_downgraded'
            ref.update(entry=entry, issue=issue)
        references.append(ref)
    return references


def _attachment(record: sqlite3.Row, references: list[dict]) -> dict:
    stale = any(ref['issue'] is not None for ref in references)
    return {'disagreement_id': record['disagreement_id'], 'title': record['title'], 'status': record['status'],
            'stale': stale, 'effective_status': 'needs_review' if stale else record['status']}


def _present(conn: sqlite3.Connection, record: sqlite3.Row) -> dict:
    from . import library

    references = _resolve_references(conn, record)
    result = {**_record_data(record), **_attachment(record, references), 'entries': references}
    result['markdown'] = _markdown(result, library._markdown_text)
    return result


def _markdown(record: dict, escape) -> str:
    lines = [f"# {escape(record['title'])}", '', f"**状态**　{STATUS_LABELS[record['effective_status']]}。"]
    if record['stale']:
        lines.append(f"原记录为「{STATUS_LABELS[record['status']]}」。相关证据有变动，请复核后再引用此判断。")
    lines.extend(('', '**比较理由**', '', escape(record['reason']), ''))
    if record['conditions']:
        lines.extend(('**可比性条件**', ''))
        for key, label in CONDITION_LABELS.items():
            if key in record['conditions']:
                assessment = record['conditions'][key]['assessment']
                detail = escape(record['conditions'][key]['detail'])
                lines.append(f'- {label} · {ASSESSMENT_LABELS[assessment]} · {detail}')
        lines.append('')
    for ref in record['entries']:
        entry = ref['entry']
        title = entry['title'] if entry else ref['source_id']
        lines.extend((f"## {escape(title)}", '',
                      f"版本 {ref['digest'][:12]} · 证据条目 {ref['ordinal']} · {DIRECTIONS[ref['direction']]}", ''))
        if entry is None:
            lines.extend(('原证据条目已无法按原引用定位。', ''))
            continue
        if ref['issue'] == 'source_updated':
            lines.extend(('此处是此前索引的证据，来源已有更新。', ''))
        if ref['issue'] == 'evidence_review_downgraded':
            lines.extend(('此条证据的复核结果需要重新评估先前判断。', ''))
        if entry.get('claim'):
            lines.append(f"**发现**　{escape(entry['claim'])}")
        if entry.get('condition'):
            lines.append(f"**条件**　{escape(entry['condition'])}")
        if entry.get('evidence_page') is not None:
            lines.append(f"**定位**　PDF 第 {entry['evidence_page']} 页")
        lines.extend(('', *('> ' + escape(line) for line in entry['evidence'].splitlines()), ''))
    return '\n'.join(lines).rstrip() + '\n'


def _read_disagreement(conn: sqlite3.Connection, disagreement_id: str) -> dict:
    record = conn.execute('SELECT * FROM wiki_disagreements WHERE disagreement_id = ?', (disagreement_id,)).fetchone()
    if not record:
        raise ValueError('Disagreement page not found')
    return _present(conn, record)


def read_disagreement(db: str, disagreement_id: str) -> dict:
    from . import library

    disagreement_id = _text(disagreement_id, 'disagreement_id', 100)
    with library._connection(db) as conn:
        if conn is None or not _has_table(conn, 'wiki_disagreements'):
            raise ValueError('Disagreement page not found')
        return _read_disagreement(conn, disagreement_id)


def list_disagreements(db: str, query: str | None = None, limit: int = 30, offset: int = 0) -> dict:
    from . import library

    _pagination(limit, offset)
    term = label_key(_text(query, 'query')) if query is not None else ''
    markdown = ['# 分歧记录', '']
    with library._connection(db) as conn:
        if conn is None or not _has_table(conn, 'wiki_disagreements'):
            return {'disagreements': [], 'next_offset': None, 'markdown': '# 分歧记录\n\n暂无记录。\n'}
        conn.create_function('wiki_disagreement_text', 1, label_key, deterministic=True)
        records = conn.execute('''
            SELECT * FROM wiki_disagreements WHERE (? = '' OR instr(wiki_disagreement_text(title), ?) > 0
                                                        OR instr(wiki_disagreement_text(reason), ?) > 0)
            ORDER BY updated_at DESC, disagreement_id LIMIT ? OFFSET ?
        ''', (term, term, term, limit + 1, offset)).fetchall()
        items = []
        for row in records[:limit]:
            references = _resolve_references(conn, row)
            details = _attachment(row, references)
            status = STATUS_LABELS[details['effective_status']]
            markdown.append(f"- {library._markdown_text(row['title'])} · {status} · `{row['disagreement_id']}`")
            items.append({**_record_data(row), **details, 'reference_count': len(references)})
        if not items:
            markdown.append('暂无匹配记录。')
        return {'disagreements': items, 'next_offset': offset + limit if len(records) > limit else None,
                'markdown': '\n'.join(markdown) + '\n'}


def _entry_key(item: dict) -> tuple[str, str, int]:
    return (item['source_id'], item['digest'], item['ordinal'])


def attach_disagreements(conn: sqlite3.Connection, result: dict, *, graph: bool = False, entry_keys=()) -> dict:
    """Attach a claim's exact, current-snapshot disagreement links to a graph or page."""
    from . import library

    graph_entries = {_entry_key(node): node['id'] for node in result['nodes'] if node['type'] == 'entry'} if graph else {}
    keys = set(graph_entries if graph else entry_keys)
    attachments = []
    if not graph:
        result['disagreements'] = attachments
    if not keys or not _has_table(conn, 'wiki_disagreement_references'):
        return result

    candidates = set()
    for key in keys:
        candidates.update(row['disagreement_id'] for row in conn.execute('''
            SELECT disagreement_id FROM wiki_disagreement_references WHERE source_id = ? AND digest = ? AND ordinal = ?
        ''', key))

    for disagreement_id in sorted(candidates):
        record = conn.execute('SELECT * FROM wiki_disagreements WHERE disagreement_id = ?', (disagreement_id,)).fetchone()
        references = _resolve_references(conn, record)
        linked = {_entry_key(ref) for ref in references if ref['entry'] is not None} & keys
        if not linked:
            continue
        detail = _attachment(record, references)
        if graph:
            node_id = f'disagreement:{disagreement_id}'
            result['nodes'].append({**detail, 'type': 'disagreement', 'id': node_id, 'label': record['title']})
            result['edges'].extend({'source': graph_entries[key], 'target': node_id,
                                    'type': 'has_disagreement', 'support_count': 1} for key in sorted(linked))
        else:
            attachments.append(detail)

    if attachments:
        markdown = ['\n## 关联分歧', '']
        for detail in attachments:
            status = STATUS_LABELS[detail['effective_status']]
            markdown.append(f"- {library._markdown_text(detail['title'])} · {status} · `{detail['disagreement_id']}`")
        result['markdown'] += '\n'.join(markdown) + '\n'
    return result
