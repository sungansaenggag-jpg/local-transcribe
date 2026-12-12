"""Small, self-contained tests: no private inputs, models, agent or GPU."""
import random
import tempfile
from pathlib import Path
import unittest

from evaluate import (assess, identity, load_result, norm, performance, reference, runtime,
                      sha, write, read)
from metrics import align, compare, confirmed_clips, event_metrics, overlaps, review_metrics
from register import register
from review import import_labels


def oracle(a,b):
    d = [list(range(len(b)+1))]
    for i,x in enumerate(a):
        r = [i+1]
        for j,y in enumerate(b):
            r.append(min(d[i][j]+(x!=y),d[i][j+1]+1,r[-1]+1))
        d.append(r)
    i,j = len(a),len(b)
    path = []
    while i or j:
        if i and j and d[i][j]==d[i-1][j-1]+(a[i-1]!=b[j-1]):
            i-=1
            j-=1
            k = 'S' if a[i]!=b[j] else '='
        elif i and d[i][j]==d[i-1][j]+1:
            i-=1
            k='D'
        else:
            j-=1
            k='I'
        path.append((k,i,j))
    return path[::-1]


def span(a,b,**kwargs):
    return dict(start_ms=a,end_ms=b,**kwargs)


def result(text):
    units = [span(i*100,i*100+100,text=t,speaker=str(i%2)) for i,t in enumerate(text)]
    return dict(input_sha256='a'*64,track=0,duration_ms=1000,segments=[span(0,1000,text=text,units=units)],
                revision_id='abc',job_id='test')


class Metrics(unittest.TestCase):
    def test_oracle(self):
        rng=random.Random(37)
        for _ in range(300):
            a,b=(''.join(rng.choices('ㄱ예네1',k=rng.randrange(21))) for _ in range(2))
            self.assertEqual(align(a,b),oracle(a,b))

    def test_verbatim(self):
        self.assertEqual(norm('가! 네, 네 … A 1?'),'가네네a1')
        r,ed,_,_=compare('네네네',result('네'),[])
        self.assertEqual((r['edits']['D'],len(ed)),(2,1))

    def test_long_deletion(self):
        self.assertEqual(len(align('a'*33001,'')),33001)

    def test_number_and_keywords(self):
        r,*_=compare('12월',result('123월'),[],['12월'])
        self.assertEqual((r['digits']['hits'],r['keywords']['12월']['hits']),(0,0))

    def test_silence(self):
        r,*_=compare('',result('추가'),[])
        self.assertIsNone(r['cer'])
        self.assertEqual(r['edits']['I'],2)

    def test_detection(self):
        labels=[span(0,100,id='a',verdict='error',critical=True),span(100,200,id='b',verdict='normal'),
                span(200,300,id='c',verdict='error')]
        alerts=[span(0,1),span(2,3),span(100,200)]
        r=review_metrics(labels,alerts,300)
        self.assertEqual(r['error_recall']['hits'],1)
        self.assertEqual(r['normal_fpr']['rate'],1)
        self.assertEqual(r['missed'],['c'])
        self.assertIsNone(r['unnecessary_per_hour'])
        self.assertEqual(review_metrics(labels,alerts,300,True)['unnecessary_per_hour'],12000)
        self.assertIsNone(review_metrics([],alerts,300)['error_recall']['rate'])
        self.assertEqual(overlaps(50,50,alerts),[])

    def test_events(self):
        _,_,links,tokens=compare('가나',result('가나'),[])
        events=[dict(text=c,span=[i,i+1],tags=['response','overlap'],speaker=s,start_ms=10+i*100)
                for i,(c,s) in enumerate(zip('가나','BA'))]
        m=event_metrics(events,links,tokens,'가나')
        self.assertEqual(m['boundaries']['start_ms']['median'],10)
        self.assertEqual(m['exact']['different_speaker']['rate'],1)
        self.assertEqual(m['exact']['overlap_exact']['hits'],2)
        with self.assertRaises(ValueError):
            event_metrics(events,links,tokens,'다나')

    def test_sample(self):
        r=span(0,100,text='가',verdict='error',id='x')
        self.assertEqual(confirmed_clips([r],result('나가'))['cer'],1)
        self.assertIsNone(confirmed_clips([dict(r,verdict='unsure')],result('가'))['cer'])
        with self.assertRaises(ValueError):
            confirmed_clips([r,r],result('가'))

    def test_clocks(self):
        self.assertIsNone(runtime(dict(worker_seconds=9),dict(processing_seconds=.1))['processing_s'])
        r=performance(dict(result_sha256='x',scope='all',hardware='mock',
                           runs=[dict(success=False),dict(success=True,wall_s=4),dict(success=True,wall_s=8)]),'x')
        self.assertEqual((r['wall_s']['median'],r['attempts'],r['system_wh']),(6,3,None))


