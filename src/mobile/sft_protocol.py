"""Explicit adapter for the frozen canonical SFT prompt and planning protocol.

Structural validation only: the caller must separately inspect generation stop
reason. Never infer a missing score or turn a malformed plan into abstention.
"""
import ast
import hashlib
import json
import inspect
from pathlib import Path
import re

PROMPT_SHA256='c05c1acb881ee20037a06be2d5395cce31d0adb30d67dd77100c0b7a19329c7f'

def messages(context,persona,prompt_path='prompt/mobile_sft_canonical_v1.txt'):
    prompt=Path(prompt_path).read_text()
    if hashlib.sha256(prompt.encode()).hexdigest()!=PROMPT_SHA256:
        raise ValueError('SFT prompt differs from the frozen training contract')
    return [{'role':'system','content':prompt},
            {'role':'user','content':f'Sensory Context:\n{context}\nPersona Context:\n{persona}'}]

def _literal(text):
    from mobile.optimized import _unique_object,_invalid_constant
    try:
        return json.loads(text,object_pairs_hook=_unique_object,parse_constant=_invalid_constant)
    except json.JSONDecodeError:
        tree=ast.parse(text,mode='eval')
        for node in ast.walk(tree):
            if isinstance(node,ast.Dict):
                keys=[]
                for key in node.keys:
                    if not isinstance(key,ast.Constant) or not isinstance(key.value,str):
                        raise ValueError('Tool dictionary keys must be literal strings')
                    keys.append(key.value)
                if len(keys)!=len(set(keys)):raise ValueError('Duplicate tool dictionary key')
        return ast.literal_eval(tree)

def defaults_from_registry(functions):
    return {name:{key:p.default for key,p in inspect.signature(fn).parameters.items()
                  if p.default is not inspect.Parameter.empty} for name,fn in functions.items()}

def normalize_plan(raw,schemas,optional_defaults=None,has_image=None,selected_image_path=None):
    """Return a validated decision plus explicit, semantics-preserving annotations."""
    from mobile.optimized import validate_plan
    score_lines=re.findall(r'(?m)^\s*"Proactive score"\s*:[^\n]*',raw)
    index_lines=re.findall(r'(?m)^\s*"Proactive index"\s*:[^\n]*',raw)
    if len(score_lines)!=1 or len(index_lines)!=1:raise ValueError('Exactly one score and index are required')
    score_match=re.fullmatch(r'\s*"Proactive score"\s*:\s*([1-5])\s*,?\s*',score_lines[0])
    index_match=re.fullmatch(r'\s*"Proactive index"\s*:\s*(true|false|medium)\s*,?\s*',index_lines[0],re.IGNORECASE)
    if not score_match or not index_match:raise ValueError('Invalid score or index literal')
    score=int(score_match[1]);index=index_match[1].lower()
    if (index in ('true','medium'))!=(score>=3):raise ValueError('Index disagrees with score threshold3')
    markers=list(re.finditer(r'(?m)^\s*## Tool Calling:\s*',raw))
    if len(markers)!=1:raise ValueError('Exactly one terminal tool section is required')
    literal=raw[markers[0].end():].strip()
    if not literal:raise ValueError('Missing tool literal')
    value=None if literal=='None' else _literal(literal)
    if value is None:
        if literal!='None':raise ValueError('No-tool output must be explicit None or []')
        value=[]
    if not isinstance(value,list):raise ValueError('Tool literal must be a list or None')
    normalized=[];annotations=[]
    for call in value:
        if not isinstance(call,dict) or not {'name','parameters'}<=call.keys() or set(call)-{'name','parameters','description'}:
            raise ValueError('Tool requires name/parameters and optional description')
        params=call['parameters']
        if params is None or params=='None':
            params={};annotations.append('no-argument sentinel normalized to{}')
        if isinstance(params,dict):
            params=dict(params)
            defaults=(optional_defaults or {}).get(call['name'],{})
            for key in list(params):
                if key in defaults and defaults[key] is None and params[key] in (None,'None'):
                    del params[key];annotations.append(call['name']+'.'+key+' omitted: declared default is None')
            if call['name']=='vllm':
                if has_image is False:raise ValueError('No selected image available for vllm')
                path=params.get('image_path')
                if selected_image_path is not None and path not in (None,'','user_camera_feed',
                        'data/tools/test_img.png','data/tools/test_image.png',selected_image_path):
                    raise ValueError('vllm.image_path must be the selected image path or omitted')
                if (has_image is True and params.get('image_path') in ('','user_camera_feed')
                        and defaults.get('image_path') in ('data/tools/test_img.png','data/tools/test_image.png')):
                    del params['image_path'];annotations.append('vllm.image_path uses the supplied selected image')
        if 'description' in call:annotations.append('tool description annotation omitted')
        normalized.append({'name':call['name'],'parameters':params})
    encoded=json.dumps({'score':score,'tools':normalized},ensure_ascii=False,allow_nan=False)
    decision=validate_plan(encoded,schemas,max_calls=5,min_score=1,threshold=3,allow_refs=True)
    thought=re.search(r'<think>(.*?)(?:<\\think>|</think>)',raw,re.DOTALL)
    return {'decision':decision,'thoughts':thought[1].strip() if thought else 'None',
            'protocol':'canonical-sft-v1','normalizations':annotations}

