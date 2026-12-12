"""Reproducible edit alignment, event and review metrics. All times are half-open ms."""
from collections import Counter
from itertools import groupby
from math import isqrt
import re
import unicodedata

import numpy as np


def norm(text):
    return ''.join(c for c in unicodedata.normalize('NFC', text)
                   if not c.isspace() and not unicodedata.category(c).startswith('P')).casefold()


def ratio(a, b):
    return round(a / b, 8) if b else None


def fraction(a, b):
    return dict(hits=a, n=b, rate=ratio(a, b))


def align(a, b):
    """Global Levenshtein, ties diagonal -> deletion -> insertion.
    Keep sqrt(n) checkpoint rows, recompute each strip once on traceback.
    """
    n, m = len(a), len(b)
    step = max(1, isqrt(n))
    x = np.arange(m + 1, dtype=np.int32)
    codes = np.fromiter(map(ord, b), dtype=np.int32)

    def advance(prev, i):
        r = np.empty_like(x)
        r[0] = i + 1
        r[1:] = np.minimum(prev[1:] + 1, prev[:-1] + (codes != ord(a[i])))
        return np.minimum.accumulate(r - x) + x

    row = x
    checkpoints = {}
    for i in range(n):
        if i % step == 0:
            checkpoints[i] = row
        row = advance(row, i)
    i, j = n, m
    path = []
    while i:
        start = (i - 1) // step * step
        rows = [checkpoints.pop(start)]
        for k in range(start, i):
            rows.append(advance(rows[-1], k))
        while i > start:
            t = i - start
            if j and rows[t][j] == rows[t-1][j-1] + (a[i-1] != b[j-1]):
                i -= 1
                j -= 1
                op = '=' if a[i] == b[j] else 'S'
            elif rows[t][j] == rows[t-1][j] + 1:
                i -= 1
                op = 'D'
            else:
                j -= 1
                op = 'I'
            path.append((op, i, j))
    path.extend(('I', 0, k) for k in reversed(range(j)))
    return path[::-1]


def timeline(segments):
    parts, pos = [], []
    for s in segments:
        units = s.get('units') or []
        if not units or ''.join(norm(u['text']) for u in units) != norm(s['text']):
            units = [s]
        for u in units:
            token = norm(u['text'])
            parts.append(token)
            pos.extend([u] * len(token))
    return ''.join(parts), pos


def overlaps(a, b, regions):
    return [i + 1 for i, r in enumerate(regions)
            if max(a, r['start_ms']) < min(b, r['end_ms'])]


def compare(ref, result, regions, keywords=()):
    hyp, pos = timeline(result['segments'])
    ops = align(ref, hyp)
    counts = Counter(k for k, _, _ in ops)
    equal = {i: j for k, i, j in ops if k == '='}
    n = len(ref)
    edits = []
    for diff, group in groupby(ops, lambda x: x[0] != '='):
        if not diff:
            continue
        g = list(group)
        _, i, j = g[0]
        p = i + sum(k != 'I' for k, *_ in g)
        q = j + sum(k != 'D' for k, *_ in g)
        if j == q:
            a = pos[j-1].get('end_ms') if j else 0
            b = pos[j].get('start_ms') if j < len(pos) else result['duration_ms']
        else:
            a, b = pos[j].get('start_ms'), pos[q-1].get('end_ms')
        ids = None
        if a is not None and b is not None:
            a, b = sorted((a, b))
            if a < b and regions is not None:
                ids = overlaps(a, b, regions)
        edits.append(dict(ref_start=i, ref_end=p, hyp_start=j, hyp_end=q,
                          kind='D' if j == q else 'I' if p == i else 'mixed_or_S',
                          approx_start_ms=a, approx_end_ms=b, warning_ids=ids))

    def exact(i, end):
        return i in equal and all(equal.get(k) == equal[i]+k-i for k in range(i, end))

    # Digit runs must match in full, not just be a prefix of a longer number.
    numbers = list(re.finditer(r'\d+', ref))
    spans = {m.span() for m in re.finditer(r'\d+', hyp)}
    hits = sum(exact(i, e) and (equal[i], equal[e-1]+1) in spans
               for i, e in (m.span() for m in numbers))
    terms = {}
    for term in sorted({norm(w) for w in keywords}):
        if not term:
            raise ValueError('empty keyword')
        instances = list(re.finditer(re.escape(term), ref))
        terms[term] = fraction(sum(exact(*m.span()) for m in instances), len(instances))
    return dict(reference=n, hypothesis=len(hyp), matches=counts['='],
                edits={k: counts[k] for k in 'DSI'}, cer=ratio(len(ops)-counts['='], n),
                rates={k: ratio(counts[k], n) for k in 'DSI'}, digits=fraction(hits, len(numbers)),
                keywords=terms, groups=len(edits), group_counts=dict(Counter(e['kind'] for e in edits)),
                estimated_matches=dict(Counter('unknown' if e['warning_ids'] is None else
                                                'inside' if e['warning_ids'] else 'outside'
                                                for e in edits))), edits, equal, pos


