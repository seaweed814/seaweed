"""Draft a cross-template migration plan from a real starting deck into a target template.

This helper maps existing editable text, notes and pictures into target layouts and builds
a full routes table. It is a DRAFT: every mapping, unresolved quotation, caption and omitted
object is listed in the report and must be reviewed. It never fabricates evidence; an
unmatched text segment is left visibly unresolved in the report/plan rather than silently
attached to an unrelated page.
"""
import argparse,json,re,sys
from pathlib import Path
from pptx import Presentation
from pptx.enum.shapes import PP_PLACEHOLDER as PH
from deck import load,save,flat,numbers,science,literal,need,hashfile
from adapt import inventory
from scaffold import HEAD,page_candidates,shorten,pick_layouts,title_slot,body_slots,sub_slot,choose_layout,lock_tokens

def source_for(seg,pages,default_doc):
    f=flat(seg)
    if not f:return None
    needle=f.rstrip(' .:;')
    for p in pages:
        text=flat(p['text'])
        if f in text or (needle and needle in text):
            d=p.get('doc',default_doc);pg=int(p['page'])
            cands=page_candidates(p['text'],d,pg)
            c=next((c for c in cands if f in flat(c['quote']) or needle in flat(c['quote']) or flat(c['quote']) in f),None)
            if not c:
                sent=next((flat(x) for x in re.split(r'(?<=[.!?。！？])\s+|\n+',p['text']) if needle and needle in flat(x)),f)
                c=dict(quote=sent,kind='context',role='context')
            loc=next((flat(m.group(1)).strip(' .:：') for m in HEAD.finditer(text)),' '.join(f.split()[:5]))
            return dict(doc=d,page=pg,quote=flat(c['quote']),locator=loc,kind='context',role='context',score=0,has_num=bool(numbers(f)))
    return None
def slide_content(sl):
    texts=[z for z in sl.shapes if z.has_text_frame and z.text.strip()]
    titles=[z for z in texts if z.is_placeholder and z.placeholder_format.type in (PH.TITLE,PH.CENTER_TITLE)]
    t=titles[0] if titles else (min(texts,key=lambda z:(z.top,z.left)) if texts else None)
    bodies=[z for z in texts if z is not t]
    if t is None and bodies:t=bodies.pop(0)
    title=t.text.strip() if t is not None else ''
    blocks=[z.text.strip() for z in bodies]
    pics=[z for z in sl.shapes if hasattr(z,'image')]
    notes=''
    if sl.has_notes_slide and sl.notes_slide.notes_text_frame is not None:notes=sl.notes_slide.notes_text_frame.text.strip()
    return dict(title=title,title_id=t.shape_id if t is not None else None,blocks=blocks,block_ids=[z.shape_id for z in bodies],
                pics=pics,notes=notes)
def choose_target(by,idx,content):
    if idx==0 and by.get('cover') and not content['pics'] and not content['blocks']:return by['cover'][0]
    if content['pics'] and by.get('picture'):return by['picture'][0]
    if len(content['blocks'])>=2 and by.get('two'):return by['two'][0]
    if by.get('content'):return by['content'][0]
    if by.get('title'):return by['title'][0]
    if by.get('cover'):return by['cover'][0]
    raise ValueError('template has no usable title/content layout')
