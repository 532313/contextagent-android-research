#!/usr/bin/env python3
"""Score indexed device results using explicit legacy and strict metric contracts."""
import argparse,json,sys
from pathlib import Path
repo=Path(__file__).resolve().parents[1];sys.path.insert(0,str(repo/'src'))
from mobile.evaluation import strict_metrics,repository_metrics
p=argparse.ArgumentParser();p.add_argument('--run-root',type=Path,default=repo/'artifacts/phone-run');p.add_argument('--index',type=Path,required=True);p.add_argument('--output',type=Path,default=repo/'results/mobile-eval.json');a=p.parse_args()
index=json.loads(a.index.read_text());result={'scope':'Offline scoring of the indexed device runs','variants':{}}
for variant,entries in index['variants'].items():
 records=[]
 for e in entries:
  run=a.run_root/e['run_id'];rows=json.loads((run/'result.json').read_text())['samples']
  for row in rows:
   ref=row['evaluation']['reference'];records.append({**row,'reference':ref,'argument_reference_usable':row['sample_id']!='visual-uniform'})
 ids=[r['sample_id'] for r in records];assert len(ids)==len(set(ids))
 result['variants'][variant]={'repository':repository_metrics(records,repo),'strict':strict_metrics(records)}
a.output.parent.mkdir(exist_ok=True,parents=True);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(a.output)
