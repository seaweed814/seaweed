"""Scan an unknown case.json for template, starting deck, source docs and fixed constraints.

This is an input-discovery DRAFT: it resolves existing files, reports guesses and writes an
options.json skeleton for scaffold.py / migrate.py. It never invents case facts and never
modifies inputs. The agent must confirm every mapping against task.md and the real files.
"""
import argparse,json,re,sys
from pathlib import Path

def walk(obj,path=()):
    if isinstance(obj,dict):
        for k,v in obj.items():yield from walk(v,path+(str(k),))
    elif isinstance(obj,list):
        for i,v in enumerate(obj):yield from walk(v,path+(str(i),))
    else:yield path,obj

def flatstr(v):
    if isinstance(v,str):return ' '.join(v.split())
    if isinstance(v,(int,float)) and not isinstance(v,bool):return str(v)
    return ''

def num_from(v):
    if isinstance(v,bool):return None
    if isinstance(v,(int,float)):return int(round(v))
    s=flatstr(v).lower()
    m=re.search(r'(?<![\d.])(\d+(?:\.\d+)?)\s*(seconds?|secs?|s|分钟|分|min(?:utes?)?|小时|h)\b',s)
    if m:
        x=float(m.group(1));u=m.group(2)
        return int(round(x*(60 if u.startswith(('min','分')) or u in ('分','分钟') else 3600 if u in ('h','小时') else 1)))
    m=re.fullmatch(r'\s*(\d+)\s*',s)
    return int(m.group(1)) if m else None

def norm_file(v,case_dir,extra_roots):
    s=flatstr(v)
    if not s or re.match(r'^(https?://|data:)',s,re.I):return None
    s=s.strip('`"\'')
    p=Path(s)
    tries=[p] if p.is_absolute() else [case_dir/p,Path('/input')/p,Path('/app/work')/p]+[r/p for r in extra_roots]
    for x in tries:
        if x.is_file():return x.resolve()
    return dict(missing=s)

def _design_signature(p):
    import zipfile,hashlib
    try:
        with zipfile.ZipFile(p) as z:
            rows=[]
            for n in sorted(z.namelist()):
                if n.startswith(('ppt/slideMasters/','ppt/slideLayouts/','ppt/theme/')) and n.endswith('.xml'):
                    rows.append((n,hashlib.sha256(z.read(n)).hexdigest()))
        return rows
    except Exception:
        return None


