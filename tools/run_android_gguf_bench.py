#!/usr/bin/env python3
"""Run one real-prompt CPU/GPU/NPU cell with integrity, thermal and ownership guards."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

p=argparse.ArgumentParser();p.add_argument('--serial',required=True);p.add_argument('--device',choices=['cpu','gpu','npu'],required=True)
p.add_argument('--bench-version',choices=['0.4.0','0.10.0','0.10.0-controlled-v1','0.10.0-controlled-v2','0.10.0-controlled-v3'],default='0.4.0')
p.add_argument('--vit-device',choices=['auto','CPU','GPUOpenCL','HTP0','HTP1'],default='auto')
p.add_argument('--native-log',choices=['info','debug'],default='info')
p.add_argument('--hexagon-fa-select',type=int,choices=[0,1,2])
p.add_argument('--hexagon-op-filter',choices=['ROPE','FLASH_ATTN_EXT'])
p.add_argument('--hexagon-mm-select',type=int,choices=[0,1,2])
p.add_argument('--vision-warmup-off',action='store_true')
p.add_argument('--warmup-adapter-version',choices=['v2'],default='v2')
p.add_argument('--model',required=True);p.add_argument('--model-sha256',required=True)
prompt_group=p.add_mutually_exclusive_group(required=True)
prompt_group.add_argument('--prompt',type=Path)
prompt_group.add_argument('--default-vlm-prompt',action='store_true',help='Use the pinned official Describe the image. template; never pass an untemplated image prompt')
prompt_group.add_argument('--image-prompt',type=Path,help='Raw user turn used with --image through the bundle chat template (accuracy mode)')
p.add_argument('--mmproj');p.add_argument('--mmproj-sha256');p.add_argument('--image');p.add_argument('--image-sha256')
p.add_argument('--repetitions',type=int,default=1);p.add_argument('--warmup',type=int,default=0)
p.add_argument('--stop-file',type=Path)
p.add_argument('--output',type=Path,required=True);p.add_argument('--sample-id');p.add_argument('--tokens',type=int,default=1024)
p.add_argument('--context',type=int,default=2048);p.add_argument('--layers',type=int,default=20);p.add_argument('--timeout',type=int,default=900);a=p.parse_args()
assert re.fullmatch(r'/data/local/tmp/contextagent/[A-Za-z0-9_./-]+\.gguf',a.model) and '..' not in Path(a.model).parts
assert re.fullmatch(r'[0-9a-f]{64}',a.model_sha256) and 1<=a.tokens<=1024 and a.context in (256,1024,2048)
assert 1<=a.repetitions<=4 and 0<=a.warmup<=1
if a.default_vlm_prompt:
    assert all([a.mmproj,a.mmproj_sha256,a.image,a.image_sha256])
elif a.image_prompt:
    assert all([a.mmproj,a.mmproj_sha256,a.image,a.image_sha256]),'Image prompt mode still needs the projector and image'
else:assert not any([a.mmproj,a.mmproj_sha256,a.image,a.image_sha256]),'Use the native VLM chat template for image input'
for value in [a.mmproj,a.image]:
    if value:assert re.fullmatch(r'/data/local/tmp/contextagent/[A-Za-z0-9_./-]+',value) and '..' not in Path(value).parts
for value in [a.mmproj_sha256,a.image_sha256]:
    if value:assert re.fullmatch(r'[0-9a-f]{64}',value)
if a.vit_device!='auto':assert (a.default_vlm_prompt or a.image_prompt) and a.bench_version.startswith('0.10.0-controlled-')
if a.native_log!='info':assert a.bench_version.startswith('0.10.0')
if a.hexagon_fa_select is not None:assert a.bench_version.startswith('0.10.0') and a.device=='npu'
if a.hexagon_op_filter is not None:assert a.bench_version.startswith('0.10.0') and a.device=='npu'
if a.hexagon_mm_select is not None:assert a.bench_version.startswith('0.10.0') and a.device=='npu'
if a.vision_warmup_off:assert (a.default_vlm_prompt or a.image_prompt) and a.bench_version.startswith('0.10.0-controlled-')
if a.bench_version=='0.10.0-controlled-v2':assert a.default_vlm_prompt
if a.bench_version=='0.10.0-controlled-v3':assert a.default_vlm_prompt or a.image_prompt
if a.image_prompt:assert a.bench_version.startswith('0.10.0-controlled-') and a.repetitions==1 and a.warmup==0
out=a.output.resolve();assert not out.exists(),'Collect the existing run; never repeat or overwrite it'
assert re.fullmatch(r'[A-Za-z0-9_.-]+',out.name)
adb=['adb','-s',a.serial];root='/data/local/tmp/contextagent/bench-v'+a.bench_version;binary=root+'/bin/geniex-bench'
def shell(args,check=True,timeout=20):
    r=subprocess.run([*adb,'shell',shlex.join(args)],capture_output=True,timeout=timeout)
    if check and r.returncode:raise RuntimeError(r.stderr.decode(errors='replace'))
    return r.stdout
def thermal():
    raw=shell(['dumpsys','thermalservice']).decode();match=re.search(r'Thermal Status:\s*(\d+)',raw)
    if not match:raise RuntimeError('Thermal status unavailable')
    return int(match[1])
status=thermal();assert status<=2,'Wait for system thermal status<=2 before starting a cell'
assert shell(['sha256sum',a.model],timeout=120).decode().split()[0]==a.model_sha256
prompt=a.prompt.resolve() if a.prompt else (a.image_prompt.resolve() if a.image_prompt else None)
blob=prompt.read_bytes() if prompt else b'Describe the image.'
prompt_hash=hashlib.sha256(blob).hexdigest()
remote='/data/local/tmp/contextagent/bench-runs/'+out.name
assert subprocess.run([*adb,'shell',shlex.join(['test','-e',remote])],capture_output=True,timeout=15).returncode==1,'Remote run exists or device unavailable; collect before repeating'
out.mkdir(parents=True)
shell(['mkdir','-p',remote])
if prompt:
    subprocess.run([*adb,'push',str(prompt),remote+'/prompt.txt'],capture_output=True,check=True,timeout=20)
    assert shell(['sha256sum',remote+'/prompt.txt']).decode().split()[0]==prompt_hash
if a.default_vlm_prompt or a.image_prompt:
    for path,digest in [(a.mmproj,a.mmproj_sha256),(a.image,a.image_sha256)]:
        assert shell(['sha256sum',path],timeout=120).decode().split()[0]==digest
cmd=['env','LD_LIBRARY_PATH='+root+'/lib:'+root+'/lib/llama_cpp','ADSP_LIBRARY_PATH='+root+'/lib',binary,
     '--plugin','llama_cpp','--device',a.device,'-m',a.model,
     '-n',str(a.tokens),'-c',str(a.context),'-ngl',str(a.layers if a.device in ('gpu','npu') else 0),'-t','4',
     '--temperature','0','--seed','42','--cell-id',out.name,'--output-json',remote+'/report.json']
if a.image_prompt:cmd+=['--prompt-file',remote+'/prompt.txt','--mmproj-path',a.mmproj,'--image',a.image]
elif prompt:cmd+=['--prompt-file',remote+'/prompt.txt']
else:cmd+=['--mmproj-path',a.mmproj,'--image',a.image]
if a.repetitions==1 and a.warmup==0:cmd+=['--accuracy']
else:cmd+=['--repetitions',str(a.repetitions),'--warmup',str(a.warmup)]
if a.bench_version.startswith('0.10.0'):cmd+=['--log',a.native_log]
if a.vit_device!='auto':cmd.insert(3,'CONTEXTAGENT_VIT_DEVICE='+a.vit_device)
if a.hexagon_fa_select is not None:cmd.insert(3,'GGML_HEXAGON_FA_SELECT='+str(a.hexagon_fa_select))
if a.hexagon_op_filter is not None:cmd.insert(3,'GGML_HEXAGON_OPFILTER=.*'+a.hexagon_op_filter+'.*')
if a.hexagon_mm_select is not None:cmd.insert(3,'GGML_HEXAGON_MM_SELECT='+str(a.hexagon_mm_select))
adapter_sha=None
if a.vision_warmup_off:
    check_name='factory-check-v2.json'
    check=json.loads((Path(__file__).resolve().parents[1]/'bench/vision'/check_name).read_text())
    assert check['status']=='passed' and check['only_warmup_changed']
    adapter='/data/local/tmp/contextagent/mtmd-warmup-config-'+a.warmup_adapter_version+'/libmtmd_warmup_config.so';adapter_sha=check['adapter_sha256']
    assert shell(['sha256sum',adapter]).decode().split()[0]==adapter_sha
    cmd[3:3]=['LD_PRELOAD='+adapter,'CONTEXTAGENT_DISABLE_VISION_WARMUP=1']
    if a.warmup_adapter_version=='v2':
        target=root+'/lib/llama_cpp/libmtmd.so'
        assert shell(['sha256sum',target]).decode().split()[0]==check['target_lib_sha256']
        cmd.insert(3,'CONTEXTAGENT_MTMD_LIBRARY='+target)
state=dict(status='running',sample_id=a.sample_id or out.name,serial=a.serial,device_requested=a.device,command=cmd,
           model_sha256=a.model_sha256,prompt_sha256=prompt_hash,thermal_before=status,remote_pid=None,
           mmproj_sha256=a.mmproj_sha256,image_sha256=a.image_sha256,
           bench_version=a.bench_version,vision_device_override=a.vit_device,native_log_level=a.native_log,
           hexagon_fa_select=a.hexagon_fa_select,
           hexagon_op_filter=a.hexagon_op_filter,
           hexagon_mm_select=a.hexagon_mm_select,
           vision_warmup_disabled=a.vision_warmup_off,warmup_adapter_sha256=adapter_sha,
           warmup_adapter_version=a.warmup_adapter_version if a.vision_warmup_off else None,
           prompt_framing='native fixed VLM chat template' if a.default_vlm_prompt else 'preformatted prompt file')
def save():(out/'state.json').write_text(json.dumps(state,indent=2)+'\n')
save();pid=None;stop=None;stopped_at=None;started=time.monotonic()
deadline=time.monotonic()+600
while thermal()>2:
    assert not (a.stop_file and a.stop_file.exists()),'Stopped before model launch'
    state['status']='waiting_after_asset_checks';save()
    assert time.monotonic()<deadline,'Cooldown pending after integrity checks; no model launched'
    time.sleep(2)
assert not (a.stop_file and a.stop_file.exists()),'Stopped before model launch'
state.update(status='running',thermal_before_inference=thermal());save();started=time.monotonic()
def stop_owned(signal='-TERM'):
    if pid is None:return False
    args=shell(['cat','/proc/'+str(pid)+'/cmdline'],check=False).split(b'\0')
    if args and args[0].decode(errors='replace')==binary and a.model.encode() in args:
        shell(['kill',signal,str(pid)],check=False);return True
    return False
with (out/'stdout.txt').open('wb') as stdout,(out/'stderr.txt').open('wb') as stderr:
    process=subprocess.Popen([*adb,'shell','echo __CONTEXTAGENT_BENCH_PID__=$$; exec '+shlex.join(cmd)],stdout=stdout,stderr=stderr,stdin=subprocess.DEVNULL)
    try:
        while process.poll() is None:
            if pid is None:
                with (out/'stdout.txt').open('rb') as stream:first=stream.readline(100)
                match=re.fullmatch(rb'__CONTEXTAGENT_BENCH_PID__=(\d+)\r?\n',first)
                if match:pid=int(match[1]);state['remote_pid']=pid;save()
            current=thermal()
            state['thermal_peak']=max(state.get('thermal_peak',current),current)
            point={'elapsed_s':time.monotonic()-started,'thermal_status':current,'remote_pid':pid}
            if pid is not None:
                raw=shell(['cat','/proc/'+str(pid)+'/status'],check=False).decode(errors='replace')
                for field in ['VmRSS','VmHWM','VmSwap']:
                    match=re.search(r'^'+field+r':\s+(\d+) kB',raw,re.M)
                    if match:point[field+'_kb']=int(match[1])
            with (out/'telemetry.jsonl').open('a') as telemetry:telemetry.write(json.dumps(point)+'\n')
            if stop is None and (current>=4 or time.monotonic()-started>a.timeout or (a.stop_file and a.stop_file.exists())):
                stop='thermal_status>=4' if current>=4 else 'timeout' if time.monotonic()-started>a.timeout else 'explicit_stop';stopped_at=time.monotonic();state['stop_reason']=stop;state['termination_sent']=stop_owned();save()
            if stopped_at is not None and time.monotonic()-stopped_at>15:
                state['forced_termination_sent']=stop_owned('-KILL');save()
                process.wait(timeout=10);break
            time.sleep(2)
    except BaseException as error:
        try:sent=stop_owned()
        except Exception:sent=False
        state.update(status='monitor_error',error=str(error),termination_sent=sent);save();raise
state.update(status='completed' if process.returncode==0 and stop is None else 'failed',exit_code=process.returncode,
             wall_s=time.monotonic()-started,thermal_after=thermal());save()
result=subprocess.run([*adb,'pull',remote+'/report.json',str(out/'report.json')],capture_output=True,timeout=20)
if state['status']=='completed':
    assert result.returncode==0,result.stderr.decode()
    native=json.loads((out/'report.json').read_text());assert len(native['runs'])==a.repetitions
    reason=native['runs'][0]['stop_reason']
    text='\n'.join(s[len('[gen ] '):] for s in (out/'stdout.txt').read_text().splitlines() if s.startswith('[gen ] '))
    record=dict(sample_id=state['sample_id'],raw_output=text,finish_reason='stop' if reason=='eos' else reason,
                native_stop_reason=reason,profile=native['runs'][0],prompt_sha256=prompt_hash,model_sha256=a.model_sha256,
                framing='Upstream print_gen_text format, build '+a.bench_version+': line prefixes removed; terminal newline not retained',tool_execution='not performed')
    if a.repetitions==1 and a.warmup==0:(out/'generation.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:state[k] for k in ['status','exit_code','wall_s','thermal_before','thermal_after']}))
raise SystemExit(0 if state['status']=='completed' else 1)
