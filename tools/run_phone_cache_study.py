#!/usr/bin/env python3
"""Run3 frozen within-process perception-cache comparisons, never replay old cases."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

p=argparse.ArgumentParser();p.add_argument('--serial',required=True);p.add_argument('--study',type=Path,required=True)
a=p.parse_args();out=a.study.resolve();base=Path(__file__).resolve().parents[1]
plan=json.loads((out/'protocol.json').read_text());adb=['adb','-s',a.serial];pkg='dev.contextagent.runner'
def shell(args):return subprocess.check_output(adb+['shell',*args],timeout=15).decode()
def focused():return any(pkg+'/' in x for x in re.findall(r'mCurrentFocus=.*',shell(['dumpsys','window'])))
def thermal():return int(re.search(r'Thermal Status:\s*(\d+)',shell(['dumpsys','thermalservice']))[1])
def save(p,d):p.write_text(json.dumps(d,ensure_ascii=False,indent=2)+'\n')
device_path=out/'device-state.json'
device=json.loads(device_path.read_text()) if device_path.exists() else None
if device: assert device['restore_pending']
study={'status':'running','cases':[]};save(out/'study-state.json',study)
try:
    for case in plan['cases']:
        name=case['id'];path=out/(name+'.json');assert not path.exists(),'Inspect existing case; never auto-repeat'
        deadline=time.monotonic()+600
        while thermal()>2:
            assert time.monotonic()<deadline,'Cooldown pending'
            time.sleep(2)
        assert focused() and 'showing=false' in shell(['dumpsys','window','policy'])
        xml=shell(['-tt','uiautomator','dump','/dev/tty']);r=ET.fromstring(xml[xml.index('<hierarchy'):xml.rfind('</hierarchy>')+12])
        n=next(n for n in r.iter('node') if n.get('content-desc')=='发送消息或停止生成' and n.get('text')=='↑')
        x,y,X,Y=map(int,re.findall(r'\d+',n.get('bounds')));point=[(x+X)//2,(y+Y)//2]
        image='/data/user/0/'+pkg+'/files/contextagent/data/'+('tools/test_img.png' if name=='vegetables' else 'vision_examples/'+('1.jpg' if name=='two-players' else '2.jpg'))
        assert shell(['run-as',pkg,'sha256sum',image]).split()[0]==case['image_sha256']
        row={'status':'running','case':name,'started_unix':time.time(),'thermal_before':thermal()};save(path,row)
        cmd=[sys.executable,str(base/'tools/run_phone.py'),'cache_study','--serial',a.serial,'--profile','sft','--architecture','sft_split',
             '--model','qairt','--compute','npu','--image',image,'--text',case['followup'],'--offset',str(case['offset']),
             '--persona','','--cold','--native-diagnostics','--timeout','600']
        if plan.get('local_visual_only'):cmd.append('--local-visual-only')
        print('START',name,flush=True)
        with (out/(name+'-host.log')).open('w') as log:
            proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,text=True);stopped=False
            while proc.poll() is None:
                t=thermal();row['thermal_peak']=max(row.get('thermal_peak',t),t)
                if t>=4 and not stopped:
                    if focused():shell(['input','tap',*[str(v) for v in point]])
                    else:shell(['am','force-stop',pkg])
                    stopped=True
                time.sleep(2)
        text=(out/(name+'-host.log')).read_text();m=re.search(r'DEVICE_RESULT (\d+)',text);assert m and not stopped,'Inspect interrupted run before retry'
        run=m[1];folder=base/'artifacts/phone-run'/run;result=json.loads((folder/'result.json').read_text())
        by={x['part']:x for x in result['parts']};calls={}
        for part in ['eager','cached_eager']:
            calls[part]=[json.loads(x) for x in (folder/part/'model_calls.jsonl').read_text().splitlines()]
        hashes={part:next((x['result'].get('formatted_prompt_sha256') for x in values if x['phase']=='planning'),None) for part,values in calls.items()}
        # Child runner manifests carry the fresh native model info supplied at their start.
        starts={part:json.loads((folder/part/'manifest.json').read_text())['model']['loaded'] for part in ['eager','cached_eager']}
        hit=bool(by['cached_eager']['perception_cache'] and by['cached_eager']['perception_cache'][0].get('hit'))
        functional=all(by[p]['sample_status']=='ok' and by[p]['sample'].get('predictions',{}).get('response') not in (None,'','None') for p in ['eager','cached_eager'])
        matched=bool(hashes['eager'] and hashes['eager']==hashes['cached_eager'])
        qualified=functional and matched and hit and all(x=='text-sft' for x in starts.values())
        row.update(status='completed',run_id=run,functional_ok=functional,cache_hit=hit,planning_prompt_hashes=hashes,
            matched_planning_input=matched,warm_start_models=starts,qualified_comparison=qualified,
            eager_wall_s=by['eager']['wall_s'],cached_wall_s=by['cached_eager']['wall_s'],
            latency_reduction_fraction=1-by['cached_eager']['wall_s']/by['eager']['wall_s'] if qualified else None,
            replies={p:by[p]['sample'].get('predictions',{}).get('response') for p in ['eager','cached_eager']},
            phases={p:[x['phase'] for x in v] for p,v in calls.items()},finished_unix=time.time())
        save(path,row);study['cases'].append(row);save(out/'study-state.json',study)
        print('DONE',name,'qualified',qualified,'eager_s',round(row['eager_wall_s'],2),'cached_s',round(row['cached_wall_s'],2),flush=True)
    study['status']='completed';save(out/'study-state.json',study)
finally:
    if device:
        shell(['settings','put','system','screen_off_timeout',str(device['original_timeout_ms'])]);device['restore_pending']=False;save(device_path,device)