class Files(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base=Path(tmp.name)
        self.doc=result('네')
        self.job=self.base/'job.json'
        self.ref=self.base/'ref.txt'
        write(self.ref,'네')
        p=self.base/'abc.json'
        write(p,self.doc)
        write(self.job,dict(result_sha256=sha(p),decoded=dict(sha256='b'*64),revision_id='abc',
                            status='completed',input_sha256='a'*64,job_id='test'))
        self.register('first','development')
        self.case=read(self.base/'first/case.json')

    def register(self,name,split):
        register(self.base,name,split,self.job,self.ref,'user','v1',[],False)

    def test_split(self):
        with self.assertRaises(ValueError):
            self.register('other','holdout')

    def test_mismatch(self):
        for key,value in [('duration_ms',99),('input_sha256','d'*64),('track',1),('pcm_sha256','e'*64)]:
            with self.assertRaises(ValueError):
                load_result(self.job, self.case|{key:value})
        with self.assertRaises(FileExistsError):
            write(self.ref,'바뀜')
        self.ref.write_text('변조',encoding='utf8')
        with self.assertRaises(ValueError):
            reference(self.base/'first',self.case)

    def test_history(self):
        plan=dict(case_hash=identity(self.case),clips=[span(0,100,id='A',stratum='control')])
        write(self.base/'case.json',self.case)
        write(self.base/'plan.json',plan)
        write(self.base/'confirmed-v0.json',dict(previous=None,labels=[],version=0,plan_hash=identity(plan)))
        a=dict(key=identity(plan),answers={'A':span(0,100,verdict='normal',text='네',critical=False,tags=[])})
        import_labels(self.base,a,'test')
        with self.assertRaises(ValueError):
            import_labels(self.base,a,'duplicate')
        a['answers']['A']['end_ms']=90
        import_labels(self.base,a,'changed')
        self.assertEqual(read(self.base/'confirmed-v2.json')['previous'],sha(self.base/'confirmed-v1.json'))

    def test_binding(self):
        l=dict(case_hash=identity(self.case),result_sha256='z',labels=[])
        with self.assertRaises(ValueError):
            assess(self.base/'first',self.case,self.job,labels=l)
        l.update(coverage='full',result_sha256=sha(self.base/'abc.json'))
        with self.assertRaises(ValueError):
            assess(self.base/'first',self.case,self.job,labels=l)

    def test_replay_warning_rules(self):
        d=sha(self.base/'abc.json')
        l=dict(case_hash=identity(self.case),result_sha256=d,labels=[span(0,100,id='1',verdict='error')])
        for n in (0,1):
            w=self.base/(str(n)+'.json')
            write(w,dict(result_sha256=d,regions=[span(0,20)]*n))
            report,_=assess(self.base/'first',self.case,self.job,w,l)
            self.assertEqual(report['detection']['error_recall']['hits'],n)


if __name__=='__main__':
    unittest.main()
