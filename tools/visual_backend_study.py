"""Shared strict verifier for the controlled visual timing cohort."""
import hashlib
import json
from pathlib import Path
import re

def verify_cell(folder,plan,device):
    folder=Path(folder);state=json.loads((folder/'state.json').read_text());native=json.loads((folder/'report.json').read_text())
    assert state['status']=='completed' and state['exit_code']==0
    assert state['bench_version']==plan['bench_version'] and state['vision_warmup_disabled'] and state['warmup_adapter_version']=='v2'
    assert state['model_sha256']==plan['model_sha256'] and state['mmproj_sha256']==plan['mmproj_sha256'] and state['image_sha256']==plan['image_sha256']
    assert state['warmup_adapter_sha256']==plan['adapter_sha256']
    assert state['hexagon_mm_select']==(1 if device=='npu' else None)
    assert native['geniex_version']=='v0.10.0' and native['llama_cpp_version']=='19cce69'
    assert native['device']==device and native['device_id']=={'cpu':None,'gpu':'GPUOpenCL','npu':'HTP0'}[device]
    assert native['params']['n_threads']==4 and native['params']['n_ctx']==1024
    # resolve.c records its requested preset; the controlled create input and
    # native log below establish the effective64, independently of that field.
    if 'cli_ubatch_request' in plan:assert native['params']['n_ubatch']==plan['cli_ubatch_request'][device]
    rows=native['runs'];assert len(rows)==plan['requests_per_cell']
    allowed_stop=plan.get('allowed_stop_reasons',['length'])
    events=[json.loads(s.removeprefix('[study] ')) for s in (folder/'stdout.txt').read_text().splitlines() if s.startswith('[study] ')]
    prompts=[e for e in events if e['event']=='prompt'];outputs=[e for e in events if e['event']=='output'];walls=[e for e in events if e['event']=='request']
    assert len(prompts)==len(outputs)==len(walls)==len(rows)
    facts=re.sub(r'\x1b\[[0-9;]*m','',(folder/'stderr.txt').read_text())
    assert 'n_ctx=1024, n_batch=128, n_ubatch=64' in facts and 'n_threads=4, n_threads_batch=4' in facts
    assert 'CONFIG_ADAPTER: vision warmup disabled' in facts and 'mmproj loaded: vision=true' in facts
    encoder={'cpu':'CPU','gpu':'OpenCL','npu':'HTP1'}[device]
    assert 'CLIP using '+encoder+' backend' in facts
    assert 'offloaded '+('0' if device=='cpu' else '29')+'/29 layers' in facts
    assert re.search({'cpu':r'CPU_REPACK model buffer','gpu':r'OpenCL[^\n]*model buffer','npu':r'HTP0[^\n]*model buffer'}[device],facts)
    records=[]
    for i,(row,prompt,output,wall) in enumerate(zip(rows,prompts,outputs,walls)):
        assert prompt['run_idx']==output['run_idx']==wall['run_idx']==row['run_idx']==i
        assert prompt['prompt_idx']==output['prompt_idx']==wall['prompt_idx']==0
        assert hashlib.sha256(prompt['text'].encode()).hexdigest()==plan['formatted_prompt_sha256']
        assert row['prompt_tokens']==plan['input_tokens'] and row['gen_tokens']<=plan['output_tokens'] and row['stop_reason'] in allowed_stop
        if 'max_suspend_us' in plan:
            assert 0<=wall['suspend_us']<=plan['max_suspend_us'],'Device suspended during inference'
            assert wall['boottime_us']>0 and abs(wall['boottime_us']-wall['wall_us']-wall['suspend_us'])<=100
        assert wall['return_code']==0 and wall['wall_us']>0
        assert all(row[k]>0 for k in ['ttft_us','media_us','prompt_time_us','decode_time_us'])
        assert sum(c.isalpha() for c in output['text'])>=5,'Invalid symbol-only output'
        records.append(dict(row,request_wall_us=wall['wall_us'],suspend_us=wall.get('suspend_us'),boottime_us=wall.get('boottime_us'),text=output['text'],text_sha256=hashlib.sha256(output['text'].encode()).hexdigest()))
    stages={e['event']:e['wall_us'] for e in events if e['event'] in ('sdk_init','model_create')}
    assert set(stages)=={'sdk_init','model_create'} and all(x>0 for x in stages.values())
    telemetry=[json.loads(s) for s in (folder/'telemetry.jsonl').read_text().splitlines()]
    return {'device':device,'records':records,'stages_us':stages,'encoder_backend':encoder,
        'peak_rss_mib':max((x.get('VmHWM_kb',0) for x in telemetry),default=0)/1024,
        'peak_swap_mib':max((x.get('VmSwap_kb',0) for x in telemetry),default=0)/1024,
        'thermal_peak':max(x['thermal_status'] for x in telemetry)}
