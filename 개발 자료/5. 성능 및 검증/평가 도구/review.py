"""Freeze the first study's sample from existing evidence, or import manual labels."""
import argparse
from collections import Counter
import csv
import html
import os
from pathlib import Path
import re
import wave

from evaluate import (HERE, blocks, check_bounds, encoded, file_at, identity, load_result,
                      local, norm, read, reference, sha, warnings, write)
from metrics import compare, overlaps

TAGS = ['omission','response','overlap','name','term','number','unit','negative','nonverbal',
        'substitution','addition','timing','speaker','uncertain']


def ms(text):
    m, s = text.split(':')
    return int(m)*60000 + round(float(s)*1000)


def table(path):
    with path.open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def sample(seed, duration, primary, rows, regions, edits, ref, hyp):
    clips = []

    def add(a, b, group, origin, tags=(), pair=None):
        if overlaps(a, b, clips):
            return False
        clips.append(dict(id=f'R{len(clips)+1:02d}', start_ms=a, end_ms=b, stratum=group,
                          origin=origin, hints=list(tags), pair=pair))
        return True

    for n, (a, b, body) in enumerate(primary, 1):
        pair = [html.unescape(x.split('　',1)[1]) for x in re.search('<p>(.*?)</p>',body).group(1).split('<br>')]
        hints = [k for k, pat in [('overlap','겹|동시'),('omission','누락'),('meaning','의미')]
                 if re.search(pat,body)]
        if not add(int(a), int(b), 'major', n, hints, pair):
            raise ValueError('Overlapping original priorities')
    for i, row in enumerate(rows, 1):
        if '재확인' in row['청취상 주된 현상']:
            r = regions[i-1]
            a, b = r['start_ms'], r['end_ms']
            if not add(max(0,a-1400), min(duration,b+1400), 'uncertain', i, ['uncertain']):
                if not add(a,b,'uncertain',i,['uncertain']):
                    raise ValueError('Priority collision')
    # Deterministic spread across thirds; lexical candidates, not semantic verdicts.
    for key, pattern, bins in [('number',r'\d',3),('negative','않|못|없|안돼|안하|안해|아니',2)]:
        for part in range(bins):
            choices = []
            for i, e in enumerate(edits, 1):
                a, b = e['approx_start_ms'], e['approx_end_ms']
                if a is None or b is None or a*bins//duration != part:
                    continue
                token = ref[e['ref_start']:e['ref_end']]+' '+hyp[e['hyp_start']:e['hyp_end']]
                if re.search(pattern,token):
                    choices.append(('아니' in token, identity([seed,key,i]), i, a, b))
            for _, _, i, a, b in sorted(choices):
                if add(max(0,a-2500),min(duration,b+2500),key,i,[key]):
                    break
    for part in range(4):
        # No conditioning on text, CER or amount of speech.
        starts = range(duration*part//4, duration*(part+1)//4-6000, 1000)
        valid = [a for a in starts if not overlaps(a-500,a+6500,regions+clips)]
        if valid:
            a = min(valid, key=lambda x:identity([seed,part,x]))
            add(a,a+6000,'control',part+1)
    check_bounds(clips,duration)
    return clips


def prepare(base):
    c = read(base/'case.json')
    s = read(base/'sources.json')
    files = {k:file_at(base,s[k]) for k in ('pcm','judgments','edits','major','report')}
    if sha(files['pcm']) != c['pcm_sha256']:
        raise ValueError('Audio mismatch')
    with wave.open(str(files['pcm']),'rb') as f:
        if abs(1000*f.getnframes()/f.getframerate()-c['duration_ms']) > 1:
            raise ValueError('PCM duration')
    result, digest, _ = load_result(file_at(base,c['candidates']['Turbo']), c)
    regions, rule = warnings(result,digest)
    ref = reference(base,c)
    v, edits, equal, pos = compare(ref,result,regions)
    hyp = ''.join(norm(x['text']) for x in result['segments'])
    old = table(files['edits'])
    rows = table(files['judgments'])
    for e, row in zip(edits,old,strict=True):
        if (ref[e['ref_start']:e['ref_end']] != row['청취본'] or
                hyp[e['hyp_start']:e['hyp_end']] != row['기존 로컬']):
            raise ValueError('Historic edit mismatch')
    for i, (r, row) in enumerate(zip(regions,rows,strict=True),1):
        if (int(row['번호']),ms(row['시작']),ms(row['끝'])) != (i,r['start_ms'],r['end_ms']):
            raise ValueError('Historic warning mismatch')
    original = files['major'].read_text('utf-8-sig')
    primary = re.findall(r'<article data-a="(\d+)" data-b="(\d+)">(.*?)</article>', original,re.S)
    if (len(primary),len(edits),len(rows)) != (19,809,167):
        raise ValueError('First study source counts changed')
    clips = sample(s['seed'],c['duration_ms'],primary,rows,regions,edits,ref,hyp)
    units = blocks(file_at(base,c['reference']),c['reference']['format'])
    meta = []
    cursor = 0
    for i,(start,t) in enumerate(units):
        notes = ' '.join(re.findall(r'\[([^]]*)\]',t))
        tags = [key for key, pat in [('overlap','겹|동시'),('uncertain','불명|불확|불분'),
                                    ('nonverbal','웃음|한숨|기침'),('number',r'\d'),
                                    ('response',r'\b(네|예|어|음|응|아)\b'),
                                    ('unit',r'\d+\s*(?:만|원|명|시|분|년|월|일|개|번)')]
                if re.search(pat,notes if key in ('overlap','uncertain','nonverbal') else t)]
        n = len(norm(re.sub(r'\[[^]]*\]','',t)))
        meta.append(dict(block=i+1,window_ms=[start,units[i+1][0] if i+1<len(units) else c['duration_ms']],
                         span=[cursor,cursor+n],ai_hints=tags,speaker=None,confirmed=False))
        cursor += n
    for clip in clips:
        a,b = clip['start_ms'],clip['end_ms']
        clip['warning_ids'] = overlaps(a,b,regions)
        if not clip['pair']:
            nearby = [i for i,j in equal.items() if pos[j].get('start_ms') is not None and
                      pos[j].get('end_ms') is not None and pos[j]['start_ms']<b and a<pos[j]['end_ms']]
            text = ref[max(0,min(nearby)-5):max(nearby)+6] if nearby else ''
            local_text = ' '.join(u['text'] for seg in result['segments'] for u in (seg.get('units') or [seg])
                                  if u.get('start_ms') is not None and u.get('end_ms') is not None
                                  and u['start_ms']<b and a<u['end_ms'])
            clip['pair'] = [text,local_text]
    plan = dict(case_hash=identity(c),sources_hash=identity(s),result_sha256=digest,
                pcm_hash=c['pcm_sha256'],warning_rule=rule,warning_hash=identity(regions),tags=TAGS,clips=clips)
    write(base/'plan.json',plan)
    write(base/'draft-1.json',dict(reference=c['reference'],blocks=meta,
          ai_only=[dict(id=i+1,category=r['청취상 주된 현상'],start_ms=ms(r['시작']),end_ms=ms(r['끝']))
                   for i,r in enumerate(rows)]))
    write(base/'confirmed-v0.json',dict(version=0,previous=None,coverage='sample',labels=[],
          plan_hash=identity(plan),case_hash=identity(c),result_sha256=digest))
    media = os.path.relpath(files['pcm'],base).replace('\\','/')
    page = (HERE/'review.html').read_text('utf8').replace('/*DATA*/',encoded(dict(
        plan=plan,key=identity(plan),media=media)).replace('<',r'\u003c'))
    write(base/'검수.html',page)
    print('validated',len(old),len(rows),'blocks',len(meta))
    for group in sorted(set(x['stratum'] for x in clips)):
        selected = [x for x in clips if x['stratum']==group]
        print(group,len(selected),sum(x['end_ms']-x['start_ms'] for x in selected))
    print('total ms',sum(x['end_ms']-x['start_ms'] for x in clips))


def import_labels(base, answers, reason):
    plan, case = read(base/'plan.json'),read(base/'case.json')
    if (answers['key'] != identity(plan) or plan['case_hash'] != identity(case)
            or not reason.strip()):
        raise ValueError('Check case, sample and reason')
    choices = {x['id']:x for x in plan['clips']}
    v = 0
    previous = None
    while (base/f'confirmed-v{v}.json').exists():
        path = base/f'confirmed-v{v}.json'
        latest = read(path)
        if latest['version'] != v or latest['previous'] != previous or latest['plan_hash'] != identity(plan):
            raise ValueError('Broken history')
        previous = sha(path)
        v += 1
    merged = {x['id']:x for x in latest['labels']}
    changed = []
    for key, rec in sorted(answers['answers'].items()):
        clip = choices[key]
        if rec['verdict'] not in ('normal','error','unsure') or not set(rec['tags']) <= set(TAGS):
            raise ValueError('Invalid verdict or tags')
        if not (type(rec['critical']) is bool and rec.get('meaning_error') in (None,False,True)):
            raise ValueError('Invalid severity')
        if rec['verdict'] != 'error' and (rec['critical'] or rec.get('meaning_error')):
            raise ValueError('Severity without error')
        a,b = rec['start_ms'],rec['end_ms']
        check_bounds([rec],clip['end_ms'])
        if a < clip['start_ms']:
            raise ValueError('Outside target')
        if rec['verdict']=='unsure' and rec['text']:
            raise ValueError('Uncertain text cannot be ground truth')
        item = dict(rec,id=key,stratum=clip['stratum'])
        if merged.get(key) != item:
            merged[key] = item
            changed.append(key)
    if not changed:
        raise ValueError('No updates')
    doc = dict(latest,version=v,previous=previous,reason=reason,changed=changed,
               labels=[merged[k] for k in sorted(merged)])
    write(base/f'confirmed-v{v}.json',doc)
    print('revision',v,'changes',len(changed))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('base',type=Path)
    p.add_argument('--import-json',type=Path)
    p.add_argument('--reason')
    args = p.parse_args()
    if args.import_json:
        import_labels(local(args.base),read(args.import_json),args.reason or '')
    else:
        prepare(local(args.base))
