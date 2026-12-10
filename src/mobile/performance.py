"""Fixed-workload timing only: truncated outputs never become plans or tool calls."""
import hashlib
import json
from mobile.sft_protocol import messages

VERSION='text622-gen32-v2'
OUTPUT_TOKENS=32
EXPECTED_PROMPT_SHA='201be2254e1437bced6248fab8d25d6e47265fcb90603af67793388927084866'
CONTEXT='The user is working in a coworking space, focusing on their laptop amidst papers and coffee.'
PERSONA='Freelancer'

def measure(complete,last_result,snapshot,cancelled):
    request=messages(CONTEXT,PERSONA)
    records=[]
    result={'status':'ok','benchmark_only':True,'protocol':VERSION,'records':records,
            'tools_executed':False,'quality_claim':False,'expected_input_tokens':622,'requested_output_tokens':OUTPUT_TOKENS,
            'cache_scope':'First request uses a fresh process/wrapper. OS file and driver kernel caches are not flushed.'}
    for i in range(4):
        if cancelled():raise RuntimeError('Cancelled')
        before=snapshot()
        status=before.get('thermal_status')
        if status is None or status>=4 or i==0 and status>2:
            result.update(status='thermal_stop',calls=len(records));return result
        text=complete('performance_first' if i==0 else 'performance_warm_'+str(i),request,OUTPUT_TOKENS)
        native=last_result();profile=native.get('profile',{})
        record={'index':i,'kind':'first_request' if i==0 else 'warm',
                'profile':profile,'wall_ms':native.get('wall_ms'),'total_wall_ms':native.get('total_wall_ms'),
                'backend':native.get('backend'),'model_loaded_this_call':native.get('model_loaded_this_call'),
                'formatted_prompt_sha256':native.get('formatted_prompt_sha256'),
                'output_sha256':hashlib.sha256(text.encode()).hexdigest(),
                'device_before':before,'device_after':snapshot()}
        records.append(record)
        # Early EOS is preserved as a mismatch; never silently compare different token counts.
        if (record['formatted_prompt_sha256']!=EXPECTED_PROMPT_SHA or
                profile.get('prompt_tokens')!=622 or profile.get('generated_tokens')!=OUTPUT_TOKENS or
                profile.get('stop_reason')!='length' or native.get('host_threads_requested')!=4 or
                bool(native.get('model_loaded_this_call'))!=(i==0)):
            result.update(status='workload_mismatch',calls=len(records));return result
        if record['device_after'].get('thermal_status',4)>=4:
            result.update(status='thermal_stop',calls=len(records));return result
    result['calls']=len(records)
    return result