def review_metrics(labels, regions, duration_ms, exhaustive=False):
    """One binary outcome per adjudicated target (not per warning)."""
    known = [x for x in labels if x.get('verdict') in ('error', 'normal')]
    errors = [x for x in known if x['verdict'] == 'error']
    normals = [x for x in known if x['verdict'] == 'normal']
    important = [x for x in errors if x.get('critical')]
    if regions is None:
        return dict(assessed=len(known), warnings=None)
    def ids(x):
        return overlaps(x['start_ms'], x['end_ms'], regions)
    def detected(rows):
        return fraction(sum(bool(ids(x)) for x in rows), len(rows))
    matched = {i for x in errors for i in ids(x)}
    false = len(regions) - len(matched) if exhaustive else None
    return dict(assessed=len(known), warnings=len(regions), error_recall=detected(errors),
                normal_fpr=detected(normals), critical_recall=detected(important),
                missed=[x['id'] for x in errors if not ids(x)],
                precision=fraction(len(matched), len(regions)) if exhaustive else None,
                unnecessary_per_hour=ratio(false * 3600000, duration_ms) if exhaustive else None)


def event_metrics(events, equal, pos, ref):
    """Require verified reference spans. Do not impute speakers or deleted-word times."""
    stats, mapped, boundary = {}, [], {'start_ms': [], 'end_ms': []}
    def add(key, hit):
        stats.setdefault(key, []).append(bool(hit))
    for e in events:
        i, end = e['span']
        if not 0 <= i < end <= len(ref) or ref[i:end] != norm(e['text']):
            raise ValueError('event text/span mismatch')
        linked = [equal[k] for k in range(i, end) if k in equal]
        exact = len(linked) == end-i and linked[-1]-linked[0]+1 == end-i
        for tag in e['tags']:
            add(tag + '_exact', exact)
        if 'utterance' in e['tags']:
            add('utterance_no_matched_chars_proxy', not linked)
        if not exact:
            continue
        first, last = linked[0], linked[-1]
        speakers = {pos[j].get('speaker') for j in linked}
        if e.get('speaker') and len(speakers) == 1 and next(iter(speakers)):
            mapped.append((e['speaker'], next(iter(speakers))))
        for key, idx, neighbor in [('start_ms', first, first-1), ('end_ms', last, last+1)]:
            if 0 <= neighbor < len(pos) and pos[neighbor] is pos[idx]:
                continue
            if e.get(key) is not None and pos[idx].get(key) is not None:
                boundary[key].append(abs(e[key]-pos[idx][key]))
    # Label-invariant speaker co-assignment. Report each class to expose imbalance.
    def pairs(items):
        return sum(n*(n-1)//2 for n in Counter(items).values())
    n = len(mapped)
    total = n*(n-1)//2
    same = pairs(a for a,b in mapped)
    predicted = pairs(b for a,b in mapped)
    correct = pairs(mapped)
    rates = {k: fraction(sum(v), len(v)) for k,v in stats.items()}
    rates['same_speaker'] = fraction(correct,same)
    rates['different_speaker'] = fraction(total-same-predicted+correct,total-same)
    return dict(events=len(events), speaker_events=len(mapped),
                exact=rates,
                boundaries={k: dict(n=len(v), median=float(np.median(v)) if v else None,
                                    p90=round(float(np.percentile(v, 90)),3) if v else None)
                            for k, v in boundary.items()})


def confirmed_clips(labels, result):
    """Separate paired sample metric. Requires full human text per interval, timed units."""
    rows = []
    words = []
    unavailable = False
    for segment in result['segments']:
        units = segment.get('units') or []
        if not units or ''.join(norm(u['text']) for u in units) != norm(segment['text']):
            unavailable = True
        for u in units:
            if u.get('start_ms') is None or u.get('end_ms') is None:
                unavailable = True
            else:
                words.append(((u['start_ms']+u['end_ms'])/2, norm(u['text'])))
    for x in labels:
        a,b = x['start_ms'],x['end_ms']
        ref = norm(x.get('text',''))
        if not ref or x.get('verdict') not in ('normal','error') or 'uncertain' in x.get('tags',[]):
            continue
        if any(max(a,y['start_ms']) < min(b,y['end_ms']) for y in rows):
            raise ValueError('Overlapping confirmed sample intervals')
        hyp = ''.join(w for t,w in words if a <= t < b)
        path = align(ref,hyp)
        rows.append(dict(id=x['id'], start_ms=a,end_ms=b,n=len(ref),
                         errors=sum(k!='=' for k,_,_ in path)))
    if unavailable:
        return dict(reason='missing_unit_boundaries',cer=None)
    return dict(samples=rows,cer=ratio(sum(x['errors'] for x in rows),sum(x['n'] for x in rows)))
