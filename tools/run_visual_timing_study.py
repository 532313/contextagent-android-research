#!/usr/bin/env python3
"""Execute frozen visual cells once; resume completed cells without reruns."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from visual_backend_study import verify_cell

p=argparse.ArgumentParser();p.add_argument('--serial',required=True);p.add_argument('--study',type=Path,required=True);a=p.parse_args()
out=a.study.resolve();base=Path(__file__).resolve().parents[1];plan=json.loads((out/'protocol.json').read_text());adb=['adb','-s',a.serial]
def shell(*args):return subprocess.check_output(adb+['shell',*args],timeout=15).decode()
def thermal():return int(re.search(r'Thermal Status:\s*(\d+)',shell('dumpsys','thermalservice'))[1])
def battery():
    text=shell('dumpsys','battery');return {'level':int(re.search(r'^\s+level:\s*(\d+)',text,re.M)[1]),'temperature_c':int(re.search(r'^\s+temperature:\s*(\d+)',text,re.M)[1])/10,'charging':bool(re.search(r'powered: true',text)),'low_power':shell('settings','get','global','low_power').strip()}
def save():
    p=out/'study-state.json';tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(state,ensure_ascii=False,indent=2)+'\n');tmp.replace(p)
protocol_sha=hashlib.sha256((out/'protocol.json').read_bytes()).hexdigest()
if (out/'study-state.json').exists():
    old=json.loads((out/'study-state.json').read_text());assert old['protocol_sha256']==protocol_sha,'Protocol changed; preserve previous study'
    if old['status']=='completed':print('Already completed; no new cells started');raise SystemExit(0)
lock_owned=False
state={'status':'running','protocol_sha256':protocol_sha,'cells':[],'active_cell':None};save()
def lock_state():return shell('cmd','power','set-wakelock','list')
def require_lock():
    text=lock_state()
    assert re.search(r'Display -1, wakelock type: PARTIAL_WAKE_LOCK:.*held=true',text),'Study CPU wake lock lost'
    return text
try:
    if plan.get('cpu_wakelock')=='PARTIAL_WAKE_LOCK':
        before=lock_state();state['wake_lock']={'before':before,'status':'acquiring'};save()
        assert not re.search(r'Display -1, wakelock type: PARTIAL_WAKE_LOCK:.*held=true',before),'Pre-existing shell wake lock; do not share or release it'
        result=shell('cmd','power','set-wakelock','acquire','PARTIAL_WAKE_LOCK')
        assert 'held=true' in result
        lock_owned=True;state['wake_lock'].update(status='held',acquire=result,held=require_lock());save()
    for block,order in enumerate(plan['orders'],1):
        for device in order:
            name=f'{plan.get("run_prefix","vl7b-timing")}-b{block}-{device}';folder=out/name
            assert not (out/'STOP_STUDY').exists() and not (out/'PAUSE_STUDY').exists(),'Paused before new cell'
            if folder.exists():
                verified=verify_cell(folder,plan,device);row=json.loads((folder/'cell.json').read_text());assert row['status']=='completed'
                state['cells'].append(row);save();continue
            deadline=time.monotonic()+600
            while thermal()>2:
                assert time.monotonic()<deadline and not (out/'STOP_STUDY').exists(),'Cooldown/stop pending; completed cells retained'
                time.sleep(2)
            if lock_owned:require_lock()
            b=battery();assert b['level']>=15 and b['low_power']=='0' and b['charging']==plan['charging'],'Battery state outside frozen protocol'
            binary='/data/local/tmp/contextagent/bench-v'+plan['bench_version']+'/bin/geniex-bench'
            assert shell('sha256sum',binary).split()[0]==plan['benchmark_binary_sha256']
            row={'cell':name,'block':block,'device':device,'status':'running','battery_before':b,'screen_locked_before':'showing=true' in shell('dumpsys','window','policy'),'started_unix':time.time()}
            state['active_cell']=row;save()
            # The cell runner creates its own fresh output directory.
            cmd=[sys.executable,str(base/'tools/run_android_gguf_bench.py'),'--serial',a.serial,'--device',device,'--bench-version',plan['bench_version'],
                '--model',plan['model_remote'],'--model-sha256',plan['model_sha256'],'--default-vlm-prompt','--mmproj',plan['mmproj_remote'],'--mmproj-sha256',plan['mmproj_sha256'],
                '--image',plan['image_remote'],'--image-sha256',plan['image_sha256'],'--tokens',str(plan['output_tokens']),'--context','1024','--layers','29',
                '--repetitions',str(plan['requests_per_cell']),'--warmup','0','--vision-warmup-off','--warmup-adapter-version','v2','--native-log','info',
                '--vit-device','CPU' if device=='cpu' else 'auto',
                '--stop-file',str(out/'STOP_STUDY'),'--output',str(folder),'--timeout','600']
            if device=='npu':cmd+=['--hexagon-mm-select','1']
            print('START',name,flush=True)
            with (out/(name+'-host.log')).open('x') as log:r=subprocess.run(cmd,stdout=log,stderr=subprocess.STDOUT)
            if lock_owned:row['wake_lock_after']=require_lock()
            row.update(exit_code=r.returncode,status='failed',finished_unix=time.time(),battery_after=battery(),screen_locked_after='showing=true' in shell('dumpsys','window','policy'))
            if folder.exists():(folder/'cell.json').write_text(json.dumps(row,indent=2)+'\n')
            assert r.returncode==0,'Cell failed; inspect raw evidence before any retry'
            verified=verify_cell(folder,plan,device);assert row['battery_after']['charging']==plan['charging'] and row['battery_after']['low_power']=='0'
            row.update(status='completed',warm_ttft_ms=[x['ttft_us']/1000 for x in verified['records'][1:]],encoder_backend=verified['encoder_backend'],thermal_peak=verified['thermal_peak'])
            (folder/'cell.json').write_text(json.dumps(row,indent=2)+'\n');state['cells'].append(row);state['active_cell']=None;save();print('DONE',name,'warm_ttft_ms',row['warm_ttft_ms'],flush=True)
    state.update(status='completed',finished_unix=time.time());save()
except BaseException as error:
    state.update(status='stopped_for_inspection',error=type(error).__name__+': '+str(error));save();raise
finally:
    if lock_owned:
        try:
            result=shell('cmd','power','set-wakelock','release','PARTIAL_WAKE_LOCK')
            after=lock_state()
            assert not re.search(r'Display -1, wakelock type: PARTIAL_WAKE_LOCK:.*held=true',after),'Wake lock release failed'
            state['wake_lock'].update(status='released',release=result,after=after)
        except BaseException as error:
            state['wake_lock'].update(status='release_failed',error=str(error));raise
        finally:save()
