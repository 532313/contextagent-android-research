#!/usr/bin/env python3
"""Run/collect a device task. Partial or invalid samples are never successful exits."""
import argparse
import json
from pathlib import Path
import re
import shlex
import subprocess
import tarfile
import time

def successful(result):
    tools=result.get('tools')
    tools_ok=tools is None or bool(tools) and all(isinstance(row.get('results'),dict) and row['results'].get('status')=='ok' for row in tools)
    return result.get('status') in ('ok','completed') and tools_ok and all(row.get('status')=='ok' for row in result.get('samples',[]))

def main():
    p=argparse.ArgumentParser()
    p.add_argument('task',choices=['python_test','wikipedia_test','tools_test','asr_test','signal_probe','notification_fixture','notification_fixture_delayed','notification_cleanup','performance_test','perception_cache_probe','perception_cache_clear','perception_cache_fixture','cache_study','smoke','batch','vision','compare','vision_suite','benchmark'])
    p.add_argument('--serial',required=True,help='Device serial reported by adb devices')
    p.add_argument('--model',choices=['qairt','gguf'],default='qairt')
    p.add_argument('--compute',choices=['npu','gpu','cpu'])
    p.add_argument('--profile',choices=['baseline','optimized','aligned','sft'],default='optimized')
    p.add_argument('--architecture',choices=['single','split','sft_split'],default='single')
    p.add_argument('--tools',choices=['live','sandbox'],default='live')
    p.add_argument('--limit',type=int,default=1);p.add_argument('--offset',type=int,default=0)
    p.add_argument('--persona');p.add_argument('--persona-mode',choices=['w_p','wo_p'],default='w_p')
    p.add_argument('--tool-policy',choices=['adaptive','all','compact'],default='adaptive')
    p.add_argument('--fewshot',type=int,choices=[0,1,3,10],default=0)
    p.add_argument('--vision-style',choices=['compact','paper'],default='compact')
    p.add_argument('--visual-policy',choices=['eager','tool_first','cached_eager'],default='eager')
    p.add_argument('--local-visual-only',action='store_true')
    p.add_argument('--eval-suite',choices=['mobile_eval.json','alignment_eval.json'],default='mobile_eval.json')
    p.add_argument('--threshold',type=int,choices=range(1,6),default=3)
    p.add_argument('--image');p.add_argument('--text');p.add_argument('--timeout',type=int,default=900)
    p.add_argument('--cold',action='store_true');p.add_argument('--collect',help='Existing run id; never starts a task')
    p.add_argument('--native-diagnostics',action='store_true')
    a=p.parse_args()
    if a.compute is None:a.compute='npu' if a.model=='qairt' else 'gpu'
    if a.model=='qairt' and a.compute!='npu' and a.profile!='sft':p.error('QAIRT uses NPU')
    if a.profile=='sft':
        if a.architecture!='sft_split' or a.model!='qairt' or a.compute not in ('cpu','gpu','npu') or a.fewshot!=0 or a.threshold!=3:
            p.error('SFT requires sft_split, QAIRT vision, CPU/GPU/NPU text, zero examples and threshold3')
    elif a.architecture=='sft_split':p.error('SFT architecture requires the canonical SFT profile')
    if a.architecture=='split' and a.model!='qairt':p.error('Split uses7B QAIRT vision and4B QAIRT text')
    if a.limit<1 or a.offset<0:p.error('limit>=1 and offset>=0 required')
    if a.collect and not re.fullmatch(r'\d+',a.collect):p.error('collect requires a numeric run id')
    adb=['adb','-s',a.serial]
    def command(args,check=True):
        if args[0]=='shell':args=['shell',shlex.join(args[1:])]
        r=subprocess.run(adb+args,capture_output=True)
        if check and r.returncode:raise RuntimeError(r.stderr.decode(errors='replace'))
        return r.stdout
    def directories():
        text=command(['shell','run-as','dev.contextagent.runner','ls','files/contextagent/runs'],False).decode()
        return set(re.findall(r'^\d+$',text,re.M))
    def collect(run_id,partial=False):
        path='files/contextagent/runs/'+run_id
        target=Path(__file__).resolve().parents[1]/'artifacts/phone-run'/run_id;target.mkdir(parents=True,exist_ok=True)
        archive=target/'device-records.tar'
        archive.write_bytes(command(['exec-out','run-as','dev.contextagent.runner','tar','-C',path,'-cf','-','.']))
        with tarfile.open(archive) as tar:tar.extractall(target,filter='data')
        archive.unlink()
        (target/'host_observation.json').write_text(json.dumps({'requested_cold_process':a.cold if not a.collect else None,
            'collection_only':bool(a.collect),'partial':partial,'host_elapsed_s':time.monotonic()-start},indent=2)+'\n')
        return target
    before=directories();run_id=a.collect;start=time.monotonic();last_report=0
    if not a.collect:
        if a.cold:command(['shell','am','force-stop','dev.contextagent.runner'])
        args=['shell','am','start','-n','dev.contextagent.runner/.MainActivity','--es','task',a.task,
              '--ei','limit',str(a.limit),'--ei','offset',str(a.offset),'--es','model',a.model,'--es','compute',a.compute,
              '--es','profile',a.profile,'--es','architecture',a.architecture,'--es','tool_mode',a.tools]
        args+=['--es','tool_policy',a.tool_policy,'--es','persona_mode',a.persona_mode,'--ei','fewshot',str(a.fewshot),'--es','vision_style',a.vision_style,'--es','eval_suite',a.eval_suite,'--ei','threshold',str(a.threshold)]
        if a.persona is not None:args+=['--es','persona',a.persona]
        if a.text:args+=['--es','text',a.text]
        if a.image:args+=['--es','image',a.image]
        if a.visual_policy!='eager':args+=['--es','visual_policy',a.visual_policy]
        if a.local_visual_only:args+=['--ez','local_visual_only','true']
        if a.native_diagnostics:args+=['--ez','native_diagnostics','true']
        print(command(args).decode(),flush=True)
    while time.monotonic()-start<a.timeout:
        if not run_id:
            new=directories()-before
            if new:run_id=sorted(new)[-1]
        if run_id:
            files=command(['shell','run-as','dev.contextagent.runner','ls','files/contextagent/runs/'+run_id],False).decode().split()
            # Native result is published before model cleanup. Collect only after
            # task_timing so backend-release evidence cannot be lost in a race.
            if ('result.json' in files or 'error.json' in files) and 'task_timing.json' in files:
                target=collect(run_id)
                name='result.json' if (target/'result.json').exists() else 'error.json'
                result=json.loads((target/name).read_text())
                summary={key:result[key] for key in ('status','vision','text','calls','error') if key in result}
                if 'samples' in result:summary['samples']=[{'sample_id':row['sample_id'],'status':row['status']} for row in result['samples']]
                print('DEVICE_RESULT',run_id,json.dumps(summary,ensure_ascii=False),flush=True)
                print('SAVED',target,flush=True)
                return 0 if name=='result.json' and successful(result) else 1
        if time.monotonic()-last_report>=20:
            print('Waiting',a.task,'run=',run_id,'elapsed_s=',int(time.monotonic()-start),flush=True);last_report=time.monotonic()
        time.sleep(2)
    if run_id:print('PARTIAL_SAVED',collect(run_id,True),flush=True)
    print('TIMEOUT: collect the existing run before restarting:',run_id,flush=True)
    return 2

if __name__=='__main__':raise SystemExit(main())
