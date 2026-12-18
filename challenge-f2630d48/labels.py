"""Exact scientific typesetting on a lossless, registered image. No model API."""
import json,hashlib,re,sys,math
from pathlib import Path
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont, ImageChops
import PIL

def need(ok,msg):
    if not ok: raise ValueError(msg)
def load(p):
    def strict(pairs):
        need(len(pairs)==len(dict(pairs)),'duplicate key')
        return dict(pairs)
    return json.loads(p.read_text(encoding='utf-8-sig'),object_pairs_hook=strict)
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()
def box(b,W,H):
    x,y,r,d=b
    need(all(type(n)==int for n in b) and 0<=x<r<=W and 0<=y<d<=H,'invalid box '+repr(b))
    return tuple(b)
def overlap(a,b):
    return a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3]
def mask(path,size):
    with Image.open(path) as im:
        need(im.mode in ('1','L') and im.size==size,'mask mode/dimensions')
        m=im.convert('L')
    need(m.point(lambda t:255 if 0<t<255 else 0).getbbox() is None,'mask must be binary')
    return m
def anydiff(a,b):
    diff=ImageChops.difference(a,b).split()
    out=diff[0]
    for band in diff[1:]:out=ImageChops.lighter(out,band)
    return out
def valid_text(t):
    need(isinstance(t,str) and t.strip() and not any(ord(c)<32 or c in '\u200b\ufeff\ufffd' for c in t),'empty/control text')
def breaks(t,atoms):
    forbidden=set()
    for a in atoms:
        valid_text(a)
        for m in re.finditer(re.escape(a),t):
            forbidden.update(range(m.start()+1,m.end()))
    cuts=[0]
    for i in range(1,len(t)):
        left,right=t[i-1],t[i]
        han=lambda c:'\u3400'<=c<='\u9fff'
        if i in forbidden or right in '，。、；：？！)]）】、,;:.!?%°' or left in '（【([±−':continue
        if right.isspace() or left=='\u00a0':continue
        if left==' ' or han(left) or han(right):cuts.append(i)
    return cuts+[len(t)]
def wrap(t,font,width,atoms):
    cuts=breaks(t,atoms)
    need(len(cuts)<300,'split long paragraph by approved phrases')
    best={0:(0,[])}
    for j in cuts[1:]:
        opts=[]
        for i in reversed(cuts):
            if i not in best:continue
            v=t[i:j].rstrip(' ')
            if not v:continue
            l,u,r,b=font.getbbox(v,anchor='ls')
            if r-l>width:break
            prev,rows=best[i]
            opts.append((prev+1+0.7*((width-r+l)/width)**2,rows+[(i,j,v,(l,u,r,b))]))
        if opts:best[j]=min(opts,key=lambda x:x[0])
    return best.get(len(t),(0,None))[1]

