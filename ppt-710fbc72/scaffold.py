"""Draft a reviewable plan + source-first review sheet from paper pages and a real template.

DRAFT ONLY: every claim, role, note, boundary and slide order must be reviewed by the
agent against the paper. This script never invents data; quotes are verbatim sentences
from the indexed pages and every field is bound to one source sentence.
"""
import argparse,json,re,sys
from pathlib import Path
from deck import load,save,flat,numbers,science,literal,need

HEAD=re.compile(r'(?:^|(?<=[.!?。！？])\s)((?:\d+(?:\.\d+)*\.?\s+)?(?:Abstract|Introduction|Background|Methods?|Materials and Methods|Results?|Discussion|Conclusions?|Limitations?|References|摘要|引言|背景|方法|结果|讨论|结论|局限|参考文献)|(?:Table|Figure|Fig\.)\s*[A-Z0-9]+(?:\.\d+)?|(?:表|图)\s*\d+)',re.I)
ROLE_KW={
 'context':r'\b(background|context|challenge|problem|motivation|we (?:study|investigate|address|ask))\b|背景|问题|挑战|目的|研究问题',
 'method':r'\b(method|approach|algorithm|model|propose|we (?:use|used|develop|train|collect|measure|simulate))\b|方法|模型|算法|采用|构建|实验设置',
 'result':r'\b(result|results|show|shows|found|increase|decrease|higher|lower|compared|achieved|measured|significantly|outperform)\b|结果|显示|提高|降低|相比|达到|表明|差异',
 'limitation':r'\b(limitation|limitations|however|future work|cannot|uncertain|caution|not generaliz)\b|局限|不足|未来|尚未|不能|谨慎',
 'conclusion':r'\b(in conclusion|in summary|overall|we conclude|taken together)\b|结论|综上|总的来说',
}
def role_of(s):
    sc={k:len(re.findall(p,s,re.I)) for k,p in ROLE_KW.items()}
    score={k:sc[k]*3+(2 if k=='result' and numbers(s) else 0) for k in sc}
    # A results sentence containing a numeric comparison outranks a generic keyword.
    if sc['result'] and numbers(s) and 'however' not in s.lower():return 'result'
    best=max(score.values())
    if best==0:return 'context'
    for k in ('conclusion','limitation','result','method','context'):
        if score[k]==best:return k
    return 'context'
