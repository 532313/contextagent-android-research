"""Execute the repository's original ICL pipeline inside an Android CPython runtime."""
import contextlib
import ast
import hashlib
import inspect
import io
import json
import os
import platform
import shutil
import time
from pathlib import Path
from types import SimpleNamespace

VISION_PROMPT = ('Describe only visible objects, readable text, and relevant scene details. '
                 'Do not infer hidden contents, freshness, prices, or user intentions. '
                 'If something is unclear, say so. Be concise, at most 100 words.')

def run(payload, bridge):
    cfg=json.loads(payload)
    os.chdir(cfg['work_dir'])
    os.environ['APP_MODE']='sandbox'
    import config
    config.set_mode('sandbox')
    import utils
    from icl import inference as agent
    from tool_registry import functions, process_function_call
    from tools.vllm import set_local_backend
    out=Path(cfg['run_dir']);out.mkdir(parents=True,exist_ok=True)
    task=cfg['task']; phase='startup'; calls=[]
    profile=cfg.get('profile','optimized')
    if profile not in ('baseline','optimized','aligned','sft'): raise ValueError('Unknown profile')
    if profile=='sft':
        if cfg.get('architecture')!='sft_split':raise ValueError('SFT requires the dedicated text SFT architecture')
        if int(cfg.get('fewshot',0))!=0 or cfg.get('think','w_t')!='w_t':
            raise ValueError('Canonical SFT requires zero demonstrations and its trained CoT protocol')
        if cfg.get('threshold',3)!=3:raise ValueError('Canonical SFT uses the trained score threshold3')
    tool_mode='sandbox' if profile=='baseline' or task=='benchmark' else cfg.get('tool_mode','live')
    from mobile import optimized
    from mobile import live_tools,experiments
    aligned=experiments.options(cfg) if profile=='aligned' else None
    if aligned is not None:aligned['sandbox_visual']=(tool_mode=='sandbox')
    persona_mode=cfg.get('persona_mode','w_p')
    if persona_mode not in ('w_p','wo_p'):raise ValueError('Invalid persona mode')
    vision_style=cfg.get('vision_style','compact')
    if vision_style not in ('compact','paper'):raise ValueError('Invalid vision style')
    visual_policy=cfg.get('visual_policy','eager')
    if visual_policy not in ('eager','tool_first','cached_eager'):raise ValueError('Unknown visual policy')
    if visual_policy in ('tool_first','cached_eager') and (profile!='sft' or task!='vision' or
            not cfg.get('use_image',True) or cfg.get('trigger','manual')!='manual'):
        raise ValueError('Experimental visual policy requires an explicit manual SFT image request')
    local_visual_only=bool(cfg.get('local_visual_only',False))
    if local_visual_only and (profile!='sft' or task!='vision' or not cfg.get('use_image',True) or cfg.get('trigger','manual')!='manual'):
        raise ValueError('Local visual tools require a manual selected-image SFT request')
    manifest={'python':platform.python_version(),'platform':platform.platform(),'source_module':agent.__file__,
              'core_module':utils.__file__,'tool_count':len(functions),'tools':sorted(functions),'task':task,
              'tool_mode':'sandbox (vllm local when image mode)','final_generation_enabled':task!='python_test'}
    manifest['model']=cfg.get('model',{})
    manifest.update(profile=profile,architecture=cfg.get('architecture','single'),tool_mode=tool_mode,
                    optimization_limits=optimized.LIMITS if profile=='optimized' else {},
                    benchmark_claim=False)
    manifest.update(alignment_config=aligned,persona_mode=persona_mode,vision_style=vision_style)
    manifest.update(trigger=cfg.get('trigger','manual'),context_sources=cfg.get('context_sources',[]),visual_policy=visual_policy,local_visual_only=local_visual_only)
    if Path('mobile_source_manifest.json').is_file():
        manifest['source_build']=json.loads(Path('mobile_source_manifest.json').read_text())
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    if len(functions)!=20: raise RuntimeError('Incomplete tool registry: '+str(sorted(functions)))
    def complete(messages,max_tokens=512):
        if bridge.cancelled(): raise RuntimeError('Cancelled')
        request={'messages':messages,'max_tokens':max_tokens,'phase':phase}
        bridge.logLine('模型阶段: '+phase)
        start=time.perf_counter()
        result=json.loads(str(bridge.complete(json.dumps(request))))
        record={'phase':phase,'request':request,'result':result,'elapsed_s':time.perf_counter()-start}
        calls.append(record)
        with (out/'model_calls.jsonl').open('a') as f: f.write(json.dumps(record,ensure_ascii=False)+'\n')
        if 'error' in result: raise RuntimeError(json.dumps(result,ensure_ascii=False))
        if bridge.cancelled():raise RuntimeError('Cancelled')
        native_profile=result.get('profile',{})
        if profile=='sft' and phase in ('planning','planning_repair'):
            if not isinstance(native_profile,dict) or native_profile.get('stop_reason')!='eos':
                raise RuntimeError('SFT planning did not confirm native EOS; no tools executed')
        import csv
        timing_file=out/'timings.csv'
        is_new=not timing_file.exists()
        with timing_file.open('a',newline='') as f:
            writer=csv.writer(f)
            if is_new: writer.writerow(['phase','wall_ms','ttft_ms','prompt_ms','decode_ms','prompt_tokens','generated_tokens','stop_reason'])
            timing_profile=result.get('profile',{})
            if not isinstance(timing_profile,dict): timing_profile={}
            writer.writerow([phase,result.get('wall_ms'),*[timing_profile.get(k,'') for k in ('ttft_ms','prompt_ms','decode_ms','prompt_tokens','generated_tokens','stop_reason')]])
        return result['text']
    def stage_complete(name,messages,max_tokens):
        nonlocal phase
        phase=name
        return complete(messages,max_tokens)
    def completion_backend(model_id,messages):
        nonlocal phase
        phase='reply' if messages[0]['content']==Path('prompt/prompt_summarize.txt').read_text() else 'planning'
        return complete(messages,512)
    utils.set_completion_backend(completion_backend)
    agent.GENERATE_SANDBOX_RESPONSE=True
    image=Path(cfg['image'])
    if task in ('smoke','vision','compare','vision_suite') and image.is_file():
        manifest['image']={'path':str(image),'sha256':hashlib.sha256(image.read_bytes()).hexdigest()}
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    perception_cache_events=[]
    def vision(question=None):
        nonlocal phase
        question=question or (experiments.PAPER_VISION_PROMPT if vision_style=='paper' else optimized.VISION_PROMPT if profile!='baseline' else VISION_PROMPT)
        if not image.is_file(): raise FileNotFoundError(image)
        cap=128 if vision_style=='paper' else 96 if profile=='sft' else optimized.LIMITS['vision'] if profile!='baseline' else 180
        from mobile import perception_cache
        k=None
        if profile=='sft':
            k=perception_cache.key(hashlib.sha256(image.read_bytes()).hexdigest(),question,cap,
                                   cfg.get('model',{}).get('vision_model_signature'))
        cached=perception_cache.get(k) if visual_policy=='cached_eager' and k is not None else None
        if cached is not None:
            perception_cache_events.append({'hit':True,'key':k,'caption_sha256':cached['caption_sha256'],
                'source_run_id':cached['source_run_id'],'age_s':time.monotonic()-cached['born'],
                'scope':'initial perception only; tool answers never cached'})
            return cached['caption']
        phase='vision'
        target=out/('image-'+str(len(calls))+image.suffix)
        shutil.copyfile(image,target)
        with (out/'vision_inputs.jsonl').open('a') as f:
            f.write(json.dumps({'source_path':str(image),'copy':target.name,'sha256':hashlib.sha256(image.read_bytes()).hexdigest()})+'\n')
        caption=complete([{'role':'user','content':question,'image':str(image)}],cap)
        stored=False
        source=out.name if out.name.isdigit() else out.parent.name+'/'+out.name
        if calls[-1]['result'].get('profile',{}).get('stop_reason')=='eos':
            stored=perception_cache.put(k,caption,source)
        perception_cache_events.append({'hit':False,'key':k,'stored':stored,
            'caption_sha256':hashlib.sha256(caption.encode()).hexdigest(),'source_run_id':source})
        return caption
    def visual_tool(question,path):
        nonlocal phase
        chosen=Path(path) if path and path not in ('data/tools/test_img.png','data/tools/test_image.png') else image
        if not chosen.is_file(): raise FileNotFoundError(chosen)
        phase='vision_tool'
        if chosen.resolve()!=image.resolve(): raise ValueError('Only the selected image is available')
        messages=[{'role':'user','content':question,'image':str(chosen)}]
        if profile=='sft':
            guard=('Answer using only visible objects, actions and readable text. Do not infer names, causes, hidden contents, freshness or prices. '
                   'Say if unclear. Use at most45 words. ')
            if local_visual_only:
                messages=[{'role':'system','content':guard+'Use original_request as the task; tool_question is secondary context, not a replacement for the requested task.'},
                          {'role':'user','image':str(chosen),'content':json.dumps({'original_request':cfg.get('text',''),'tool_question':question},ensure_ascii=False)}]
            else:messages=[{'role':'user','content':guard+'Visual question: '+question,'image':str(chosen)}]
        return complete(messages,96 if profile=='sft' else 128 if vision_style=='paper' else optimized.LIMITS['vision'] if profile!='baseline' else 180)
    set_local_backend(visual_tool if task in ('vision','compare','vision_suite') else None)
    if task=='python_test':
        from mobile.test_mobile import verify
        result=verify()
        from mobile.test_optimization import verify_optimization
        result['optimization']=verify_optimization()
        from mobile.test_alignment import verify as verify_alignment
        result['alignment']=verify_alignment()
        return json.dumps({'status':'ok','checks':result,'manifest':manifest})
    if task=='performance_test':
        if profile!='sft' or cfg.get('architecture')!='sft_split':
            raise ValueError('Performance test requires the same canonical text SFT model')
        from mobile.performance import measure
        return json.dumps(measure(stage_complete,lambda:dict(calls[-1]['result']),
            lambda:json.loads(str(bridge.deviceSnapshot())),bridge.cancelled),ensure_ascii=False)
    if task=='wikipedia_test':
        result=live_tools.execute([{'name':'wikipedia_search','parameters':{'query':cfg.get('text') or 'lettuce'}}],bridge)
        return json.dumps({'status':'ok' if len(result)==1 and result[0].get('results',{}).get('status')=='ok' else 'partial',
                           'tools':result,'manifest':manifest},ensure_ascii=False)
    if task=='tools_test':
        result=live_tools.execute([{'name':'get_current_datetime','parameters':{}},
            {'name':'wikipedia_search','parameters':{'query':'lettuce'}},
            {'name':'check_agenda_time_conflict','parameters':{}}],bridge)
        return json.dumps({'status':'ok' if len(result)==3 and all(isinstance(r.get('results'),dict) and r['results'].get('status')=='ok' for r in result) else 'partial',
                           'tools':result,'manifest':manifest},ensure_ascii=False)
    if task=='smoke':
        set_local_backend(visual_tool)
        description=json.loads(process_function_call({'name':'vllm','parameters':{'prompt':optimized.VISION_PROMPT if profile=='optimized' else VISION_PROMPT,'image_path':str(image)}}))
        if isinstance(description,dict) and 'error' in description:
            raise RuntimeError(description['error'])
        phase='text_smoke'
        text=complete([{'role':'user','content':'What is 2 + 2? Reply with only the answer.'}],32)
        return json.dumps({'status':'ok','vision':description,'text':text,'calls':len(calls)},ensure_ascii=False)
    train=json.loads(Path('data/cab/cab_train.json').read_text())
    fewshot_count=int(cfg.get('fewshot',0));ids=experiments.frozen_ids(train,fewshot_count)
    args=SimpleNamespace(model_base='geniex-local',personas=persona_mode,think=cfg.get('think','w_t'),mode='sandbox',zs='false',n_fewshot=fewshot_count)
    if args.think not in ('w_t','wo_t'):raise ValueError('Invalid think mode')
    import copy
    demonstrations=agent.sanitize_demonstrations(copy.deepcopy({sid:train[sid] for sid in ids}),args.think,args.personas)
    sys_prompt=agent.load_prompts(args.zs,args.think).replace('{Examples}',json.dumps(demonstrations,ensure_ascii=False,indent=4))
    examples=experiments.demonstrations(train,ids,persona_mode=='w_p') if aligned else []
    manifest.update(fewshot_count=fewshot_count,fewshot_source='cab_train only; fixed seed42 ordering',
        train_sha256=hashlib.sha256(Path('data/cab/cab_train.json').read_bytes()).hexdigest(),
        demonstration_protocol='canonical-sft-v1; no demonstrations' if profile=='sft' else 'original CoT/text' if profile=='baseline' else 'JSON without generated CoT')
    if profile=='sft':
        from mobile import sft_protocol
        manifest.update(planner_protocol='canonical-sft-v1',system_prompt_sha256=sft_protocol.PROMPT_SHA256)
    manifest['fewshot_ids']=ids
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    samples=[]
    if task=='benchmark':
        suite_name=cfg.get('eval_suite','mobile_eval.json')
        if suite_name not in ('mobile_eval.json','alignment_eval.json'):raise ValueError('Unknown evaluation suite')
        suite=Path('data')/suite_name;manifest['eval_suite_name']=suite_name;manifest['eval_suite_sha256']=hashlib.sha256(suite.read_bytes()).hexdigest()
        suite_cases=json.loads(suite.read_text())['cases']
        offset=cfg.get('offset',0)
        for case in suite_cases[offset:offset+cfg['limit']]:
            sample={'Context information':case['input']['sensory_context'],'Personas':[case['input'].get('persona','')],
                    '_ground_truth':case['ground_truth'],'_flags':case.get('flags',[])}
            if case['input'].get('image_path'):
                sample.update(_image_path=str(Path(case['input']['image_path']).resolve()),_needs_vision=True)
            samples.append((case['sample_id'],sample))
    elif task=='batch':
        ds=json.loads(Path('data/cab/cab_test.json').read_text())
        active=[(k,v) for k,v in ds.items() if v['Tool planning']!='None']
        quiet=[(k,v) for k,v in ds.items() if v['Tool planning']=='None']
        ordered=[]
        for a,b in zip(active,quiet): ordered.extend([a,b])
        samples=ordered[:cfg['limit']]
    elif task in ('vision','compare','vision_suite'):
        cases=[('selected',image,cfg.get('text',''))]
        if task=='vision_suite':
            cases=[('vegetables',Path('data/tools/test_img.png').resolve(),'I am shopping and would appreciate useful help.'),
                   ('sport-1',Path('data/vision_examples/1.jpg').resolve(),'I would like some background information about this scene.'),
                   ('sport-2',Path('data/vision_examples/2.jpg').resolve(),'I would like some background information about this scene.'),
                   ('uniform',Path('data/vision_examples/3.jpg').resolve(),'I would like some background information about this scene.'),
                   ('logo',Path('data/vision_examples/logo.png').resolve(),'I want to learn about the subject shown here.')]
        for case_id,path,nonvisual in cases:
            image=path
            base={'Personas':[cfg.get('persona','')] if persona_mode=='w_p' else [], '_image_path':str(image),'Context information':'Nonvisual context: '+nonvisual}
            if task=='vision' and not cfg.get('use_image',True):
                samples.append((case_id+'-without-image',{'Personas':[cfg.get('persona','')] if persona_mode=='w_p' else [],'Context information':nonvisual}))
            else:
                samples.append((case_id+'-with-image',{**base,'_needs_vision':True}))
            if task in ('compare','vision_suite'):
                samples.append((case_id+'-without-image',{**base,'Context information':base['Context information']+'Not provided.'}))
    else: raise ValueError('Unknown task '+task)
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2))
    results=[]
    for sid,sample in samples:
        if persona_mode=='wo_p':sample['Personas']=[]
        if bridge.cancelled(): break
        if '_image_path' in sample:
            image=Path(sample['_image_path'])
        has_selected_image='_image_path' in sample and not sid.endswith('without-image')
        def unavailable_image(prompt,image_path='data/tools/test_img.png'):
            raise RuntimeError('No selected image available for this request')
        if sid.endswith('without-image'):
            set_local_backend(unavailable_image)
        elif task in ('vision','compare','vision_suite'):
            set_local_backend(visual_tool)
        bridge.logLine(profile+' 样本: '+sid)
        capture=io.StringIO()
        start=time.perf_counter()
        before=json.loads(str(bridge.deviceSnapshot()))
        call_start=len(calls)
        perception_event_start=len(perception_cache_events)
        try:
            if sample.get('_needs_vision') and visual_policy in ('eager','cached_eager'):
                caption=vision()
                (out/(sid+'-visual_context.txt')).write_text(caption)
                sample['Context information']+='\nVisual observations: '+caption
            if profile in ('optimized','aligned','sft'):
                def execute(plan):
                    if local_visual_only and any(t['name']!='vllm' for t in plan):
                        raise ValueError('Tool outside explicit local visual scope')
                    if tool_mode=='live':
                        callback=(lambda prompt,image_path='data/tools/test_img.png':visual_tool(prompt,image_path)) if has_selected_image else unavailable_image
                        return live_tools.execute(plan,bridge,callback)
                    return agent.run_tools(plan)[0]
                if profile=='sft':
                    row=sft_protocol.run_sample(sample['Context information'],'.'.join(sample.get('Personas',[])),functions,
                        stage_complete,execute,has_image=has_selected_image,
                        selected_image_path=str(image.resolve()) if has_selected_image else None,
                        require_visual_tool=visual_policy=='tool_first',allowed=('vllm',) if local_visual_only else None)
                else:
                    row=optimized.run_sample(sample['Context information'],'.'.join(sample.get('Personas',[])),functions,
                        stage_complete,execute,has_image=has_selected_image,
                        allowed=live_tools.LIVE_TOOLS if tool_mode=='live' else None,experiment=aligned,examples=examples)
            else:
                with contextlib.redirect_stdout(capture):
                    prediction=agent.run_single_sample(sid,sample,args,sys_prompt,'cab')
                status='ok'
                if prediction['proactive_score']=='None' or prediction['proactive_idx']=='None': status='parse_error'
                tool_results=prediction.get('tools_results')
                if isinstance(tool_results,list) and any('error' in json.dumps(r.get('results',{})).lower() for r in tool_results): status='tool_error'
                row={'status':status,'predictions':prediction}
            row.update(sample_id=sid,input={'sensory_context':sample['Context information'],'persona':sample.get('Personas',[])},
                       image_path=str(image) if '_image_path' in sample else None,wall_s=time.perf_counter()-start,
                       perception_cache=list(perception_cache_events[perception_event_start:]))
            if '_ground_truth' in sample:
                prediction=row.get('predictions',{})
                gt=sample['_ground_truth'];predicted=prediction.get('proactive_idx')
                try: planned=ast.literal_eval(prediction.get('tools','None')) or []
                except (ValueError,SyntaxError): planned=[]
                names={c.get('name') for c in planned if isinstance(c,dict)}
                expected=set(gt['tool_planning'])
                candidates=set(row.get('optimization',{}).get('candidate_tools',functions))
                row['evaluation']={'reference':gt,'reference_flags':sample.get('_flags',[]),
                    'decision_match':predicted in ('True','False') and (predicted=='True')==gt['proactive_binary'],
                    'tool_set_exact_match':names==expected,'tool_recall':len(names&expected)/len(expected) if expected else None,
                    'candidate_tool_recall':len(candidates&expected)/len(expected) if expected else None,
                    'final_answer_correctness':'not automatically scored; manual review required'}
        except Exception as e:
            row={'sample_id':sid,'status':'error','error':repr(e),'wall_s':time.perf_counter()-start}
        row['device_before']=before;row['device_after']=json.loads(str(bridge.deviceSnapshot()))
        row['model_calls']=len(calls)-call_start
        (out/(sid+'.log')).write_text(capture.getvalue())
        results.append(row)
        with (out/'samples.jsonl').open('a') as f: f.write(json.dumps(row,ensure_ascii=False)+'\n')
        bridge.logLine(json.dumps(row,ensure_ascii=False))
    return json.dumps({'status':'cancelled' if bridge.cancelled() else 'completed','samples':results,'calls':len(calls),'manifest':manifest},ensure_ascii=False)
