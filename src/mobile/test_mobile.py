"""Checks the import boundary, parser failures and original sandbox tool executor."""
import inspect
import json

def verify():
    import config
    config.set_mode('sandbox')
    import utils
    from tool_registry import functions, process_function_call
    assert len(functions)==20, sorted(functions)
    normal='''<think>test</think>
## Proactive Predictions
"Proactive index":True
"Proactive score":4
## Tool Calling:
[{"name":"get_current_datetime","parameters":"None"}]'''
    parsed=utils.parse_proactive_agent_results(normal)
    assert parsed[0]=='test' and parsed[1]=='True' and parsed[2]=='4',parsed
    assert utils.parse_proactive_agent_results('truncated')[2]=='None'
    assert utils.parse_proactive_agent_results('## Tool Calling: None')[-1]=='None'
    memory={}
    result=utils.execute_tools_with_memory([{'name':'get_current_gps_coordinates','parameters':'None'},
        {'name':'google_map','parameters':{'current_location':'$RESULT(get_current_gps_coordinates.city)','destination':'Central'}}],process_function_call,memory)
    assert len(result)==2 and 'raw::get_current_gps_coordinates' in memory,result
    assert result[1]['tool_parameters']['current_location']=='Hong Kong',result
    assert 'error' in json.loads(process_function_call({'name':'missing','parameters':{}}))
    checked=[]
    for name,fn in sorted(functions.items()):
        params={k:('2025-09-13' if k in ('time','date') else 'Hong Kong' if k in ('city','current_location','destination','bus_stop') else 'test')
                for k,p in inspect.signature(fn).parameters.items() if p.default is inspect.Parameter.empty}
        response=json.loads(process_function_call({'name':name,'parameters':params}))
        assert not isinstance(response,dict) or 'error' not in response,(name,response)
        checked.append(name)
    return {'checks':'parser, malformed output, original executor/memory, unknown tool, all sandbox tools','sandbox_tools':checked}

if __name__=='__main__': print(json.dumps(verify(),indent=2))

def verify_agent_backend():
    import contextlib,io
    from types import SimpleNamespace
    import utils
    from icl import inference as agent
    import config
    config.set_mode('sandbox')
    calls=[]
    def complete(model,messages):
        calls.append(messages)
        if len(calls)==1:
            return '## Proactive Predictions\n"Proactive index": True\n"Proactive score": 4\n## Tool Calling:\n[{"name":"get_current_datetime","parameters":"None"}]'
        return 'Injected backend response.'
    previous=agent.GENERATE_SANDBOX_RESPONSE
    utils.set_completion_backend(complete);agent.GENERATE_SANDBOX_RESPONSE=True
    try:
        args=SimpleNamespace(model_base='test',personas='w_p')
        with contextlib.redirect_stdout(io.StringIO()):
            result=agent.run_single_sample('test',{'Context information':'test','Personas':[]},args,'test','cab')
        assert len(calls)==2 and result['response']=='Injected backend response.',result
        assert result['tools_results'][0]['tool_name']=='get_current_datetime'
    finally:
        utils.set_completion_backend(None);agent.GENERATE_SANDBOX_RESPONSE=previous
    return {'completion_calls':len(calls),'sandbox_response_generated':True}


def verify_scalar_tool_binding():
    from icl import inference as agent
    import config
    config.set_mode('sandbox')
    original=[{'name':'wikipedia_search','parameters':'LLaMA fine-tuning'}]
    result,_=agent.run_tools(original)
    assert result[0]['tool_parameters']=={'query':'LLaMA fine-tuning'},result
    assert original[0]['parameters']=='LLaMA fine-tuning',original
    return {'scalar_parameter_bound_to_verified_signature':True}