def shorten(s,n):
    s=flat(s)
    if len(s)<=n:return s.rstrip(' ,;:')
    # Prefer a short quantitative clause that keeps the direction and unit intact.
    clauses=[x.strip() for x in re.split(r'[，,；;]',s) if x.strip()]
    nums=[c for c in clauses if numbers(c) and len(c)<=n+8]
    if nums:return nums[-1].rstrip('。.;；')
    cut=s[:n]
    # Never cut inside a number; extend a trailing unit such as m/s or % when it follows.
    m=re.search(r'[+\-−]?\d[\d.,]*$',cut)
    if m:
        tail=s[len(cut):]
        u=re.match(r'\s*(?:[%‰]|[A-Za-zμµ°]+(?:/[A-Za-zμµ]+)?|\.\d+)?',tail)
        if u and u.group(0) and len(cut)+len(u.group(0))<=n+8:cut=cut+u.group(0)
    cut=cut.rstrip(' ,;:，；：')
    for sep in ('; ','；',': ','：',' — ',' - ',', ',', '):
        if sep in cut:
            p=cut.rsplit(sep,1)[0].strip(' ,;:')
            if len(p)>=max(25,n//2):return p
    return cut.rsplit(' ',1)[0].strip(' ,;:') if ' ' in cut else cut
ABBR=re.compile(r'(?:\b(?:fig|figure|eq|table|ref|no|vs|etc|al|e\.g|i\.e|approx|ca|dr|prof|mr|ms|st)\.)$',re.I)
def split_sentences(t):
    """Split on sentence punctuation only: keep decimals, abbreviations and units intact."""
    out=[];last=0
    for m in re.finditer(r'[.!?。！？]+(?=\s+|$)',t):
        if m.group().startswith('.') and (ABBR.search(t[:m.start()+1]) or re.search(r'(?:Fig(?:ure)?\.?|Table|图|表)\s*[A-Za-z0-9]+$',t[:m.start()],re.I)):continue
        end=m.end();chunk=t[last:end].strip()
        if chunk:out.append(chunk)
        last=end
    if last<len(t):
        chunk=t[last:].strip()
        if chunk:out.append(chunk)
    return out
def page_candidates(text,doc,page):
    norm=flat(text)
    heads=[(m.start(),flat(m.group(1)).strip(' .:：')) for m in HEAD.finditer(norm)]
    out=[];seen=set()
    pos=0
    for raw in split_sentences(norm):
        start=norm.find(raw,pos);start=start if start>=0 else pos;pos=start+len(raw);m=type('M',(),{'start':lambda self,s=start:s})()
        minlen=15 if re.search(r'[\u4e00-\u9fff]',raw) else 35
        if len(raw)<minlen or len(raw)>360:continue
        if re.match(r'^(?:References|参考文献|Figure|Fig\.|Table|图|表)\s*\d*',raw,re.I):continue
        loc=None
        for p0,h in heads:
            if p0<=m.start() and m.start()-p0<2200:loc=h
        q=raw
        if loc and q.lower().startswith(loc.lower()):
            q=q[len(loc):].lstrip(' .:：。！？;；')
        if len(q)<(12 if re.search(r'[\u4e00-\u9fff]',q) else 28):continue
        if flat(q) not in norm:q=raw
        if flat(q) in seen:continue
        seen.add(flat(q))
        r=role_of(q)
        num=bool(numbers(q));sci=bool(science(q))
        score=(3 if r!='context' else 0)+(2 if num else 0)+(2 if sci else 0)+min(len(q)/100,2)
        if re.search(r'\b(?:et al\.|doi:|https?://|copyright|©)\b',q,re.I):score-=5
        out.append(dict(doc=doc,page=page,quote=q,locator=loc or ' '.join(q.split()[:5]),role=r,kind=('measured' if r=='result' and num else
            'simulation' if r=='result' and re.search(r'\b(simulat|model(?:ed|ing))\b',q,re.I) else
            'interpretation' if r=='result' else 'method' if r=='method' else 'limitation' if r=='limitation' else
            'context' if r=='context' else 'interpretation'),score=score,has_num=num))
    return out
def layout_info(layout):
    ks=[s['kind'].upper() for s in layout['slots']]
    def has(t):return any(t in k for k in ks)
    name=layout['name'].lower()
    cat='other'
    if has('CENTER_TITLE') or any(x in name for x in ('cover','title slide','封面','标题幻灯片')):cat='cover'
    elif has('SECTION_HEADER') or any(x in name for x in ('section','章节')):cat='section'
    elif has('PICTURE') and has('TITLE'):cat='picture'
    elif has('TITLE') and sum(1 for k in ks if 'OBJECT' in k or 'BODY' in k)>=2:cat='two'
    elif has('TITLE') and (has('OBJECT') or has('BODY')):cat='content'
    elif has('TITLE'):cat='title'
    elif has('OBJECT') or has('BODY'):cat='content'
    return cat
def pick_layouts(ins):
    by={}
    for l in ins['layouts']:
        by.setdefault(layout_info(l),[]).append(l)
    return by
def title_slot(l,two=False):
    for s in l['slots']:
        if 'TITLE' in s['kind'].upper():return s
    return None
def body_slots(l):
    return [s for s in l['slots'] if any(t in s['kind'].upper() for t in ('OBJECT','BODY','SUB TITLE','SUBTITLE'))]
def sub_slot(l):
    for s in l['slots']:
        if 'SUBTITLE' in s['kind'].upper():return s
    return None
def lock_tokens(text,quote):
    toks=[]
    for x in science(text)+numbers(text):
        if x and literal(x,quote) and x not in toks:toks.append(x)
    return toks
def choose_layout(by,role,want=None):
    order=['cover'] if role=='cover' else (['content'] if role in ('context','method','result','limitation','conclusion') else ['content'])
    if want:order=[want]+order
    for cat in order:
        if by.get(cat):
            # Prefer the first layout whose declared name hints at the role, else the first valid one.
            return by[cat][0]
    if by.get('title'):return by['title'][0]
    raise ValueError('template has no usable title/content layout')
def figure_layout(by,current=None):
    cands=[]
    if current and layout_info(current)=='picture':cands.append(current)
    cands+=by.get('picture',[])
    for l in cands:
        ts=title_slot(l);caps=body_slots(l) or ([sub_slot(l)] if sub_slot(l) else [])
        pics=[x for x in l['slots'] if 'PICTURE' in x['kind'].upper()]
        if ts and caps and pics:return l
    return None
def make_plan(opts,pages,ins):
    limit=int(opts.get('limit',6));doc_default=next(iter(opts['docs']))
    figs=opts.get('_figures') or []
    fig_by_page={}
    for f in figs:
        if not isinstance(f,dict):continue
        try:fig_by_page.setdefault(int(f.get('page')),[]).append(f)
        except Exception:pass
    page_by={(p.get('doc',doc_default),int(p['page'])):p for p in pages}
    pool=[]
    sel=opts.get('selected')
    if sel:
        for i,x in enumerate(sel):
            d=x.get('doc',doc_default);pg=int(x['page']);q=x.get('quote','')
            page=page_by.get((d,pg)) or next(p for p in pages if int(p['page'])==pg and p.get('doc',doc_default)==d)
            match=next((c for c in page_candidates(page['text'],d,pg) if flat(q) in flat(c['quote']) or flat(c['quote']) in flat(q)),None)
            if not match:
                # Allow any verbatim sentence supplied by the caller if it really occurs on the page.
                need(flat(q) and flat(q) in flat(page['text']),f'selected quote not on page {pg}')
                loc=next((flat(m.group(1)).strip(' .:：') for m in HEAD.finditer(flat(page['text']))),' '.join(q.split()[:5]))
                match=dict(doc=d,page=pg,quote=flat(q),locator=loc,role=x.get('role','context'),
                    kind=x.get('kind','context'),score=0,has_num=bool(numbers(q)))
            match=dict(match);match['role']=x.get('role',match['role']);match['kind']=x.get('kind',match['kind'])
            match['layout']=x.get('layout');match['figure']=x.get('figure');pool.append(match)
    else:
        for p in pages:
            d=p.get('doc',doc_default);pg=int(p['page'])
            pool.extend(page_candidates(p['text'],d,pg))
        pool.sort(key=lambda c:(-c['score'],c['page'],len(c['quote'])))
    need(pool,'no usable source sentences in pages')
    by=pick_layouts(ins);n=max(1,limit)
    if sel:
        chosen=pool[:n]
    else:
        cover_pool=[c for c in pool if c['page']==1] or pool
        cover=cover_pool[0]
        roles=opts.get('roles') or (['context','method','result','result','limitation','conclusion','context'][:max(0,n-1)])
        chosen=[cover];used={flat(cover['quote'])}
        for r in roles[:n-1]:
            cand=next((c for c in pool if c['role']==r and flat(c['quote']) not in used),None)
            if cand is None:cand=next((c for c in pool if flat(c['quote']) not in used),None)
            if cand is None:break
            chosen.append(cand);used.add(flat(cand['quote']))
        while len(chosen)<n:
            cand=next((c for c in pool if flat(c['quote']) not in used),None)
            if cand is None:break
            chosen.append(cand);used.add(flat(cand['quote']))
    # Fill total seconds deterministically: cover gets 20 s, remainder shares the budget.
    total=int(opts.get('seconds',300));cover_s=min(20,max(5,int(total*0.1)))
    rest=max(1,len(chosen)-1);each=max(5,(total-cover_s)//rest) if len(chosen)>1 else cover_s
    secs=[cover_s]+[each]*(len(chosen)-1)
    if sum(secs)>total:secs[-1]-=sum(secs)-total
    slides=[];gold=[]
    for i,(c,sec) in enumerate(zip(chosen,secs)):
        role='cover' if i==0 else c['role'];lay=c.get('layout') or choose_layout(by,role)
        fig=None;cap='';cap_label=''
        if i>0:
            fig=c.get('figure') or next((f for f in fig_by_page.get(int(c['page']),[]) if f.get('rect') and f.get('caption')),None)
            if fig:
                page=page_by.get((c['doc'],int(c['page'])))
                cap=flat(fig.get('caption',''));cap_label=flat(fig.get('label',''))
                if not page or not cap or cap.casefold() not in flat(page['text']).casefold() or not cap_label or cap_label not in cap:
                    fig=None
                else:
                    pl=figure_layout(by,lay if c.get('layout') else None)
                    if pl:lay=pl
                    else:fig=None
        ts=title_slot(lay);bs=body_slots(lay);ss=sub_slot(lay)
        need(ts is not None,'layout without title slot: '+lay['name'])
        quote=flat(c['quote']);claim=shorten(quote,24 if re.search(r'[\u4e00-\u9fff]',quote) else 52)
        if i==0 and opts.get('title'):
            t=flat(opts['title'])
            if all(n in numbers(quote) for n in numbers(t)):claim=t
        src=dict(doc=c['doc'],page=int(c['page']),locator=c['locator'],quote=quote,kind=c['kind'])
        sources=[src];fields=[dict(slot=f"ph:{ts['ph']}",text=claim,refs=[0])]
        picture=None;draft_pic=None
        if fig:
            capslot=(bs[0] if bs else ss)
            need(capslot is not None,'figure layout has no caption slot: '+lay['name'])
            cap_src=dict(doc=c['doc'],page=int(c['page']),locator=cap_label,quote=cap,kind='schematic')
            sources.append(cap_src)
            fields.append(dict(slot=f"ph:{capslot['ph']}",text=cap,refs=[1]))
            picph=next(x for x in lay['slots'] if 'PICTURE' in x['kind'].upper())
            picture=dict(slot=f"ph:{picph['ph']}",ref=1,rect=list(fig['rect']),caption=cap)
            draft_pic=dict(label=cap_label,confidence=fig.get('confidence'),method=fig.get('method'),
                preview=fig.get('preview'),rect=fig.get('rect'),note='candidate crop: open preview and full page before accepting')
        else:
            if i==0 and ss is not None:
                fields.append(dict(slot=f"ph:{ss['ph']}",text=flat(opts.get('subtitle','学术汇报' if re.search(r'[\u4e00-\u9fff]',claim) else 'Research presentation')),refs=[0]))
            elif bs:
                body=quote if len(quote)<=240 else shorten(quote,220)
                fields.append(dict(slot=f"ph:{bs[0]['ph']}",text=body,refs=[0]))
        for e_idx,e in enumerate(fields):
            txt=e['text'];refq=[sources[j]['quote'] for j in e['refs']]
            e['locks']=[x for x in science(txt)+numbers(txt) if any(literal(x,q) for q in refq) and x not in []]
            # dedupe while keeping order
            seen=set();e['locks']=[x for x in e['locks'] if not (x in seen or seen.add(x))]
            missing=[n for n in numbers(txt) if not any(n in numbers(t) for t in e['locks'])]
            if missing:raise ValueError('scaffold produced unsupported number '+str(missing))
            if e_idx==0 and c['kind']=='measured' and any(literal(t,quote) for t in e['locks']):e['result']=True
        zh=bool(re.search(r'[\u4e00-\u9fff]',quote))
        cue='未外推边界' if zh else 'Boundary note'
        boundary=('未外推边界：仅依据所引原文；未给出的条件不外推。' if zh else 'Boundary note: no extrapolation beyond the cited sentence.')
        s=dict(layout=[lay['master'],lay['layout']],seconds=sec,claim=claim,sources=sources,fields=fields,
            explain=('围绕“'+claim+'”说明原文证据、比较条件与限定词。' if zh else 'Point to the evidence and conditions for: '+claim),
            boundary=boundary,
            transition=('下一张继续说明方法与证据。' if zh else 'Next slide: connect this point to the method and evidence.'),
            role=role)
        if picture:s['picture']=picture
        if draft_pic:s['_draft_picture']=draft_pic
        if i==0 and c.get('title') and opts.get('title'):s['claim']=claim
        slides.append(s)
        ev=[]
        for j,srcj in enumerate(sources):
            keep=[]
            for e in fields:
                if j not in e['refs']:continue
                for x in e.get('locks',[]):
                    if literal(x,srcj['quote']) and x not in keep:keep.append(x)
            ev.append(dict(srcj,keep=keep[:3]))
        gd=dict(claim=claim,seconds=sec,layout=[lay['master'],lay['layout']],roles=[role],evidence=ev,
            acceptable=('等义改写可接受；数字、单位、比较方向与限定条件不得改变。' if zh else 'Equivalent paraphrase allowed; numbers, units, direction and qualifiers must not change.'),
            uncertainty=('仅核对所引页；未报告条件、样本量与统计口径仍需人工核对。' if zh else 'Checked only against the cited page; missing conditions and statistics still need manual review.'),
            cue=cue,forbid=[])
        if draft_pic:gd['picture_review']=draft_pic
        gold.append(gd)
    plan=dict(case_id=opts.get('case_id','draft-case'),mode='create',base=opts['base'],docs=opts['docs'],audience=opts.get('audience','Academic audience'),
        seconds=total,limit=limit,min_pt=opts.get('min_pt',16),slides=slides)
    if opts.get('exact') is not None:plan['exact']=int(opts['exact'])
    gold_sheet=dict(template=opts['base'],docs=opts['docs'],seconds=total,required=sorted({r for g in gold for r in g['roles']}),pages=gold)
    return plan,gold_sheet
def main():
    ap=argparse.ArgumentParser();ap.add_argument('pages');ap.add_argument('inspect_json');ap.add_argument('options');ap.add_argument('plan_out');ap.add_argument('gold_out',nargs='?')
    a=ap.parse_args();pages=load(Path(a.pages));opts=load(Path(a.options));ins=load(Path(a.inspect_json))
    if opts.get('figures'):
        fp=Path(opts['figures'])
        if not fp.is_absolute():
            cand=[Path(a.options).resolve().parent/fp,Path.cwd()/fp]
            fp=next((x for x in cand if x.exists()),cand[0])
        fdata=load(fp);opts['_figures']=fdata.get('figures',[]) if isinstance(fdata,dict) else fdata
    need(isinstance(pages,list) and pages,'pages index must be a non-empty list')
    need(isinstance(opts.get('docs'),dict) and opts['docs'],'options.docs is required')
    plan,gold=make_plan(opts,pages,ins)
    save(Path(a.plan_out),plan)
    if a.gold_out:save(Path(a.gold_out),gold)
    print('SCAFFOLD DRAFT',len(plan['slides']),'slides; review every claim, role, quote and note before build')
if __name__=='__main__':main()