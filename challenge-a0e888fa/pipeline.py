"""Dictionary-bound batch cleaning. Python standard library only."""
from pathlib import Path
import csv,io,sys,json,hashlib,shutil,tempfile,traceback
from collections import defaultdict,Counter
from decimal import Decimal as D
from clean import run,write,dump,require,unique,norm,guard
from verify import verify

def read(p):
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)

def rows(p):
    with p.open(encoding='utf8',newline='') as f:
        return list(csv.DictReader(f,strict=True))

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def inputs(folder):
    spec=read(folder/'batch.json')
    rules=read(folder/'rules.json')
    require(spec['files'] and spec['order_ref'].strip(),'source order basis required')
    schema=spec['fields']
    for col,v in schema.items():
        require(all(v[k].strip() for k in ('meaning','type','rule','ref')),col+' missing field definition')
    data=[];origin=[];index=[]
    for i,s in enumerate(spec['files'],1):
        f=folder/f'input-{i}.bin'
        text=f.read_bytes().decode(s['encoding'],errors='strict')
        reader=csv.reader(io.StringIO(text,newline=''),delimiter=s['delimiter'],strict=True)
        names=next(reader,[])
        m=s['map']
        require(len(names)==len(set(names)) and set(names)==set(m) and len(names)==len(schema) and set(m.values())==set(schema),f'file {i} schema mismatch')
        require(s['ref'].strip() and s['version'].strip(),'missing source/version')
        count=0
        for count,values in enumerate(reader,1):
            require(len(names)==len(values),f'file {i} record {count} ragged')
            row={m[k]:v for k,v in zip(names,values)}
            data.append([row[k] for k in schema])
            origin.append([len(data),i,count,reader.line_num])
        index.append(dict(file=i,name=s['path'],version=s['version'],count=count,sha256=sha(f),map=m,ref=s['ref']))
    write(folder/'merged.csv',schema,data)
    write(folder/'origin.csv',['record','file','source_record','line_end'],origin)
    dump(folder/'sources.json',index)
    rules.update(encoding='utf-8',delimiter=',')
    # Keep original field order, including wide metric order.
    (folder/'effective.json').write_text(json.dumps(rules,ensure_ascii=False),encoding='utf8')
    run(folder/'merged.csv',folder/'effective.json',folder/'qc')

