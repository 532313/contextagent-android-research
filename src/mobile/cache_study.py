"""Within-process prime + matched follow-up A/B; no tool result caching."""
import copy
import json
from pathlib import Path
from mobile import perception_cache

def run(payload,bridge):
    cfg=json.loads(payload)
    if cfg.get('profile')!='sft' or cfg.get('architecture')!='sft_split' or not cfg.get('use_image'):
        raise ValueError('Cache study requires manual selected-image SFT')
    if not cfg.get('model',{}).get('vision_model_signature'):
        raise ValueError('A native vision-model identity is required for cache trials')
    root=Path(cfg['run_dir']);perception_cache.clear();parts=[]
    order=['eager','cached_eager'] if cfg.get('offset',0)%2==0 else ['cached_eager','eager']
    from mobile.runner import run as run_agent
    for name in ['prime',*order]:
        if bridge.cancelled():raise RuntimeError('Cancelled')
        child=copy.deepcopy(cfg);child.update(task='vision',run_dir=str(root/name),visual_policy='eager' if name=='prime' else name)
        child['model']=json.loads(str(bridge.modelInfo()))
        if name=='prime':child['text']='The user asks you to describe only the visible objects and actions in the selected image.'
        result=json.loads(run_agent(json.dumps(child),bridge));sample=result['samples'][0]
        (root/name/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
        parts.append({'part':name,'sample_status':sample['status'],'wall_s':sample['wall_s'],
                      'perception_cache':sample.get('perception_cache',[]),'sample':sample})
    primed=bool(parts[0]['perception_cache'] and parts[0]['perception_cache'][0].get('stored'))
    return json.dumps({'status':'completed' if primed and all(x['sample_status']=='ok' for x in parts[1:]) else 'partial',
                       'protocol':'same-image-local-vision-cache-v2' if cfg.get('local_visual_only') else 'same-image-perception-cache-v1','parts':parts,
                       'prime_observation_stored':primed,'prime_agent_status':parts[0]['sample_status'],
                       'prime_is_setup_not_quality_scored':True,
                       'calls':sum(x['sample']['model_calls'] for x in parts),
                       'initial_perception_only':True,'tool_answers_cached':False,
                       'cache_final':json.loads(perception_cache.snapshot_json())},ensure_ascii=False)
