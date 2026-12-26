"""One continuous endpoint by nominal group. Python 3.10+."""
import csv, io, json, math, sys, sqlite3, hashlib, statistics as st, shutil, platform
from collections import Counter, defaultdict
from pathlib import Path
from contextlib import closing
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from itertools import combinations
import re

def require(ok,why):
    if not ok: raise ValueError(why)

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def dump(p,x):
    t=p.with_suffix(p.suffix+'.tmp')
    t.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf8')
    t.replace(p)

def load(p):
    return json.loads(p.read_text(encoding='utf-8-sig'))

def read(p,c):
    meta={'source_sha256':sha(p)}
    if c.get('table') or c.get('sql'):
        require(not Path(str(p)+'-wal').exists(),'export a consistent, closed SQLite snapshot first')
        with closing(sqlite3.connect(p.as_uri()+'?mode=ro',uri=True)) as db:
            db.execute('PRAGMA query_only=ON')
            tables=dict(db.execute("select name,sql from sqlite_master where type='table'"))
            views=dict(db.execute("select name,sql from sqlite_master where type='view'"))
            if c.get('sql'):
                q=c['sql']
                require(isinstance(q,str) and re.match(r'(?is)^\s*(select|with)\b',q)
                        and ';' not in q and '--' not in q and '/*' not in q,
                        'sql must be one read-only SELECT/WITH statement without comments or semicolons')
                cur=db.execute(q)
                cols=[d[0] for d in cur.description or []]
                data=cur.fetchall()
                meta.update(sql=q,ddl=tables,views=views,sqlite=sqlite3.sqlite_version)
            else:
                name=c['table']
                require(name in tables or name in views,'table/view absent; available '+repr(list(tables)+list(views)))
                q='SELECT * FROM "'+name.replace('"','""')+'"'
                cur=db.execute(q)
                cols=[d[0] for d in cur.description]
                data=cur.fetchall()
                meta.update(sql=q,ddl=(tables|views)[name],sqlite=sqlite3.sqlite_version)
    else:
        data=p.read_bytes()
        enc=c.get('encoding','utf-8-sig')
        try:
            text=data.decode(enc,errors='strict')
        except UnicodeDecodeError:
            if data[:2] in (b'\xff\xfe',b'\xfe\xff'): text=data.decode('utf-16',errors='strict')
            else: raise
        rows=csv.reader(io.StringIO(text,newline=''),delimiter=c.get('delimiter',','),strict=True)
        cols=next(rows,[])
        data=list(rows)
    require(data and len(cols)==len(set(cols)) and all(cols),'empty or repeated headers / empty table')
    require(all(len(row)==len(cols) for row in data),'ragged records')
    meta.update(columns=cols,n=len(data))
    return meta,[dict(zip(cols,r)) for r in data]

def q(a,p):
    b=sorted(a)
    v=(len(b)-1)*p
    i=int(v)
    return b[i]+(v-i)*(b[math.ceil(v)]-b[i])

def summary(a):
    return dict(n=len(a),mean=st.mean(a),sd=st.stdev(a) if len(a)>1 else None,
                min=min(a),q1=q(a,.25),median=q(a,.5),q3=q(a,.75),max=max(a))

def clean(raw,c):
    m=c['fields']
    require(set(m)=={'group','y','id'} and m['group'] and m['y'],'field roles')
    names=[x for x in m.values() if x is not None]
    require(len(set(names))==len(names) and set(names)<=raw[0].keys(),'mapping error '+repr(names))
    factor=Decimal(str(c['factor']))
    lo,hi=c['bounds']
    require(factor.is_finite() and factor>0 and c['basis'].strip() and c['unit'].strip(),'unit/basis')
    require('REPLACE_ME' not in c['unit'],'replace placeholder unit from autoplan draft')
    require((lo is None or hi is None or lo<hi) and type(c['independent']) is bool,'bounds/design')
    missing=set(c['missing']); censored=set(c['censored'])
    require(not missing & censored and '' in missing,'ambiguous markers')
    audit=[]; keys=defaultdict(list)
    for i,row in enumerate(raw,1):
        def field(k):
            v=row[m[k]]
            return '' if v is None else str(v).strip()
        key=field('id') if m['id'] else str(i)
        flags=[]
        g=field('group'); text=field('y')
        control=any(ord(ch)<32 for ch in g)
        if control: g=''.join(' ' if ord(ch)<32 else ch for ch in g)
        if key in missing: flags.append('no_id')
        if g in missing: flags.append('no_group')
        y=None; token=text
        if text in missing: flags.append('missing')
        elif text in censored: flags.append('censored')
        else:
            try:
                parse_text=text.translate(str.maketrans({'−':'-','－':'-','–':'-','．':'.','＋':'+','０':'0','１':'1','２':'2','３':'3','４':'4','５':'5','６':'6','７':'7','８':'8','９':'9'}))
                if re.fullmatch(r'[+-]?\d+,\d+',parse_text): parse_text=parse_text.replace(',','.')
                if not re.fullmatch(r'[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?',parse_text): raise InvalidOperation
                token=Decimal(parse_text)
                z=token*factor
                y=float(z)
                if not math.isfinite(y) or (not y and z): raise InvalidOperation
            except (InvalidOperation,OverflowError):
                flags.append('invalid');y=None;token=text
            if y is not None and ((lo is not None and y<lo) or (hi is not None and y>hi)): flags.append('outside')
        if control: flags.append('control')
        r=dict(row=i,id=key,group=g,y=y,flags=flags)
        audit.append(r)
        if key not in missing: keys[key].append((r,(g,token)))
    for records in keys.values():
        if len({t for r,t in records})>1:
            for r,t in records:r['flags'].insert(0,'conflict')
        else:
            for r,t in records[1:]:r['flags'].insert(0,'duplicate')
    cuts=[]
    active=audit
    for reason in ['conflict','duplicate','no_id','no_group','missing','censored','invalid','outside']:
        before=len(active)
        active=[r for r in active if reason not in r['flags']]
        vals=[r['y'] for r in active if r['y'] is not None]
        cuts.append(dict(rule=reason,removed=before-len(active),remaining=len(active),numeric=summary(vals) if vals else None))
    for r in audit:r['action']=next((f for f in r['flags'] if f in ('conflict','duplicate','no_id','no_group','missing','censored','invalid','outside')),'keep')
    return audit,cuts

