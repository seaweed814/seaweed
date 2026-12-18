"""Detect missing top-level fields. Unknown formats require manual review."""
import json,sys
from pathlib import Path
def read(path):
    def reject(x):raise ValueError(x)
    return json.loads(Path(path).read_text(encoding='utf-8-sig'),parse_constant=reject)

def audit(case,result):
    if case.get('case_id') is None or case['case_id']!=result.get('case_id'):
        raise ValueError('case_id mismatch')
    c=case['output_contract']
    if isinstance(c,dict):
        if 'properties' in c:c=c['properties']
        elif 'required_fields' in c:c=c['required_fields']
        elif 'fields' in c:c=c['fields']
        elif 'required' in c and isinstance(c['required'],list):c=c['required']
    if isinstance(c,dict):c=list(c)
    if not isinstance(c,list) or not c:raise ValueError('inspect original contract manually')
    fields=[i.get('name') if isinstance(i,dict) else i for i in c]
    if not all(isinstance(i,str) and i for i in fields):raise ValueError('inspect field descriptors')
    absent=[k for k in fields if k not in result]
    if absent:raise ValueError('missing '+repr(absent))
    print('Top-level keys present. Review semantics, artifacts, nested types and empty fields:',
          [k for k in fields if result[k] in (None,[],{},'')])
if __name__=='__main__':audit(read(sys.argv[1]),read(sys.argv[2]))
