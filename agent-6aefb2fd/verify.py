"""Independent checks on persisted outputs. No import from flow."""
from pathlib import Path
import hashlib, json, math, re, sqlite3, sys, statistics, xml.etree.ElementTree as ET
from collections import Counter

def check(b,msg):
    if not b:raise ValueError(msg)

_TR=str.maketrans({'−':'-','－':'-','–':'-','．':'.','＋':'+','０':'0','１':'1','２':'2','３':'3','４':'4','５':'5','６':'6','７':'7','８':'8','９':'9'})
def fnum(s):
    s=str(s).strip().translate(_TR)
    if re.fullmatch(r'[+-]?\d+,\d+',s): s=s.replace(',','.')
    return float(s)

def verify(d,final=False):
    def get(k):return json.loads((d/(k+'.json')).read_text(encoding='utf8'))
    if final:
        check(get('status')['status']=='verified_component','incomplete run')
    a=get('audit'); raw=get('raw'); rows=get('clean');stats=get('statistics')
    c=get('plan');m=c['fields']
    check(len(a)==len(raw)==get('source')['n'],'source size')
    check([r['row'] for r in a]==list(range(1,len(a)+1)),'lineage')
    check([r for r in a if r['action']=='keep']==[{k:v for k,v in r.items() if k!='screen'} for r in rows],'population')
    steps=get('steps')
    n=len(raw)
    for s in steps:
        lost=sum(r['action']==s['rule'] for r in a)
        n-=lost
        check(lost==s['removed'] and n==s['remaining'],'attrition')
    check(n==len(rows)==len(set(r['id'] for r in rows)),'row conservation')
    db=sqlite3.connect(':memory:')
    db.execute('create table obs(i integer primary key,g text,x real)')
    for r in rows:
        src=raw[r['row']-1]
        x=fnum(src[m['y']])*c['factor']
        gv=''.join(' ' if ord(ch)<32 else ch for ch in str(src[m['group']]).strip())
        check(gv==r['group'] and math.isclose(x,r['y'],rel_tol=1e-12),'source mapping')
        db.execute('insert into obs values (?,?,?)',(r['row'],r['group'],x))
    report=(d/'report.md').read_text(encoding='utf8')
    check(len(stats)==db.execute('select count(distinct g) from obs').fetchone()[0],'groups')
    xml=ET.parse(d/'plot.svg')
    nodes={e.get('id'):e for e in xml.iter() if e.get('id')}
    marks=get('marks')
    check(set(marks)=={'obs_'+str(r['row']) for r in rows}=={i for i in nodes if i.startswith('obs_')},'SVG ids')
    def point(name):
        u=nodes[name].find('.//{*}use')
        return float(u.get('x')),float(u.get('y'))
    xy=[]
    for k,(x,h) in marks.items():
        check(x==a[int(k[4:])-1]['y'],'mark source')
        xy.append((x,h,*point(k)))
    def affine(j):
        low=min(xy,key=lambda r:r[j]);high=max(xy,key=lambda r:r[j])
        span=high[j]-low[j]
        slope=(high[j+2]-low[j+2])/span if span else 0
        check(slope>0 or not span,'axis direction')
        return lambda v:low[j+2]+slope*(v-low[j])
    fx,fy=affine(0),affine(1)
    for x,h,u,v in xy:check(abs(u-fx(x))<.001 and abs(v-fy(h))<.001,'SVG geometry')
    for i,g in enumerate(stats):
        s=stats[g]
        size,avg,lo,hi=db.execute('select count(*),avg(x),min(x),max(x) from obs where g=?',(g,)).fetchone()
        vals=[v for v, in db.execute('select x from obs where g=? order by x',(g,))]
        qs=statistics.quantiles(vals,n=4,method='inclusive') if size>1 else vals*3
        for key,value in zip(['n','mean','min','max','q1','median','q3'],[size,avg,lo,hi,*qs]):
            check(math.isclose(s[key],value,rel_tol=1e-10,abs_tol=1e-12),'SQL/quantile '+key)
        if size>1:
            sd=math.sqrt(db.execute('select sum((x-?)*(x-?)) from obs where g=?',(avg,avg,g)).fetchone()[0]/(size-1))
            check(math.isclose(sd,s['sd'],rel_tol=1e-9,abs_tol=1e-12),'SD')
        else:check(s['sd'] is None,'singleton SD')
        check(g+' | '+json.dumps(s,ensure_ascii=False) in report,'report mismatch')
        check(abs(point('median_'+str(i))[0]-fx(s['median']))<.001,'median position')
        path=nodes['iqr_'+str(i)].find('.//{*}path').get('d').split()
        check(abs(float(path[1])-fx(s['q1']))<.001 and abs(float(path[4])-fx(s['q3']))<.001,'IQR position')
        for r in rows:
            if r['group']==g:check(.14<marks['obs_'+str(r['row'])][1]-i<.27,'panel')
    for test in get('contrasts'):
        check(json.dumps(test,ensure_ascii=False) in report and 0<=test['p']<=test['holm']<=1,'contrast')
    if final:
        check(get('analysis')['results']==stats,'analysis mismatch')
        for k,h in get('hashes').items():check(hashlib.sha256((d/k).read_bytes()).hexdigest()==h,'file changed '+k)
    print('VERIFIED',len(raw),'records',n,'eligible',len(stats),'groups')

if __name__=='__main__':verify(Path(sys.argv[1]),True)