def build(path):
    c=load(path);base=path.parent
    src=base/c['source']; truth=base/c['truth']
    expected=load(truth)
    need(c['case_id']==expected['case_id'] and c['case_id'],'case id')
    mode=c['version']
    langs={'en':['en'],'zh':['zh'],'zh-en':['zh','en'],'en-zh':['en','zh']}[mode]
    need(mode in expected['versions'],'unrequested version')
    targets=expected['labels']
    need(targets and set(targets)==set(c['layout']),'missing/extra label ID')
    im=Image.open(src)
    need(im.mode in ('RGB','RGBA') and getattr(im,'n_frames',1)==1 and im.getexif().get(274,1)==1,'use registered RGB(A) image')
    original=im.convert('RGBA');W,H=im.size
    protect=mask(base/c['protect'],im.size)
    erase=mask(base/c['erase'],im.size)
    need(not ImageChops.multiply(protect,erase).getbbox(),'protected area in erase mask')
    files={k:sha(base/c[k]) for k in ('source','erase','protect','truth')}
    if erase.getbbox():
        patch=base/c['clean']
        files['clean']=sha(patch)
        bg=Image.open(patch)
        need(bg.size==im.size and bg.mode in ('RGB','RGBA'),'unaligned clean plate')
        canvas=Image.composite(bg.convert('RGBA'),original,erase)
    else:canvas=original.copy()
    allowed=erase.copy()
    zones=Image.new('L',im.size)
    regions=[]
    report=[]
    for key,spec in c['layout'].items():
        x,y,r,b=box(spec['box'],W,H)
        need(not protect.crop((x,y,r,b)).getbbox(),'protected content in text box '+key)
        need(not any(overlap((x,y,r,b),a) for a in regions),'overlapping text boxes')
        regions.append((x,y,r,b))
        if spec.get('old'):
            old=box(spec['old'],W,H)
            need(erase.crop(old).getbbox(),'missing erase pixels '+key)
            zones.paste(255,old)
    need(not ImageChops.subtract(erase,zones).getbbox(),'erase outside authorized original labels')
    from fontTools.ttLib import TTFont
    @lru_cache(None)
    def coverage(p,index):
        with TTFont(p,fontNumber=index,lazy=True) as f:return set(f.getBestCmap())
    @lru_cache(None)
    def face(p,index,px):
        return ImageFont.truetype(str(p),px,index=index)
    for key,spec in c['layout'].items():
        item=targets[key]
        need(item['evidence'].strip() and item['object'].strip(),'missing evidence '+key)
        x,y,r,b=spec['box']
        pad=c['pad'];gap=c['gap']
        need(type(pad)==type(gap)==int and pad>=1 and gap>=1,'spacing')
        width=r-x-2*pad;height=b-y-2*pad
        fonts={}
        for lang in langs:
            t=item[lang];valid_text(t)
            desc=c['fonts'][lang]
            p=base/desc['path'];idx=desc.get('index',0)
            missing={f'U+{ord(ch):04X}' for ch in t if ord(ch) not in coverage(p,idx)}
            need(not missing,'missing glyphs '+key+str(sorted(missing)))
            fonts[lang]=(p,idx)
            files['font_'+lang]=sha(p)
        minimum,preferred=spec.get('px',c['px'])
        need(1<=minimum<=preferred<=1024,'invalid size range')
        for px in range(preferred,minimum-1,-1):
            rows=[]
            for lang in langs:
                f=face(*fonts[lang],px)
                lines=wrap(item[lang],f,width,item.get('atoms',[]))
                if not lines:break
                for start,end,v,bounds in lines:rows.append((lang,f,start,end,v,bounds))
            else:
                top=min(z[-1][1] for z in rows);bottom=max(z[-1][3] for z in rows)
                step=bottom-top+gap
                total=step*len(rows)-gap
                if total<=height and len(rows)<=spec.get('max_lines',99):break
        else:raise ValueError('cannot fit without shortening: '+key)
        baseline=y+pad+(height-total)//2-top
        rec=dict(id=key,object=item['object'],evidence=item['evidence'],old=item.get('original'),
                 box=spec['box'],px=px,lines=[],exact={l:item[l] for l in langs})
        for lang,font,i,j,v,(l,u,a,d) in rows:
            align=spec.get('align','center')
            offset={'left':0,'center':(width-a+l)//2,'right':width-a+l}[align]
            start=x+pad+offset-l
            color=spec.get('ink',c['ink'])
            need(re.fullmatch('#[0-9a-fA-F]{6}',color),'opaque RGB ink')
            layer=Image.new('L',(r-x,b-y))
            ImageDraw.Draw(layer).text((start-x,baseline-y),v,font=font,anchor='ls',fill=255)
            bb=layer.getbbox()
            need(bb and bb[0]>=pad and bb[1]>=pad and bb[2]<=r-x-pad and bb[3]<=b-y-pad,'ink overflow '+key)
            pos=[bb[0]+x,bb[1]+y,bb[2]+x,bb[3]+y]
            need(not any(overlap(pos,m['ink_box']) for m in rec['lines']),'ink collision')
            patch=canvas.crop((x,y,r,b))
            updated=Image.alpha_composite(patch,Image.new('RGBA',patch.size,color))
            patch.paste(updated,(0,0),layer)
            canvas.paste(patch,(x,y))
            allowed.paste(ImageChops.lighter(allowed.crop((x,y,r,b)),layer),(x,y))
            rec['lines'].append(dict(language=lang,span=[i,j],text=v,break_spaces=j-i-len(v),
                                  font=font.getname(),baseline=baseline,ink_box=pos))
            baseline+=step
        for lang in langs:
            rebuilt=''.join(z['text']+' '*z['break_spaces'] for z in rec['lines'] if z['language']==lang)
            need(rebuilt==item[lang],'character mismatch '+key)
        report.append(rec)
    delta=anydiff(original,canvas)
    allowed=allowed.point(lambda v:255 if v else 0)
    need(not ImageChops.subtract(delta,allowed).getbbox() and not ImageChops.multiply(delta,protect).getbbox(),'unauthorized change')
    meta=dict(case_id=c['case_id'],version=mode,inputs=files,plan=sha(path),labels=report,
              size=[W,H],outside_changes=0,protected_changes=0,changed=W*H-delta.histogram()[0],
              pillow=PIL.__version__,status='rendered_needs_visual_review')
    return canvas.convert(im.mode),meta,im.info.get('icc_profile')

def main(plan,d,verify):
    im,meta,icc=build(plan)
    p=d/'figure.png';q=d/'audit.json'
    if not verify:
        d.mkdir(parents=True,exist_ok=False)
        im.save(p,icc_profile=icc)
        meta['png']=sha(p)
        q.write_text(json.dumps(meta,ensure_ascii=False,indent=2),encoding='utf8')
    else:meta['png']=sha(p)
    image=Image.open(p)
    need(image.size==im.size and image.mode==im.mode and image.tobytes()==im.tobytes(),'output pixels differ')
    need(load(q)==json.loads(json.dumps(meta)),'audit or source changed')
    print('LABEL REPLAY OK',meta['version'],len(meta['labels']),'labels; outside changes',meta['outside_changes'])

if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3:]==['--verify'])
