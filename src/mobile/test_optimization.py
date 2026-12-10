"""Regression checks for observed protocol failures and execution boundaries."""
import json

def verify_optimization():
    from mobile.optimized import schemas_from_registry, validate_plan, run_sample, select_tools, compact_results
    from tool_registry import functions
    schemas=schemas_from_registry(functions,list(functions))
    assert schemas['check_agenda_time_conflict']['parameters']['properties']=={}
    assert schemas['wikipedia_search']['parameters']['required']==['query']
    valid={'score':4,'tools':[{'name':'wikipedia_search','parameters':{'query':'lettuce'}}]}
    assert validate_plan(json.dumps(valid),schemas)=={'active':True,**valid}
    multi={'score':4,'tools':[{'name':name,'parameters':{}} for name in ['get_current_datetime','check_agenda_time_conflict','get_health_data','play_music']]}
    assert len(validate_plan(json.dumps(multi),schemas)['tools'])==4
    assert len(compact_results([{'text':'fact'}]*4))==4
    assert compact_results([1,2,3,4,5])['truncated'] is True
    try:validate_plan(json.dumps({'score':4,'tools':multi['tools']+[multi['tools'][0]]}),schemas)
    except ValueError:pass
    else:raise AssertionError('Unbounded tool chain accepted')
    failures=[
        'Persona Context: the user is cooking pancakes',
        '{"score":0,"tools":[{"name":"wikipedia_search","parameters":{"query":"lettuce"}}]}',
        '{"score":6,"tools":[]}',
        '{"score":4,"tools":[{"name":"wikipedia_search","parameters":{"query":"query"}}]}',
        '{"score":4,"tools":[{"name":"check_agenda_time_conflict","parameters":{"time":"tomorrow"}}]}',
        '{"score":4,"tools":[{"name":"missing","parameters":{}}]}',
        '{"score":0,"score":4,"tools":[]}',
        '{"score":"4","tools":[]}',
        '{"score":4,"tools":[{"name":"wikipedia_search","parameters":{"query":NaN}}]}',
        '{"score":4,"tools":["get_health_data"]}',
        '{"score":4,"tools":[{"name":"check_bus_schedule","parameters":{"bus_stop":"Central","radius_m":null}}]}',
        '{"active":false,"score":4,"tools":[]}',
    ]
    for raw in failures:
        try: validate_plan(raw,schemas)
        except (ValueError,TypeError): pass
        else: raise AssertionError('Accepted invalid protocol: '+raw)
    executed=[];phases=[]
    def failed(phase,messages,max_tokens):phases.append(phase);return failures[1]
    row=run_sample('Explain lettuce.', '', functions, failed,lambda calls:executed.extend(calls),allowed=['wikipedia_search'])
    assert row['status']=='protocol_error' and len(phases)==2 and not executed
    outputs=iter([failures[3],json.dumps(valid),'Lettuce is a leafy vegetable.'])
    def repaired(phase,messages,max_tokens):return next(outputs)
    def execute(calls):
        executed.extend(calls)
        return [{'tool_name':calls[0]['name'],'results':{'text':'Lettuce is a leafy vegetable.'}}]
    row=run_sample('Explain lettuce.', '', functions, repaired,execute,allowed=['wikipedia_search'])
    assert row['status']=='ok' and len(executed)==1 and len(row['optimization']['attempts'])==2
    assert select_tools('What is the current date and time?',functions,limit=1)==['get_current_datetime']
    assert 'vllm' not in select_tools('look at a picture',functions,has_image=False,limit=20)
    return {'invalid_cases_rejected':len(failures)+1,'four_tool_plan_accepted':True,'bounded_repair':True,'invalid_tools_never_executed':True,
            'actual_agenda_signature_verified':True,'candidate_router_checked':True}

if __name__=='__main__':print(json.dumps(verify_optimization(),indent=2))