def run_sample(context,persona,functions,complete,execute,prompt_path='prompt/mobile_sft_canonical_v1.txt',has_image=False,selected_image_path=None,require_visual_tool=False,allowed=None):
    """Use the frozen SFT task, then the existing executor and grounded reply path."""
    from mobile.optimized import schemas_from_registry,finish_sample
    names=sorted(functions if allowed is None else allowed)
    if not names or not set(names)<=functions.keys():raise ValueError('Invalid request tool scope')
    schemas=schemas_from_registry(functions,names,expose_optional=True)
    defaults=defaults_from_registry(functions)
    if selected_image_path is not None:
        if not has_image:raise ValueError('A selected image path requires an actual image')
        context+='\nSelected image path: '+selected_image_path
    if require_visual_tool:
        if not has_image or selected_image_path is None:raise ValueError('Unobserved-image policy requires an actual selected image')
        context+='\nThe selected image has not been inspected yet. Call vllm to obtain visible evidence before answering this explicit image request.'
    if allowed is not None:context+='\nAvailable tools for this request: '+', '.join(names)+'. Do not call tools outside this request scope.'
    original=messages(context,persona,prompt_path)
    attempts=[];parsed=None
    for attempt in range(2):
        request=[dict(m) for m in original]
        if attempt:
            request[-1]['content']+='\nPrevious output invalid: '+attempts[-1]['error'][:180]+'. Keep the Proactive Predictions and Tool Calling sections; correct the invalid values.'
        raw=complete('planning' if not attempt else 'planning_repair',request,1024)
        try:
            parsed=normalize_plan(raw,schemas,defaults,has_image,selected_image_path)
            if require_visual_tool and not any(t['name']=='vllm' for t in parsed['decision']['tools']):
                raise ValueError('Unobserved selected image requires a vllm call before answering')
            attempts.append({'raw':raw,'valid':True,'normalizations':parsed['normalizations']});break
        except (ValueError,TypeError,KeyError,SyntaxError) as error:
            parsed=None
            attempts.append({'raw':raw,'valid':False,'error':str(error)})
    metadata={'attempts':attempts,'candidate_tools':names,'schemas':schemas,
              'planner_protocol':'canonical-sft-v1','system_prompt_sha256':PROMPT_SHA256,
              'decision_policy':'Model score1..5; active derived by threshold3; malformed outputs rejected',
              'fewshot_count':0,'input_compaction':{'context_truncated':False,'persona_truncated':False}}
    if parsed is None:return {'status':'protocol_error','optimization':metadata,'error':attempts[-1]['error']}
    return finish_sample(parsed['decision'],metadata,context,persona,complete,execute,thoughts=parsed['thoughts'])