def finish(folder):
    q=folder/'qc'
    verify(q)
    spec=read(folder/'batch.json')
    cfg=read(q/'rules.json')
    raw=rows(folder/'merged.csv')
    allrows=rows(q/'all.csv')
    origin=rows(folder/'origin.csv')
    log=[json.loads(line) for line in (q/'audit.jsonl').read_text(encoding='utf8').split('\n') if line]
    out=[r.copy() for r in raw]
    fieldunits={};used={};issues=[];bucket=defaultdict(list)
    for t,r in zip(log,allrows):
        i=t['record']-1
        col=t['field'];unit=t['unit_field']
        target=t['target'] or ''
        out[i].update(zip(cfg['key'],t['key']))
        out[i][col]=r['qc_value']
        if unit:
            require(used.setdefault((i,unit),target)==target,'incompatible targets for shared unit column')
            out[i][unit]=target
        else:fieldunits[col]=target
        if 'long' in cfg:out[i][cfg['long']['metric']]=t['metric']
        bucket[col,t['metric']].append((i,t))
        if t['flags'] or t['action']!='keep':
            issues.append([t['id'],origin[i]['file'],origin[i]['source_record'],col,t['metric'],raw[i][col],
                           t['raw_unit'],t['state'],t['decision'],t['action'],r['qc_flags'],t['ref']])
    header=list(spec['fields'])
    write(folder/'aligned.csv',header,([r[k] for k in header] for r in out))
    write(folder/'issues.csv',['id','file','source_record','field','metric','raw','unit','state','decision','action','flags','ref'],issues)
    aligned=rows(folder/'aligned.csv')
    require(len(aligned)==len(raw)==len(origin),'projection cardinality')
    kept={int(r['qc_id']):r for r in rows(q/'clean.csv')}
    for t in log:
        row=aligned[t['record']-1];n=t['id']
        require(row[t['field']]==(kept[n]['qc_value'] if n in kept else ''),f'projection id {n}')
        if n in kept and t['unit_field']:require(row[t['unit_field']]==kept[n]['qc_unit'],f'unit id {n}')
    for i,row in enumerate(aligned):
        for col in cfg['compare']+cfg['ignore']:require(row[col]==raw[i][col],f'protected column {col}')
    report=[]
    for col,metric in sorted(bucket):
        g=bucket[col,metric]
        vals=[D(aligned[i][col]) for i,t in g if aligned[i][col]!='']
        decisions=Counter(t['action'] for i,t in g)
        require(len(vals)==decisions['keep'] and len(g)==len(vals)+decisions['duplicate']+decisions['review'],'balance '+col)
        report.append(dict(field=col,metric=metric,unit=cfg['metrics'].get(metric,{}).get('target'),
            source_n=len(g),source_blank=sum(not norm(raw[i][col]) for i,t in g),
            final_null=len(g)-len(vals),usable=len(vals),zero=vals.count(0),
            minimum=str(min(vals)) if vals else None,maximum=str(max(vals)) if vals else None,
            states=Counter(t['state'] for i,t in g),actions=decisions,
            retained_warnings=sum('soft_warning' in t['flags'] and t['id'] in kept for i,t in g),
            scaled=sum('scale' in t['steps'] and t['id'] in kept for i,t in g),
            conflict_groups=len({t['group'] for i,t in g if t['decision']=='conflict'}),
            ref=cfg['metrics'].get(metric,{}).get('ref',cfg['source'])))
    require(sum(r['usable'] for r in report)==len(kept),'retained count')
    dump(folder/'balance.json',dict(records=len(raw),cells=len(log),kept=len(kept),issue_rows=len(issues),
        fixed_targets=fieldunits,by_field_metric=report,empty=not raw))
    dump(folder/'schema.json',dict(fields=spec['fields'],keys=cfg['key'],metrics=cfg['metrics'],
        null_policy='empty measurement = excluded, join by record/field to audit',order_ref=spec['order_ref']))

def snapshot(folder):
    return {p.relative_to(folder).as_posix():sha(p) for p in folder.rglob('*') if p.is_file() and p!=folder/'seal.json' and '__pycache__' not in p.parts}

def check(folder):
    verify(folder/'qc')
    with tempfile.TemporaryDirectory() as tmp:
        dest=Path(tmp)
        for p in [folder/'batch.json',folder/'rules.json',*folder.glob('input-*.bin')]:
            shutil.copyfile(p,dest/p.name)
        inputs(dest);finish(dest)
        for name,h in snapshot(dest).items():
            if name!='qc/run.json':
                require((folder/name).is_file() and sha(folder/name)==h,'replay mismatch '+name)
    require(snapshot(folder)==read(folder/'seal.json'),'package digest mismatch')
    print('BATCH VERIFIED',read(folder/'balance.json')['kept'],'retained')

def build(spec,folder):
    folder.mkdir(parents=True,exist_ok=False)
    try:
        batch=read(spec)
        shutil.copyfile(spec,folder/'batch.json')
        shutil.copyfile(spec.parent/batch['rules'],folder/'rules.json')
        for i,s in enumerate(batch['files'],1):shutil.copyfile(spec.parent/s['path'],folder/f'input-{i}.bin')
        for name in ('clean.py','verify.py','pipeline.py'):shutil.copyfile(Path(__file__).with_name(name),folder/name)
        inputs(folder);finish(folder)
        dump(folder/'seal.json',snapshot(folder))
        check(folder)
    except Exception:
        (folder/'FAILED.txt').write_text(traceback.format_exc(),encoding='utf8')
        raise

def _cli():
    if len(sys.argv)==4 and sys.argv[1]=='run':build(Path(sys.argv[2]),Path(sys.argv[3]))
    elif len(sys.argv)==3 and sys.argv[1]=='check':check(Path(sys.argv[2]))
    else:raise ValueError('pipeline.py run batch.json NEW_DIRECTORY | check DIRECTORY')

if __name__=='__main__':
    sys.exit(guard(sys.argv[1] if len(sys.argv)>1 else 'pipeline',_cli))
