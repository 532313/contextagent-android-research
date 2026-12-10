"""Regression checks for unsafe/ambiguous SFT outputs and prompt parity."""
from pathlib import Path
from mobile.optimized import schemas_from_registry
from mobile.sft_protocol import normalize_plan,messages,run_sample,defaults_from_registry

def verify():
    def get_current_datetime():pass
    def google_map(current_location:str,destination):pass
    schemas=schemas_from_registry({'get_current_datetime':get_current_datetime,'google_map':google_map},['get_current_datetime','google_map'])
    def response(tools='None',score='1',index='false'):
        return f'<think>context</think>\n## Proactive Predictions\n"Proactive index": {index}\n"Proactive score": {score}\n## Tool Calling:\n{tools}'
    quiet=normalize_plan(response(),schemas);assert quiet['decision']=={'active':False,'score':1,'tools':[]}
    plan='[{"name":"get_current_datetime","parameters":"None","description":"clock"}]'
    active=normalize_plan(response(plan,'4','true'),schemas);assert active['decision']['tools']==[{'name':'get_current_datetime','parameters':{}}] and len(active['normalizations'])==2
    nested='[{"name":"google_map","parameters":{"current_location":"here [start]","destination":["park","station"]}}]'
    assert normalize_plan(response(nested,'3','medium'),schemas)['decision']['tools'][0]['parameters']['destination']==['park','station']
    invalid=[response(score='3.5',index='true'),response(score='4',index='false'),response(plan,score='2'),response(plan[:-1],'4','true'),
             response('[{"name":"get_current_datetime","name":"google_map","parameters":{}}]','4','true'),
             response('[{"name":"google_map","parameters":{}}]','4','true'),response('None\nextra prose'),
             response().replace('"Proactive score": 1','"Proactive score": 1\n"Proactive score": 1'),response().replace('## Tool Calling:',''),
             response('[{"name":"missing","parameters":{}}]','4','true')]
    for raw in invalid:
        try:normalize_plan(raw,schemas)
        except (ValueError,TypeError,SyntaxError):pass
        else:raise AssertionError('Invalid SFT output accepted: '+raw)
    prompt=Path(__file__).resolve().parents[2]/'prompt/mobile_sft_canonical_v1.txt'
    actual=messages('scene','persona',prompt);assert actual[1]['content']=='Sensory Context:\nscene\nPersona Context:\npersona'
    calls=[];executed=[]
    def complete(phase,request,max_tokens):
        calls.append(phase)
        if phase=='planning':assert max_tokens==1024;return response(plan,'4','true')
        assert phase=='reply' and 'contract clock' in request[-1]['content'];return 'contract reply'
    def execute(plan):
        executed.extend(plan);return [{'tool_name':'get_current_datetime','tool_parameters':{},'results':{'source':'contract clock','status':'ok'}}]
    functions={'get_current_datetime':get_current_datetime,'google_map':google_map}
    row=run_sample('scene','persona',functions,complete,execute,prompt)
    assert row['status']=='ok' and row['predictions']['response']=='contract reply' and row['predictions']['thoughts']=='context'
    assert calls==['planning','reply'] and len(executed)==1
    calls.clear();executed.clear()
    def rejected(phase,request,max_tokens):
        calls.append(phase)
        if phase=='planning_repair':assert 'Keep the Proactive Predictions' in request[-1]['content']
        return response(score='3.5',index='true')
    row=run_sample('scene','persona',functions,rejected,execute,prompt)
    assert row['status']=='protocol_error' and calls==['planning','planning_repair'] and not executed
    def book_uber(current_location:str,destination=None):pass
    def vllm(prompt:str,image_path:str='data/tools/test_img.png'):pass
    optional={'book_uber':book_uber,'vllm':vllm};contract=schemas_from_registry(optional,list(optional),True);defaults=defaults_from_registry(optional)
    raw=response('[{"name":"book_uber","parameters":{"current_location":"here","destination":"None"}}]','4','true')
    assert normalize_plan(raw,contract,defaults)['decision']['tools'][0]['parameters']=={'current_location':'here'}
    raw=response('[{"name":"vllm","parameters":{"prompt":"Identify the object","image_path":""}}]','4','true')
    assert normalize_plan(raw,contract,defaults,True)['decision']['tools'][0]['parameters']=={'prompt':'Identify the object'}
    try:normalize_plan(raw,contract,defaults,False)
    except ValueError as error:assert 'No selected image' in str(error)
    else:raise AssertionError('Vision tool admitted without a selected image')
    selected='/selected/vegetables.png'
    wrong=response('[{"name":"vllm","parameters":{"prompt":"Identify","image_path":"image.jpg"}}]','4','true')
    fixed=response('[{"name":"vllm","parameters":{"prompt":"Identify","image_path":"/selected/vegetables.png"}}]','4','true')
    calls.clear();executed.clear()
    def repair_image(phase,request,max_tokens):
        calls.append(phase)
        assert 'Selected image path: '+selected in request[-1]['content']
        if phase=='planning':return wrong
        if phase=='planning_repair':
            assert 'must be the selected image path or omitted' in request[-1]['content']
            return fixed
        return 'Identified vegetables'
    def execute_image(plan):
        assert plan[0]['parameters']['image_path']==selected
        executed.extend(plan)
        return [{'tool_name':'vllm','results':{'status':'ok','text':'cabbage'}}]
    row=run_sample('scene','',optional,repair_image,execute_image,prompt,True,selected)
    assert row['status']=='ok' and calls==['planning','planning_repair','reply'] and len(executed)==1
    assert row['optimization']['attempts'][0]['valid'] is False
    calls.clear();executed.clear()
    def persist_wrong(phase,request,max_tokens):calls.append(phase);return wrong
    row=run_sample('scene','',optional,persist_wrong,execute_image,prompt,True,selected)
    assert row['status']=='protocol_error' and not executed and calls==['planning','planning_repair']
    calls.clear();executed.clear()
    def unobserved_quiet(phase,request,max_tokens):
        calls.append(phase);return response()
    row=run_sample('An explicit image question.','',optional,unobserved_quiet,execute_image,prompt,True,selected,True)
    assert row['status']=='protocol_error' and not executed and calls==['planning','planning_repair']
    return {'valid_protocol_cases':3,'invalid_cases_rejected':len(invalid),'frozen_prompt_parity':True,
            'shared_executor_and_reply':True,'malformed_plans_never_executed':True,
            'declared_optional_defaults_only':True,'selected_image_required':True,
            'invented_image_path_rejected_before_execution':True,'image_repair_bounded':True,
            'unobserved_image_cannot_skip_actual_vision':True}

if __name__=='__main__':print(verify())
