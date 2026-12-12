"""Register a new plain-text reference and freeze the comparison split outside Git."""
import argparse
import os
from pathlib import Path
import re

from evaluate import load_result, local, norm, read, sha, write


def register(root, name, split, job_path, reference, level, version, terms, silence):
    root = local(root)
    if not re.fullmatch(r'[\w-]+',name):
        raise ValueError('Invalid case id')
    base = root/name
    job_path, reference = job_path.resolve(), reference.resolve()
    if reference.suffix.lower() != '.txt':
        raise ValueError('Use plain transcription without headings or metadata')
    job = read(job_path)
    result_file = job_path.parent / (job['revision_id']+'.json')
    if result_file.resolve().parent != job_path.parent or sha(result_file) != job['result_sha256']:
        raise ValueError('Bad job result')
    d = read(result_file)
    pcm = job['decoded']['sha256']
    for manifest in root.rglob('case.json'):
        old = read(manifest)
        if old['input_sha256'] == d['input_sha256'] or old.get('pcm_sha256') == pcm:
            if old['split'] != split:
                raise ValueError('Audio already registered in a different split')
    def spec(path):
        try:
            rel = os.path.relpath(path,base)
        except ValueError:
            rel = str(path)
        return dict(path=rel,sha256=sha(path))
    n = len(norm(reference.read_text('utf-8-sig')))
    if (n==0) != silence:
        raise ValueError('Check --silence and the transcript')
    case = dict(id=name, split=split, input_sha256=d['input_sha256'], pcm_sha256=pcm,
                track=d['track'], duration_ms=d['duration_ms'], silence=silence,keywords=terms,
                reference=dict(**spec(reference),format='text',level=level,version=version,length=n),
                candidates={'baseline':spec(job_path)})
    load_result(job_path,case)
    write(base/'case.json',case)


if __name__=='__main__':
    p = argparse.ArgumentParser()
    p.add_argument('root',type=Path)
    p.add_argument('name')
    p.add_argument('job',type=Path)
    p.add_argument('reference',type=Path)
    p.add_argument('--split',choices=['development','holdout'],required=True)
    p.add_argument('--level',choices=['ai','user','script'],required=True)
    p.add_argument('--version',required=True)
    p.add_argument('--keyword',action='append',default=[])
    p.add_argument('--silence',action='store_true')
    args = p.parse_args()
    register(args.root,args.name,args.split,args.job,args.reference,args.level,args.version,
             args.keyword,args.silence)