def main():
    ap=argparse.ArgumentParser();ap.add_argument('case');ap.add_argument('--out','-o',default='options.json');ap.add_argument('--report',default='case_scan.json')
    ap.add_argument('--root',action='append',default=[]);ap.add_argument('--audience');ap.add_argument('--seconds',type=int);ap.add_argument('--limit',type=int);ap.add_argument('--min-pt',type=float)
    a=ap.parse_args();cp=Path(a.case).resolve();case=json.loads(cp.read_text(encoding='utf-8-sig'));cd=cp.parent;roots=[Path(x).resolve() for x in a.root]
    opts=Path(a.out);opts_parent=opts.resolve().parent;opts_parent.mkdir(parents=True,exist_ok=True)
    files=[];vals={};suspicious=[]
    file_like=re.compile(r'\.(pptx?|pdf|md|txt|docx?|csv|json|png|jpe?g|svg)$',re.I)
    for path,v in walk(case):
        if not path:continue
        keys=[str(x) for x in path];key='.'.join(keys);lk=key.lower()
        if isinstance(v,str) and file_like.search(v.strip()) and not re.search(r'\b(sha256|hash|digest)\b',lk):
            r=norm_file(v,cd,roots);files.append(dict(key=key,raw=v,resolved=str(r) if isinstance(r,Path) else None,missing=(r.get('missing') if isinstance(r,dict) else None)))
        if isinstance(v,(str,int,float)) and not isinstance(v,bool):
            s=flatstr(v)
            if s:vals.setdefault(lk,[]).append((key,v))
    def pick(pat):
        for k,v in vals.items():
            if re.search(pat,k,re.I):return v[0][1]
        return None
    case_id=case.get('case_id') or case.get('caseId') or case.get('id')
    audience=a.audience or pick(r'(^|\.)(audience|target[_ ]?audience|听众|受众)(\.|$)')
    if isinstance(audience,dict):audience=None
    sec=a.seconds or num_from(pick(r'(seconds|duration|time[_ ]?budget|talk[_ ]?seconds|时长|演讲时间)(\.|$)'))
    exact_raw=pick(r'(exact[_ ]?(slides?|pages?|count)|(^|\.)exact(\.|$)|精确页数|固定页数)')
    exact=num_from(exact_raw)
    lim=a.limit or exact
    if lim is None:
        lim=num_from(pick(r'(slide[_ ]?(count|limit)|max[_ ]?slides?|page[_ ]?limit|page[_ ]?count|slides?[_ ]?limit|总页数|页数上限)(\.|$)'))
    if lim is None:
        lim=num_from(pick(r'(^\.)(limit|pages)(\.|$)'))
    minpt=a.min_pt or pick(r'(min[_ ]?(font[_ ]?)?(pt|size)|font[_ ]?min[_ ]?pt|最小字号)(\.|$)')
    try:minpt=float(minpt) if minpt is not None else None
    except Exception:minpt=None
    title=case.get('title') or pick(r'(^|\.)(title|title_cn|report_title)(\.|$)')
    subtitle=case.get('subtitle') or pick(r'(^|\.)(subtitle|副标题)(\.|$)')
    # classify resolved files
    def label(f):
        key=f['key'].lower()
        name=Path(f['resolved']).name.lower() if f['resolved'] else Path(f['raw']).name.lower()
        raw=str(f['raw']).lower()
        ext=Path(name).suffix.lower()
        if ext in ('.pptx','.ppt'):
            # Key semantics win over filename substrings: a file named start.pptx under a
            # `template` key is the template, while `start_deck=start.pptx` is the starting deck.
            if re.search(r'(template|tpl|母版|模板)',key):return 'template'
            if re.search(r'(start|initial|existing|current|source[_ ]?deck|old[_ ]?deck|origin|原稿|起始|旧稿|初稿|待改|已有)',key):return 'start'
            if re.search(r'(start|initial|existing|current|source[_ ]?deck|old[_ ]?deck|origin|原稿|起始|旧稿|初稿|待改|已有)',raw):return 'start'
            if re.search(r'(template|tpl|master|theme|模板|母版)',raw):return 'template'
            return 'pptx_ambiguous'
        if ext in ('.pdf','.md','.txt'):
            if re.search(r'(paper|manuscript|article|supp|appendix|material|doc|source|论文|正文|附录|材料)',s):return 'doc'
            return 'doc_ambiguous'
        return 'other'
    # Also list sibling input files (some cases mount files without naming every path in case.json).
    seen={f['resolved'] for f in files if f.get('resolved')}
    scan_roots=[]
    for root in (cd,Path('/input')):
        if root.is_dir() and root.resolve() not in [x.resolve() for x in scan_roots]:scan_roots.append(root)
    for root in scan_roots:
        try:entries=sorted(root.iterdir(),key=lambda q:q.name)
        except Exception:continue
        for p in entries:
            if not p.is_file() or p.name.lower() in ('task.md','case.json','options.json','case_scan.json'):continue
            if p.suffix.lower() not in ('.pptx','.ppt','.pdf','.txt','.md'):continue
            rp=str(p.resolve())
            if rp in seen:continue
            seen.add(rp)
            files.append(dict(key='@sibling/'+p.name,raw=p.name,resolved=rp,missing=None,sibling=True))
    for f in files:
        f['label']=label(f) if f['resolved'] else 'missing'
    templates=[f for f in files if f['label']=='template']
    starts=[f for f in files if f['label']=='start']
    amb=[f for f in files if f['label']=='pptx_ambiguous']
    docs=[f for f in files if f['label']=='doc']
    docamb=[f for f in files if f['label']=='doc_ambiguous']
    # Missing paths matter: preserve them in report for honest failure handling.
    missing=[f for f in files if f['missing']]
    if not templates and amb:templates=amb[:1]
    if not starts and len(amb)>1:starts=amb[1:2]
    if not docs:docs=docamb
    # If the starting deck already uses the target template's master/layout/theme design,
    # prefer an in-place edit plan on that deck over rebuilding it on a cross-template path.
    same_design=False
    if templates and starts:
        sig_t=_design_signature(Path(templates[0]['resolved'])); sig_s=_design_signature(Path(starts[0]['resolved']))
        same_design=bool(sig_t and sig_s and sig_t==sig_s)
    # Contract fields and workorder discovery are surfaced in the scan report.
    raw_contract=case.get('output_contract',case.get('outputContract'))
    if isinstance(raw_contract,list):contract_fields=[str(x) for x in raw_contract]
    elif isinstance(raw_contract,dict):
        contract_fields=list((raw_contract.get('required_fields') or raw_contract.get('fields') or raw_contract.get('required') or []))
        if not contract_fields and isinstance(raw_contract.get('required'),dict):contract_fields=list(raw_contract['required'].keys())
        if not contract_fields:contract_fields=list(raw_contract.keys())
    elif raw_contract is None:contract_fields=[]
    else:contract_fields=[str(raw_contract)]
    try:
        from workorder import discover_workorder
        workorder_path=discover_workorder(case,cd)
    except Exception:
        workorder_path=None
    rel=lambda p: str(Path(__import__('os').path.relpath(p,opts_parent)))
    mode='create'
    base_path=Path(templates[0]['resolved']) if templates else (Path(starts[0]['resolved']) if starts else None)
    if (not templates and starts) or (same_design and starts):
        mode='edit'; base_path=Path(starts[0]['resolved'])
    options=dict(case_id=case_id or 'case',mode=mode,base=rel(base_path) if base_path else '',
                 docs={('main' if i==0 else 'doc%d'%(i+1)):rel(Path(f['resolved'])) for i,f in enumerate(docs) if f['resolved']},
                 audience=audience if isinstance(audience,str) and audience.strip() else 'Academic audience',
                 seconds=int(sec) if sec else 300,limit=int(lim) if lim else 6,min_pt=minpt if minpt is not None else 16)
    if exact is not None:options['exact']=int(exact)
    if starts and mode=='create':options['start']=rel(Path(starts[0]['resolved']))
    if title:options['title']=title
    if subtitle:options['subtitle']=subtitle
    # keep only existing, resolved paths in options; report shows missing
    template_slides=None
    if base_path and Path(base_path).suffix.lower()=='.pptx':
        try:
            from pptx import Presentation
            template_slides=len(Presentation(base_path).slides)
        except Exception:
            template_slides=None
    notes=['Draft discovery only: confirm each path and constraint against task.md and output_contract.',
           'Copy/edit options.json before planning; scaffold/migrate drafts need page-level review.',
           'If task asks in-place edits to the starting deck, use deck.py mode=edit instead of cross-template create.']
    if same_design:notes.append('Starting deck has the same master/layout/theme design as the target template: prefer mode=edit on the starting deck.')
    if workorder_path:notes.append('Slide workorder discovered: run workorder.py before building and carry its report into deliver.py.')
    if any(k in contract_fields for k in ('editable_source','export_artifact','content_map','compliance_checks','exceptions')):
        notes.append('Case uses the official 7-field output contract: deliver.py writes editable_source/export_artifact/content_map/compliance_checks/exceptions plus canonical presentation.pptx/pdf and preview/slide-XX.png.')
    if mode=='create' and template_slides:
        notes.append('Template PPTX contains %d existing slide(s): inspect them; only authorize removal in plan.samples if task.md permits, otherwise edit/copy in place.'%template_slides)
    report=dict(case_file=str(cp),case_id=case_id,draft=True,template_slide_count=template_slides,
        files=[dict(key=f['key'],raw=f['raw'],resolved=f['resolved'],label=f['label'],missing=f['missing'],**({'sibling':True} if f.get('sibling') else {})) for f in files],
        missing=missing,ambiguous_pptx=amb,ambiguous_docs=docamb,
        detected=dict(template=options['base'],mode=mode,start=options.get('start'),docs=options['docs'],audience=options['audience'],
                      seconds=options['seconds'],limit=options['limit'],exact=options.get('exact'),min_pt=options['min_pt'],title=options.get('title'),subtitle=options.get('subtitle')),
        recommended=('workorder.py + edit plan on starting deck (mode=edit)' if (mode=='edit' and workorder_path) else 'edit plan on starting deck (mode=edit)' if mode=='edit' else 'migrate.py' if options.get('start') and options.get('base') else ('scaffold.py' if options.get('base') and options.get('docs') else 'manual')),
        output_contract_fields=contract_fields, workorder=str(workorder_path) if workorder_path else None,
        same_template_design=same_design, notes=notes)
    opts.write_text(json.dumps(options,ensure_ascii=False,indent=2),encoding='utf8')
    Path(a.report).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print('CASE SCAN',len(files),'paths;',len(missing),'missing; recommended:',report['recommended'],'->',opts)
    for m in missing[:8]:print(' missing:',m['raw'])
if __name__=='__main__':main()