def make_plan(opts,ins,pages,inv):
    base=Presentation(opts['start']);limit=int(opts.get('limit',len(base.slides)))
    count=min(len(base.slides),limit);by=pick_layouts(ins);doc_default=next(iter(opts['docs']))
    total=int(opts.get('seconds',300));cover_s=min(20,max(5,int(total*0.1)));each=max(5,(total-cover_s)//max(1,count-1)) if count>1 else cover_s
    slides=[];gold=[];mapping=[];unresolved=[]
    routes={}
    for i in range(count):
        sl=base.slides[i];content=slide_content(sl);lay=choose_target(by,i,content)
        ts=title_slot(lay);ss=sub_slot(lay);bs=body_slots(lay);pics=content['pics']
        need(ts is not None,'target layout has no title: '+lay['name'])
        title=content['title'] or (content['blocks'][0].splitlines()[0] if content['blocks'] else 'Untitled slide')
        sources=[];field_sources=[];unresolved_slide=[]
        def add_source(seg):
            c=source_for(seg,pages,doc_default)
            if not c:
                unresolved_slide.append(flat(seg)[:160]);unresolved.append(dict(slide=i+1,text=flat(seg)[:160]))
                return None
            src=dict(doc=c['doc'],page=int(c['page']),locator=c['locator'],quote=flat(c['quote']),kind=c['kind'])
            if src not in sources:sources.append(src)
            return sources.index(src)
        title_ref=add_source(title)
        fields=[dict(slot=f"ph:{ts['ph']}",text=title,refs=([title_ref] if title_ref is not None else []))]
        body_use=[]
        pic=content['pics'][0] if pics else None
        pic_caption=None
        if pic is not None:
            # Prefer an existing caption-like block from the starting deck; otherwise search the paper index.
            caps=[b for b in content['blocks'] if re.search(r'(?i)\b(?:figure|fig\.?|table)\b|图|表',b)]
            if caps:pic_caption=caps[0]
            else:
                c=next((x for x in pages for x in [next((c for c in page_candidates(x['text'],x.get('doc',doc_default),int(x['page'])) if re.search(r'(?i)\b(?:figure|fig\.?|table)\b|图|表',c['quote'])),None)] if x),None)
                if c:pic_caption=c['quote']
            if pic_caption:
                ref=add_source(pic_caption)
                if ss is not None and not bs:
                    fields.append(dict(slot=f"ph:{ss['ph']}",text=flatten_caption(pic_caption),refs=([ref] if ref is not None else [])))
                elif bs:
                    fields.append(dict(slot=f"ph:{bs[0]['ph']}",text=flatten_caption(pic_caption),refs=([ref] if ref is not None else [])))
                else:
                    # No caption slot in the layout: native free caption box along the bottom grid.
                    w=ins['size'][0]/12700;h=ins['size'][1]/12700
                    box=[48,h-64,w-96,36]
                    fields.append(dict(slot='box:caption',text=flatten_caption(pic_caption),refs=([ref] if ref is not None else [])))
                    slides_boxes={'caption':{'box_pt':box}}
            else:
                unresolved_slide.append('picture without caption')
        else:
            body_use=content['blocks']
            if i==0 and ss is not None and bs:
                # Cover: first block goes to subtitle, remaining blocks (if any) go to body below.
                if body_use:
                    seg=body_use.pop(0);segs=[x.strip() for x in seg.splitlines() if x.strip()]
                    refs=[add_source(x) for x in segs];refs=[x for x in refs if x is not None]
                    if len(segs)==1:fields.append(dict(slot=f"ph:{ss['ph']}",text=segs[0],refs=refs))
                    else:fields.append(dict(slot=f"ph:{ss['ph']}",paras=segs,refs=refs))
            if body_use and bs:
                # Map up to available body placeholders; merge extra blocks as paragraphs in the last slot.
                targets=bs[:max(1,len(bs))]
                for j,b in enumerate(body_use):
                    slot=targets[min(j,len(targets)-1)]
                    segs=[x.strip() for x in b.splitlines() if x.strip()]
                    refs=[add_source(x) for x in segs];refs=[x for x in refs if x is not None]
                    if len(segs)==1:fields.append(dict(slot=f"ph:{slot['ph']}",text=segs[0],refs=refs))
                    else:fields.append(dict(slot=f"ph:{slot['ph']}",paras=segs,refs=refs))
            elif body_use and ss is not None:
                segs=[x.strip() for x in body_use[0].splitlines() if x.strip()];refs=[add_source(x) for x in segs];refs=[x for x in refs if x is not None]
                fields.append(dict(slot=f"ph:{ss['ph']}",paras=segs if len(segs)>1 else None,text=None if len(segs)>1 else segs[0],refs=refs))
                if None in fields[-1].values():
                    for k in list(fields[-1]):
                        if fields[-1][k] is None:del fields[-1][k]
            elif body_use:
                unresolved_slide.extend(flat(b)[:120] for b in body_use)
        # Deduplicate fields that landed on the same slot by merging paragraph text.
        merged=[]
        for f in fields:
            hit=next((x for x in merged if x['slot']==f['slot']),None)
            if hit is None:merged.append(f);continue
            a1=hit.get('paras') or [hit.get('text','')];a2=f.get('paras') or [f.get('text','')]
            hit.pop('text',None);hit.pop('paras',None);hit['paras']=[*a1,*a2]
            hit['refs']=sorted(set(hit.get('refs',[])+f.get('refs',[])))
        fields=merged
        for f in fields:
            ft='\n'.join(f['paras']) if 'paras' in f else f.get('text','')
            if not ft.strip():continue
            locks=[]
            for x in science(ft)+numbers(ft):
                if x and x not in locks and any(literal(x,s['quote']) for s in sources if s.get('quote')):
                    locks.append(x)
            if locks:f['locks']=locks
            supported=[literal(x,ft) for x in []]
            # Surface any number that has no matched source instead of hiding it.
            bad=[n for n in numbers(ft) if not any(n in numbers(t) for t in locks)]
            if bad:unresolved_slide.append('unbound numbers '+','.join(bad)[:100])
        if 'box:caption' in {f['slot'] for f in fields}:
            slides_boxes={'caption':{'box_pt':[48,ins['size'][1]/12700-64,ins['size'][0]/12700-96,36]}}
        else:slides_boxes=None
        # Choose a picture slot from the target layout; only the first start picture maps automatically.
        picspec=[];pic_target=None
        pic_phs=[x for x in lay['slots'] if 'PICTURE' in x['kind'].upper()]
        if pic is not None and pic_phs:
            pic_target=f"ph:{pic_phs[0]['ph']}"
            cap=pic_caption or ''
            if cap:
                picspec.append(dict(slot=pic_target,start_page=i+1,shape_id=pic.shape_id,caption=flatten_caption(cap)))
            else:unresolved_slide.append('picture lacks a caption field')
        elif pic is not None:
            unresolved_slide.append('target layout has no picture placeholder; use a picbox:NAME slot with boxes.NAME.box_pt and fallback_reason instead of ph: when this picture must be kept')
        claim=next((f.get('text') for f in fields if f['slot']==f"ph:{ts['ph']}"),title)
        zh=bool(re.search(r'[\u4e00-\u9fff]',claim))
        cue='未外推边界' if zh else 'Boundary note'
        boundary=('未外推边界：仅依据所引原文；未给出的条件不外推。' if zh else 'Boundary note: no extrapolation beyond the cited sentence.')
        explain=(content['notes'] or ('围绕“'+claim+'”说明原文证据与迁移后的版式。' if zh else 'Explain the evidence behind: '+claim))
        sec=cover_s if i==0 else each
        s=dict(layout=[lay['master'],lay['layout']],seconds=sec,claim=claim,sources=sources,fields=fields,
               explain=explain,boundary=boundary,transition=('下一张继续。' if zh else 'Next slide.'))
        if picspec:s['picture']=picspec[0]
        if slides_boxes:s['boxes']=slides_boxes;s['fallback_reason']='Target layout has no dedicated caption placeholder; caption placed in a native box on the bottom grid for review.'
        if unresolved_slide:s['_draft_unresolved']=unresolved_slide
        slides.append(s)
        # Routes: every start object is accounted for; non-content decorations are marked for review.
        valid={f['slot'] for f in fields}|{'notes'}|({pic_target} if pic_target else set())
        body_slots_used=[f['slot'] for f in fields if f['slot']!=f"ph:{ts['ph']}" and not f['slot'].startswith('box:')]
        for z in sl.shapes:
            key=f'{i+1}/{z.shape_id}'
            if pic is not None and z.shape_id==pic.shape_id and pic_target:
                route=dict(to=[[i+1,pic_target]],why=f'draft: migrate source picture {z.shape_id} into target picture placeholder')
            elif content['title_id']==z.shape_id:
                route=dict(to=[[i+1,f"ph:{ts['ph']}"]],why='draft: migrate source title into target title slot')
            elif z.shape_id in content['block_ids']:
                target=body_slots_used[0] if body_slots_used else f"ph:{ts['ph']}"
                route=dict(to=[[i+1,target]],why='draft: migrate source text block into target content slot')
            elif z.has_text_frame and z.text.strip():
                target=body_slots_used[0] if body_slots_used else f"ph:{ts['ph']}"
                route=dict(to=[[i+1,target]],why='draft: migrate remaining text into target content slot')
            else:
                route=dict(to=[],omit_allowed_by='DRAFT: confirm this non-content shape is replaced by the target template decoration')
            routes[key]=route
        for key in [k for k in inv['objects'] if k.startswith(f'{i+1}/') and k.endswith('/notes')]:
            routes[key]=dict(to=[[i+1,'notes']],why='draft: migrate notes and re-cite')
        gold_sources=[]
        for src in sources:
            keep=[];q=src['quote']
            for f in fields:
                ft='\n'.join(f['paras']) if 'paras' in f else f.get('text','')
                for x in f.get('locks',[]):
                    if literal(x,ft) and literal(x,q) and x not in keep:keep.append(x)
            gold_sources.append(dict(src,keep=keep[:3]))
        gold.append(dict(claim=claim,seconds=sec,layout=[lay['master'],lay['layout']],roles=['cover' if i==0 else 'context'],
            evidence=gold_sources,acceptable=('等义改写可接受；数字、单位、比较方向与限定条件不得改变。' if zh else 'Equivalent paraphrase allowed; numbers, units, direction and qualifiers must not change.'),
            uncertainty=('仅核对所引页；迁移产生的缺口仍需人工核对。' if zh else 'Checked only against cited pages; migration gaps need manual review.'),
            cue=cue,forbid=[]))
        mapping.append(dict(slide=i+1,target_layout=lay['name'],title=title,blocks=len(content['blocks']),pictures=len(pics),sources=len(sources),unresolved=unresolved_slide))
    # Objects on start slides beyond the chosen limit must be explicitly accounted for.
    for key in inv['objects']:
        if key not in routes:
            routes[key]=dict(to=[],omit_allowed_by='DRAFT: source slide beyond chosen limit; confirm authorized omission')
            unresolved.append(dict(slide=int(key.split('/')[0]),text='object beyond limit '+key))
    plan=dict(case_id=opts.get('case_id','migrate-draft'),mode='create',base=opts['base'],start=opts['start'],
        start_hash=inv['sha256'],routes=routes,docs=opts['docs'],audience=opts.get('audience','Academic audience'),
        seconds=total,limit=limit,min_pt=opts.get('min_pt',16),slides=slides)
    if opts.get('exact') is not None:plan['exact']=int(opts['exact'])
    gold_sheet=dict(template=opts['base'],docs=opts['docs'],seconds=total,required=sorted({r for g in gold for r in g['roles']}),pages=gold)
    report=dict(source_hash=inv['sha256'],target=opts['base'],mapping=mapping,unresolved=unresolved,
        counts=dict(starts=len(base.slides),selected=count,objects=len(inv['objects']),routes=len(routes),sources=sum(len(s['sources']) for s in slides)))
    return plan,gold_sheet,report
def flatten_caption(x):return ' '.join(flat(x).split())
def main():
    ap=argparse.ArgumentParser();ap.add_argument('inspect_json');ap.add_argument('start');ap.add_argument('pages');ap.add_argument('options');ap.add_argument('plan_out');ap.add_argument('gold_out',nargs='?');ap.add_argument('--report')
    a=ap.parse_args();opts=load(Path(a.options));opts.setdefault('start',a.start);opts.setdefault('base',opts.get('base'))
    need(opts.get('base'),'options.base (target template) required')
    ins=load(Path(a.inspect_json));pages=load(Path(a.pages)) if Path(a.pages).exists() else []
    inv=inventory(Path(a.start))
    plan,gold,report=make_plan(opts,ins,pages,inv)
    save(Path(a.plan_out),plan)
    if a.gold_out:save(Path(a.gold_out),gold)
    if a.report:save(Path(a.report),report)
    print('MIGRATE DRAFT',len(plan['slides']),'slides;',len(report['unresolved']),'unresolved items; review before build')
if __name__=='__main__':main()