"""Local, read-only inputs. No inference, no uploads, no agent required."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from metrics import confirmed_clips, compare, event_metrics, norm, review_metrics

HERE = Path(__file__).resolve().parent
APP = HERE.parents[2] / '완성품' / '프로그램'
RULE = 'nfc-no-space-punct-casefold/diag-D-I/v1'


def sha(path):
    with Path(path).open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def read(path):
    return json.loads(Path(path).read_text('utf-8-sig'))


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))


def identity(value):
    return hashlib.sha256(encoded(value).encode()).hexdigest()


def local(path):
    p = Path(path).resolve()
    if any((x / '.git').exists() for x in [p, *p.parents]):
        raise ValueError('Choose an output path outside Git')
    return p


def write(path, content):
    path = local(path)
    content = content if isinstance(content, str) else encoded(content) + '\n'
    raw = content.encode()
    if path.is_file() and path.stat().st_size == len(raw) and path.read_bytes() == raw:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as f:
        f.write(raw)


def file_at(base, spec):
    p = (base / spec['path']).resolve()
    if sha(p) != spec['sha256']:
        raise ValueError('Input hash mismatch')
    return p


def blocks(path, fmt):
    text = path.read_text('utf-8-sig')
    if fmt.startswith('script:'):
        data = json.loads(text)
        name = fmt.split(':',1)[1]
        row = data[name] if name else data
        return [(0, row.get('reference',''))]
    if fmt == 'text':
        return [(0, text)]
    if fmt != 'ai-md':
        raise ValueError('Unknown reference format')
    chunks = re.findall(r'^## (\d{2,}):(\d\d)\s*\n(.+)', text, re.M)
    if not chunks:
        raise ValueError('Missing AI blocks')
    return [(int(m)*60000 + int(s)*1000, t) for m, s, t in chunks]


def reference(base, case):
    spec = case['reference']
    raw = blocks(file_at(base, spec), spec['format'])
    text = ''.join(norm(re.sub(r'\[[^]]*\]', '', t) if spec['format']=='ai-md' else t)
                   for _, t in raw)
    if len(text) != spec['length'] or not text and not case.get('silence'):
        raise ValueError('Reference length mismatch')
    return text


def check_bounds(rows, duration):
    for r in rows:
        a, b = r['start_ms'], r['end_ms']
        if not (type(a) is int and type(b) is int and 0 <= a < b <= duration):
            raise ValueError('Invalid interval')


def load_result(path, case):
    d = read(path)
    job = {}
    if 'result_sha256' in d:
        job = d
        if job['status'] not in ('completed', 'partial') or not re.fullmatch('[0-9a-fA-F-]+', job['revision_id']):
            raise ValueError('No completed revision')
        path = file_at(path.parent, dict(path=job['revision_id']+'.json', sha256=job['result_sha256']))
        d = read(path)
        if any(d[k] != job[k] for k in ['revision_id','job_id','input_sha256']):
            raise ValueError('Revision mismatch')
        if case.get('pcm_sha256') and job['decoded']['sha256'] != case['pcm_sha256']:
            raise ValueError('Decoded PCM mismatch')
    if any(case[k] != d[k] for k in ('input_sha256','track','duration_ms')):
        raise ValueError('Different source, track or duration')
    return d, sha(path), job


def warnings(result, digest, path=None):
    if path:
        info = read(path)
        if info['result_sha256'] != digest:
            raise ValueError('Warning set / revision mismatch')
        return info['regions'], sha(path)
    if 'vad_evidence' not in result:
        return None, None
    sys.path.insert(0, str(APP))
    from quality import review_result
    return review_result(result)['regions'], sha(APP/'quality.py')


def runtime(result, job):
    stage = job.get('optional_stages', {})
    recorded = job.get('processing_seconds')
    times = [result.get('worker_seconds')] + [v.get('seconds') for v in stage.values()]
    suspect = recorded is not None and recorded + .01 < sum(t or 0 for t in times)
    return dict(status=job.get('status'), processing_s=None if suspect else recorded,
                raw_attempt_s=recorded, incomplete_clock=suspect,
                worker_s=dict(transcribe=result.get('worker_seconds'),
                              **{k:v.get('seconds') for k,v in stage.items()}),
                worker_peak_bytes=dict(transcribe=result.get('worker_peak_bytes'),
                                        **{k:v.get('peak_bytes') for k,v in stage.items()}),
                torch_reserved_peak_bytes={k:v.get('gpu_reserved_peak_bytes')
                                           for k,v in result.get('stage_execution', {}).items()},
                measured=None)


def performance(records, digest):
    import statistics
    if records['result_sha256'] != digest or not records['scope'] or not records['hardware']:
        raise ValueError('Missing measurement provenance')
    runs = records['runs']
    if not runs or any(type(r.get('success')) is not bool for r in runs):
        raise ValueError('Record each attempt')
    ok = [r for r in runs if r['success']]
    out = dict(attempts=len(runs), successes=len(ok), hardware=records['hardware'], scope=records['scope'])
    for key in ['wall_s', 'ram_peak_bytes', 'vram_peak_bytes','gpu_mean_w','gpu_wh','system_mean_w','system_wh']:
        vals = [r[key] for r in ok if r.get(key) is not None]
        if any(type(v) not in (int,float) or not 0 <= v < float('inf') for v in vals):
            raise ValueError('Invalid measurement')
        out[key] = dict(n=len(vals), median=statistics.median(vals), low=min(vals), high=max(vals)) if vals else None
    return out


def assess(base, case, path, alert_path=None, labels=None, measurements=None, truth=None):
    ref = reference(base, case)
    result, digest, job = load_result(path, case)
    regions, rule = warnings(result, digest, alert_path)
    if regions is not None:
        check_bounds(regions, case['duration_ms'])
    metrics, edits, equal, pos = compare(ref, result, regions, case.get('keywords', []))
    verified = []
    exhaustive = False
    if labels:
        if labels['case_hash'] != identity(case) or labels['result_sha256'] != digest:
            raise ValueError('Judgments are specific to one case and result')
        verified = labels['labels']
        check_bounds(verified, case['duration_ms'])
        if any(x['verdict'] not in ('error','normal','unsure') or
               (x['verdict']!='error' and (x.get('critical') or x.get('meaning_error'))) for x in verified):
            raise ValueError('Invalid user judgment')
        if len(set(x['id'] for x in verified)) != len(verified):
            raise ValueError('Repeated label')
        exhaustive = labels.get('coverage') == 'full'
        if exhaustive:
            cursor = 0
            for x in sorted(verified, key=lambda x:x['start_ms']):
                if x['start_ms'] != cursor or x['verdict'] not in ('error','normal'):
                    raise ValueError('Exhaustive labels must partition the entire timeline')
                cursor = x['end_ms']
            if cursor != case['duration_ms']:
                raise ValueError('Incomplete coverage')
    assessed = [x for x in verified if x['verdict'] in ('normal','error')]
    semantic = [x for x in assessed if type(x.get('meaning_error')) is bool]
    perf = runtime(result, job)
    if measurements:
        perf['measured'] = performance(measurements, digest)
    events = case.get('events', [])
    if events and case['reference']['level'] not in ('user','script'):
        raise ValueError('Only verified/scripted reference spans may enter event scoring')
    sample = None
    if truth:
        if truth['case_hash'] != identity(case):
            raise ValueError('Sample reference does not belong to this case')
        check_bounds(truth['labels'], case['duration_ms'])
        sample = confirmed_clips(truth['labels'], result)
    return dict(confirmed_sample=sample, result_sha256=digest, job_hash=sha(path) if job else None, warning_rule=rule,
                warning_hash=identity(regions), label_hash=identity(labels) if labels else None,
                measurement_hash=identity(measurements) if measurements else None,
                pcm_verified=bool(job and case.get('pcm_sha256')),
                engine=result.get('engine_id'), model_revision=result.get('model_revision'),
                settings=result.get('settings'), execution=result.get('stage_execution'),
                segments=len(result['segments']), performance=perf,
                verbatim=metrics, events=event_metrics(events, equal, pos, ref),
                meaning=dict(n=len(semantic), errors=sum(x['meaning_error'] for x in semantic) if semantic else None,
                             omissions=sum('omission' in x.get('tags',[]) and x['verdict']=='error'
                                           for x in assessed) if assessed else None),
                coverage='full' if exhaustive else 'sample',
                detection=review_metrics(verified, regions, case['duration_ms'], exhaustive),
                strata={s:review_metrics([x for x in verified if x.get('stratum') == s], regions,
                                          case['duration_ms']) for s in sorted({x.get('stratum') for x in verified
                                                                              if x.get('stratum')})}), edits


def markdown(bundle):
    def pct(v):
        return '미측정' if v is None else f'{100*v:.3f}%'
    def fmt(v):
        return '미측정' if v is None else v
    rows = [f"# {bundle['id']} · {bundle['split']} · 기준 {bundle['level']} {bundle['version']}",
            'AI 초안과의 차이는 잠정치입니다. 표적 검수 표본은 전체 성능을 대표하지 않습니다.',
            '|결과|기준 글자|CER|누락|교체|추가|숫자열 일치|차이 묶음|경고|처리 초|',
            '|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|']
    more = []
    for name, r in bundle['results'].items():
        v, d, p = r['verbatim'], r['detection'], r['performance']
        rows.append('|'+'|'.join(map(str, [name,v['reference'],pct(v['cer']),*[
            f"{v['edits'][k]} ({pct(v['rates'][k])})" for k in 'DSI'],
            f"{v['digits']['hits']}/{v['digits']['n']}",v['groups'],fmt(d['warnings']),fmt(p['processing_s'])]))+'|')
        more += ['', '## '+name,
                 '확정 표본 CER '+pct((r['confirmed_sample'] or {}).get('cer')),
                 '단계보다 짧은 작업 시간 제외' if p['incomplete_clock'] else '작업 기록 시간은 재개·부분 실행 여부 확인 필요', f"사용자 판정 {d['assessed']}개 · 의미 판정 {r['meaning']['n']}개",
                 f"검출률 {pct(d.get('error_recall',{}).get('rate'))} · 정상 오탐률 {pct(d.get('normal_fpr',{}).get('rate'))} · 중요 검출률 {pct(d.get('critical_recall',{}).get('rate'))}",
                 f"시간당 불필요 경고 {fmt(d.get('unnecessary_per_hour'))} · 경고 밖 오류 {len(d['missed']) if d.get('error_recall',{}).get('n') else '미측정'}",
                 f"의미 변경 {fmt(r['meaning']['errors'])} · 누락 표시 오류 {fmt(r['meaning']['omissions'])}",
                 '관심어 적중/전체 ' + (str(sum(x['hits'] for x in v['keywords'].values()))+'/'+str(sum(x['n'] for x in v['keywords'].values())) if v['keywords'] else '미측정'),
                 '정렬 경계 오차(ms) '+encoded(r['events']['boundaries']),
                 '작업자 시간(초) '+encoded(p['worker_s']), '작업자별 최고 메모리(바이트) '+encoded(p['worker_peak_bytes']),
                 'PyTorch 예약 최고치(바이트) '+encoded(p['torch_reserved_peak_bytes']),
                 '별도 계측 '+(encoded(p['measured']) if p['measured'] else '미측정')]
    return '\n\n'.join(rows[:2])+'\n\n'+'\n'.join(rows[2:]+more)+ '\n'


def options(pairs):
    result = {}
    for pair in pairs:
        name, p = pair.split('=',1)
        if not re.fullmatch(r'[\w-]+',name) or name in result:
            raise ValueError('Invalid or duplicate candidate name')
        result[name] = Path(p).resolve()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('case',type=Path)
    parser.add_argument('output',type=Path)
    parser.add_argument('--truth', type=Path, help='Confirmed FULL utterance text per adjudicated interval')
    for flag in ('candidate','warnings','labels','measurements'):
        parser.add_argument('--'+flag, action='append', default=[])
    args = parser.parse_args()
    base = args.case.resolve().parent
    case = read(args.case)
    if not re.fullmatch('[0-9a-f]{64}',case['input_sha256']) or case['duration_ms'] <= 0:
        raise ValueError('Invalid audio identity')
    if case['split'] not in ('development','holdout') or case['reference']['level'] not in ('ai','user','script'):
        raise ValueError('Invalid split or reference level')
    dest = local(args.output)
    truth = read(args.truth) if args.truth else None
    candidates = options(args.candidate) or {name:file_at(base,s) for name,s in case['candidates'].items()}
    flags = [options(values) for values in (args.warnings,args.labels,args.measurements)]
    if not candidates or any(set(flag)-set(candidates) for flag in flags):
        raise ValueError('Specify matching candidate names')
    bundle = dict(truth_hash=identity(truth) if truth else None,id=case['id'],split=case['split'],case_hash=identity(case),rule=RULE,
                  tool={n:sha(HERE/n) for n in ('evaluate.py','metrics.py')},
                  level=case['reference']['level'],version=case['reference']['version'],results={})
    for name, path in candidates.items():
        options([name+'=.'])
        w, labels, perf = flags
        result, edits = assess(base,case,path,w.get(name),read(labels[name]) if name in labels else None,
                               read(perf[name]) if name in perf else None,truth)
        bundle['results'][name] = result
        write(dest/(name+'.edits.json'), edits)
    write(dest/'report.json',bundle)
    write(dest/'report.md',markdown(bundle))
    print(markdown(bundle))


if __name__ == '__main__':
    main()