def analyze(a,c):
    groups=defaultdict(list)
    for r in a:
        if r['action']=='keep':groups[r['group']].append(r['y'])
    require(groups,'no eligible records; review audit')
    stats={k:summary(v) for k,v in sorted(groups.items())}
    for r in a:
        if r['action']!='keep':continue
        s=stats[r['group']]; w=1.5*(s['q3']-s['q1'])
        r['screen']='small_n' if s['n']<4 else ('review' if not s['q1']-w<=r['y']<=s['q3']+w else 'inside')
    pairs=[]; warning='Descriptive only. Independence or distribution not established.'
    if c.get('welch') is True:
        require(c['independent'] and c.get('assumption_evidence') and len(groups)>=2,'document design and mean-model justification')
        require(all(s['n']>=2 and s['sd']>0 for s in stats.values()),'insufficient n or constant group')
        from scipy.stats import ttest_ind
        for x,y in combinations(stats,2):
            u=ttest_ind(groups[x],groups[y],equal_var=False)
            ci=u.confidence_interval()
            pairs.append(dict(left=x,right=y,difference=stats[x]['mean']-stats[y]['mean'],
                              t=float(u.statistic),df=float(u.df),p=float(u.pvalue),ci95=list(map(float,ci))))
        adj=0
        for i,r in enumerate(sorted(pairs,key=lambda z:z['p'])):
            adj=max(adj,min(1.,(len(pairs)-i)*r['p']))
            r['holm']=adj
        warning='Welch two-sided, left minus right. Marginal 95% intervals; Holm p across all pairs. '+c['assumption_evidence']
    return stats,pairs,warning

def render(d,c,stats,pairs,warning,a):
    import matplotlib as mpl
    mpl.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.font_manager import FontProperties,findfont
    from matplotlib.ft2font import FT2Font
    font=c.get('font','DejaVu Sans')
    face=FT2Font(findfont(FontProperties(family=font),fallback_to_default=False))
    require(all(face.get_char_index(ord(x)) for x in ''.join(stats)+c['unit']),'set font with full label coverage')
    require(len(stats)<=40,'split high-cardinality panel; retain full statistics')
    mpl.rcParams.update({'font.family':font,'text.parse_math':False,'svg.hashsalt':'audit1'})
    fig,ax=plt.subplots(figsize=(8,max(3,len(stats)*.51+1.6)),layout='constrained')
    labels=[];marks={}
    for i,(g,s) in enumerate(stats.items()):
        labels.append(f"{g} (n={s['n']})")
        rows=[r for r in a if r['action']=='keep' and r['group']==g]
        for j,r in enumerate(rows):
            h=i+.15+.11*((j*37)%17)/16
            name='obs_'+str(r['row'])
            ax.plot(r['y'],h,'x' if r['screen']=='review' else 'o',color='#27618c',alpha=.62,ms=4,gid=name)
            marks[name]=[r['y'],h]
        ax.plot([s['q1'],s['q3']],[i,i],color='black',lw=2,gid='iqr_'+str(i))
        ax.plot(s['median'],i,'D',color='black',ms=5,gid='median_'+str(i))
    ax.set_yticks(range(len(stats)),labels)
    ax.set_ylim(len(stats)-.55,-.35)
    ax.set_xlabel(c['fields']['y']+' ('+c['unit']+')')
    ax.spines[['top','right']].set_visible(False)
    ax.grid(axis='x',alpha=.2)
    fig.canvas.draw()
    require(all(face.get_char_index(ord(x)) for x in c['fields']['y']),'missing field glyph')
    require(ax.bbox.width>fig.bbox.width*.36,'shorten labels or split panels')
    fig.savefig(d/'plot.svg',metadata={'Date':None})
    fig.savefig(d/'plot.png',dpi=300)
    plt.close(fig)
    dump(d/'marks.json',marks)
    lines=['# '+str(c['case_id']),c['basis'],warning,
           'Complete eligible records only. Selection may bias summaries. No causal interpretation.',
           '![Observations](plot.png)',
           'Linear axis in '+c['unit']+'. Dots are records, crosses retained for review, vertical offset for visibility only. Black diamond = median, segment = Q1 to Q3 (linear interpolation), not a confidence interval.',
           'Disposition: '+json.dumps(Counter(r['action'] for r in a),sort_keys=True),
           'Source: raw.json (1-based record), audit.json, steps.json and plan.json. SD uses n-1.']
    for g,s in stats.items():lines.append(g+' | '+json.dumps(s,ensure_ascii=False))
    for r in pairs:lines.append(json.dumps(r,ensure_ascii=False))
    (d/'report.md').write_text('\n\n'.join(lines)+'\n',encoding='utf8')

