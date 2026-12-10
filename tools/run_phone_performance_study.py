#!/usr/bin/env python3
"""Execute the frozen Latin-square phone study, checkpointing each owned cell.

Completed cells are never repeated. An interrupted/failed cell must be collected
and inspected explicitly. No microphone, notification, network, or tool access.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

p=argparse.ArgumentParser();p.add_argument('--serial',required=True);p.add_argument('--study',type=Path,required=True)
a=p.parse_args();out=a.study.resolve();base=Path(__file__).resolve().parents[1]
plan=json.loads((out/'protocol.json').read_text());adb=['adb','-s',a.serial];package='dev.contextagent.runner'
def shell(args):return subprocess.check_output(adb+['shell',*args],timeout=15).decode()
def thermal():
    m=re.search(r'Thermal Status:\s*(\d+)',shell(['dumpsys','thermalservice']))
    assert m,'Unknown thermal status';return int(m[1])
def focused():return any(package+'/' in x for x in re.findall(r'mCurrentFocus=.*',shell(['dumpsys','window'])))
def dirs():return set(re.findall(r'^\d+$',shell(['run-as',package,'ls','files/contextagent/runs']),re.M))
def save(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n')
def validate(run):
    folder=base/'artifacts/phone-run'/run
    result=json.loads((folder/'result.json').read_text())
    assert result['status']=='ok' and result['protocol']==plan['version'] and result['calls']==4
    assert len(result['records'])==4
    for row in result['records']:
        assert row['formatted_prompt_sha256']==plan['prompt_sha256']
        assert row['profile']['prompt_tokens']==plan['input_tokens'] and row['profile']['generated_tokens']==plan['output_tokens']
        assert row['profile']['stop_reason']=='length'
    loads=json.loads((folder/'model_loads.json').read_text());assert len(loads)==1 and loads[0]['from']=='' and loads[0]['to']=='text-sft'
    assert json.loads((folder/'task_timing.json').read_text())['model']['loaded']==''
    return result

assert focused(),'Do not replace another foreground app'
assert 'showing=false' in shell(['dumpsys','window','policy'])
installed=next(x.removeprefix('package:') for x in shell(['pm','path',package]).splitlines() if x.endswith('/base.apk'))
assert shell(['sha256sum',installed]).split()[0]==plan['apk_sha256']
assert shell(['run-as',package,'sha256sum',plan['model_phone_private_path']]).split()[0]==plan['model_sha256']
study={'status':'running','protocol_sha256':hashlib.sha256((out/'protocol.json').read_bytes()).hexdigest(),'cells':[]}
try:
    for block,order in enumerate(plan['orders'],1):
        for device in order:
            name=f'block{block}-{device}';path=out/(name+'.json')
            if path.exists():
                old=json.loads(path.read_text());assert old['status']=='completed','Inspect existing cell before retrying: '+name
                validate(old['run_id']);study['cells'].append(old);continue
            assert not (out/'PAUSE_PERFORMANCE').exists(),'Paused between cells; completed cells preserved'
            deadline=time.monotonic()+600
            while thermal()>2:
                assert time.monotonic()<deadline,'Cooldown still pending; no new cell started'
                time.sleep(2)
            assert focused() and 'showing=false' in shell(['dumpsys','window','policy']),'Device not ready'
            xml=shell(['-tt','uiautomator','dump','/dev/tty']);ui=ET.fromstring(xml[xml.index('<hierarchy'):xml.rfind('</hierarchy>')+12])
            button=next(n for n in ui.iter('node') if n.get('content-desc')=='发送消息或停止生成' and n.get('text')=='↑')
            x,y,X,Y=map(int,re.findall(r'\d+',button.get('bounds')));stop_point=[(x+X)//2,(y+Y)//2]
            before=dirs();cell={'status':'running','cell':name,'device':device,'thermal_before':thermal(),'started_unix':time.time(),'run_id':None}
            save(path,cell);save(out/'study-state.json',study);print('START',name,flush=True)
            cmd=[sys.executable,str(base/'tools/run_phone.py'),'performance_test','--serial',a.serial,'--profile','sft',
                 '--architecture','sft_split','--compute',device,'--model','qairt','--native-diagnostics','--cold','--timeout','600']
            with (out/(name+'-host.log')).open('w') as log:
                process=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,text=True)
                stopped=False
                while process.poll() is None:
                    if cell['run_id'] is None:
                        new=dirs()-before
                        assert len(new)<=1,'Concurrent task detected'
                        if new:cell['run_id']=new.pop();save(path,cell)
                    if cell['run_id'] and time.time()-cell['started_unix']>15:
                        alive=subprocess.run(adb+['shell','pidof',package],capture_output=True,timeout=10)
                        if not alive.stdout.strip():
                            cell['process_exit_observed']=True;save(path,cell)
                            process.terminate();process.wait(timeout=10);break
                    t=thermal();cell['thermal_peak']=max(cell.get('thermal_peak',t),t)
                    if t>=4 or (out/'STOP_PERFORMANCE').exists():
                        if not stopped:
                            if focused():shell(['input','tap',*[str(v) for v in stop_point]])
                            else:shell(['am','force-stop',package])
                            stopped=True;cell['stop_requested']='thermal>=4' if t>=4 else 'explicit_stop';save(path,cell)
                    time.sleep(2)
            cell.update(exit_code=process.returncode,thermal_after=thermal(),finished_unix=time.time())
            if process.returncode!=0 or stopped:cell['status']='failed'
            save(path,cell)
            assert process.returncode==0 and not stopped,'Cell not successful; inspect existing run: '+name
            result=validate(cell['run_id']);assert all(r['backend']=='text-sft/'+device for r in result['records'])
            cell.update(status='completed',first_total_wall_ms=result['records'][0]['total_wall_ms'],
                        warm_total_wall_ms=[r['total_wall_ms'] for r in result['records'][1:]])
            save(path,cell);study['cells'].append(cell);save(out/'study-state.json',study)
            print('DONE',name,'run',cell['run_id'],'first_ms',cell['first_total_wall_ms'],flush=True)
    study.update(status='completed',finished_unix=time.time());save(out/'study-state.json',study)
except BaseException as error:
    study.update(status='stopped_for_inspection',error=type(error).__name__+': '+str(error));save(out/'study-state.json',study);raise
finally:
    # Only the study's previously captured timeout is restored; no permissions are changed.
    state=out/'device-state.json'
    if state.exists():
        d=json.loads(state.read_text());shell(['settings','put','system','screen_off_timeout',str(d['original_timeout_ms'])])
        d.update(restore_pending=False,restored_at_unix=time.time());save(state,d)
