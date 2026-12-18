"""Prepare one reference-aware image request per unique new master.
Does not call or simulate any model. Use the runtime's actual image tool."""
from pathlib import Path
from series import read,put,need,digest,safe
import sys,json

def prepare(path,d):
    spec=read(path)
    policy=spec['profile']
    pending={}
    for role,m in policy['roles'].items():
        if not m.get('generate'):continue
        k=safe(m['asset'])
        refs=[]
        for link in m['refs']:
            p=(path.parent/link['path']).resolve()
            need(link['use'] in ('identity','style','anchor','content','mask'),'reference type')
            refs.append(dict(use=link['use'],file=str(p),sha256=digest(p.read_bytes()),scope=link['scope']))
        need(refs and m['preserve'] and m['allowed'],'reference and edit scope required')
        demand=dict(asset=k,references=refs,meaning=m['meaning'],preserve=m['preserve'],allowed=m['allowed'])
        demand['prompt']=(
          'Create a single reusable scientific illustration component. Use the attached images in order: '
          +json.dumps([(v['use'],v['scope']) for v in refs],ensure_ascii=False)
          +'. Identity and content control geometry and meaning. Style and anchor control appearance only. '
          +'Subject: '+m['meaning']+'. Exact invariants: '+m['preserve']+'. Change only: '+m['allowed']
          +'. Series specification: '+json.dumps(policy['style'],ensure_ascii=False)
          +'. One isolated component, centered, full silhouette including all functional details, generous clear margin. '
          +'No background scene, no extra copies, captions, letters, connector arrows, watermark or decorative objects. '
          +'Preserve intrinsic scientific markings exactly as specified. Transparent canvas if supported. Never mirror.')
        need(k not in pending or pending[k]==demand,'incompatible use of one master')
        pending[k]=demand
    d.mkdir(exist_ok=False,parents=True)
    for k,item in pending.items():put(d/(k+'.json'),item)
    print('Prepared only:',len(pending),'unique master requests')
if __name__=='__main__':prepare(Path(sys.argv[1]),Path(sys.argv[2]))