def main(p,d):
    d.mkdir(parents=True,exist_ok=True)
    def log(stage,**kw):
        with (d/'events.jsonl').open('a',encoding='utf8') as f:
            print(json.dumps(dict(time=datetime.now(timezone.utc).isoformat(),stage=stage,**kw)),file=f)
    stage='input'
    try:
        c=load(p);src=(p.parent/c['source']).resolve()
        if c.get('table'):require(not Path(str(src)+'-wal').exists(),'close WAL first')
        code=Path(__file__).resolve()
        version=[sha(p),sha(src),sha(code),sha(code.with_name('verify.py'))]
        if (d/'lock.json').exists():require(load(d/'lock.json')==version,'changed input/code; choose new directory')
        else:
            require(not list(d.iterdir()) or all(t.name=='events.jsonl' for t in d.iterdir()),'choose empty run directory')
            dump(d/'lock.json',version)
        dump(d/'status.json',dict(case_id=c['case_id'],status='partial'))
        log(stage,hashes=version,python=platform.python_version())
        checkpoint=d/'checkpoint.json'
        files=['raw.json','source.json','audit.json','steps.json','plan.json','flow.py','verify.py']
        if checkpoint.exists() and all((d/k).exists() and sha(d/k)==load(checkpoint).get(k) for k in files):
            log('reuse_clean')
            a=load(d/'audit.json')
        else:
            stage='read'
            meta,raw=read(src,c)
            require(meta['source_sha256']==version[1]==sha(src),'source changed')
            dump(d/'source.json',meta);dump(d/'raw.json',raw);dump(d/'plan.json',c)
            for k in ['flow.py','verify.py']:shutil.copyfile(code.with_name(k),d/k)
            stage='clean'
            a,cuts=clean(raw,c)
            dump(d/'audit.json',a);dump(d/'steps.json',cuts)
            dump(checkpoint,{k:sha(d/k) for k in files})
            log(stage,n=len(a),eligible=cuts[-1]['remaining'])
        stage='statistics'
        stats,pairs,w=analyze(a,c)
        cleanrows=[r for r in a if r['action']=='keep']
        dump(d/'clean.json',cleanrows)
        dump(d/'statistics.json',stats);dump(d/'contrasts.json',pairs)
        log(stage,groups=len(stats),pairs=len(pairs))
        stage='render'
        render(d,c,stats,pairs,w,a)
        stage='verify'
        from verify import verify
        verify(d)
        versions={k:v.__version__ for k,v in sys.modules.items() if k in ('matplotlib','numpy','scipy')}
        dump(d/'analysis.json',dict(case_id=c['case_id'],status='verified_component',sources=load(d/'source.json'),
            results=stats,contrasts=pairs,uncertainty=w,changes=load(d/'steps.json'),
            review_rows=[r['row'] for r in cleanrows if r['screen']=='review'],versions=versions))
        dump(d/'hashes.json',{t.name:sha(t) for t in d.iterdir() if t.name not in ['hashes.json','events.jsonl','status.json'] and t.is_file()})
        log(stage,ok=True)
        dump(d/'status.json',dict(case_id=c['case_id'],status='verified_component'))
    except Exception as e:
        log(stage,error=str(e))
        if str(e) not in ['changed input/code; choose new directory','choose empty run directory'] and (d/'lock.json').exists():
            dump(d/'status.json',dict(status='failed',stage=stage,error=str(e)))
        raise

if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))
