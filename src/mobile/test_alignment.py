"""Contract tests for expanded schemas, dependency execution and native-budget fallback."""
import json

def verify():
    from mobile import optimized,experiments,live_tools
    from tool_registry import functions
    from icl.inference import run_tools
    import config
    config.set_mode('sandbox')
    schema=optimized.schemas_from_registry(functions,list(functions),True)
    assert 'image_path' in schema['vllm']['parameters']['properties']
    assert 'image_path' not in schema['vllm']['parameters']['required']
    plan={'score':4,'tools':[{'name':name,'parameters':{}} for name in ['get_current_datetime','get_current_gps_coordinates','get_health_data','play_music','check_agenda_time_conflict']]}
    assert len(optimized.validate_plan(json.dumps(plan),schema,5,1,3,True)['tools'])==5
    try:optimized.validate_plan('{"score":0,"tools":[]}',schema,5,1)
    except ValueError:pass
    else:raise AssertionError('Paper score range not enforced')
    chain=[{'name':'get_current_gps_coordinates','parameters':{}},{'name':'get_city_weather','parameters':{'city':'$RESULT(get_current_gps_coordinates.city)','time':'today'}}]
    rows,memory=run_tools(chain)
    assert rows[1]['tool_parameters']['city'] and '$RESULT' not in rows[1]['tool_parameters']['city']
    class Bridge:
        def __init__(self,fail=False,stop_after_first=False):self.calls=[];self.fail=fail;self.stopped=False;self.stop_after_first=stop_after_first
        def cancelled(self):return self.stopped
        def readOnlyTool(self,payload):
            call=json.loads(payload);self.calls.append(call)
            if self.stop_after_first:self.stopped=True
            if call['name']=='get_current_datetime':
                return json.dumps({'status':'error','error':'test_upstream'} if self.fail else {'status':'ok','datetime':'2026-11-07T12:00:00+08:00[Asia/Shanghai]','source':'contract clock','simulated':False})
            return json.dumps({'status':'ok','text':call['parameters']['query'],'source':'contract encyclopedia','simulated':False})
    chain=[{'name':'get_current_datetime','parameters':{}},{'name':'wikipedia_search','parameters':{'query':'$RESULT(get_current_datetime.now_iso)'}}]
    bridge=Bridge();rows=live_tools.execute(chain,bridge)
    assert bridge.calls[1]['parameters']['query']=='2026-11-07T12:00:00+08:00'
    assert rows[0]['results']['source']=='contract clock'
    bridge=Bridge(True);rows=live_tools.execute(chain,bridge)
    assert len(bridge.calls)==1 and rows[1]['results']['status']=='error'
    bridge=Bridge();bridge.stopped=True
    try:live_tools.execute(chain,bridge)
    except RuntimeError as error:assert str(error)=='Cancelled'
    else:raise AssertionError('Already cancelled tool plan was executed')
    assert not bridge.calls
    bridge=Bridge(stop_after_first=True);rows=live_tools.execute(chain,bridge)
    assert len(bridge.calls)==1 and rows[1]['results']['error']=='Cancelled'
    calls=[]
    def limited(phase,messages,max_tokens):
        calls.append(phase)
        if len(calls)==1:raise RuntimeError(json.dumps({'error':'context_budget'}))
        if phase=='planning':return '{"score":1,"tools":[]}'
        raise AssertionError('Inactive decision generated a reply')
    row=optimized.run_sample('Do not interrupt me.', '',functions,limited,lambda x:[],experiment=experiments.options({}))
    assert row['status']=='ok' and len(row['optimization']['budget_reductions'])==1
    assert len(optimized.select_tools('weather',functions,has_image=True,limit=20))==20
    def score_repair(phase,messages,max_tokens):
        if phase=='planning':return '{"score":0,"tools":[]}'
        assert 'integer1..5' in messages[-1]['content']
        return '{"score":1,"tools":[]}'
    row=optimized.run_sample('Quiet reading; no interruption.', '',functions,score_repair,lambda _:[],experiment=experiments.options({}))
    assert row['status']=='ok' and row['decision']['score']==1 and len(row['optimization']['attempts'])==2
    def reply_contract(phase,messages,max_tokens):
        if phase=='planning':return '{"score":4,"tools":[{"name":"get_current_datetime","parameters":{}}]}'
        evidence=json.loads(messages[-1]['content'])['tools'][0]
        assert 'wall_ms' not in evidence and 'normalized_results' not in evidence
        assert evidence['results']['source']=='contract clock'
        return 'contract reply'
    row=optimized.run_sample('Current time.', '',functions,reply_contract,lambda _:[{'tool_name':'get_current_datetime','tool_parameters':{},'results':{'status':'ok','source':'contract clock'},'wall_ms':42,'normalized_results':{'error':'diagnostic sidecar'}}])
    assert row['status']=='ok'
    import tools.get_city_weather as weather_module
    old=weather_module.get_city_weather
    try:
        weather_module.get_city_weather=lambda **_: 'Network error: synthetic unavailable'
        rows=live_tools.execute([{'name':'get_city_weather','parameters':{'city':'Shanghai','time':'today'}}],Bridge())
        assert rows[0]['results']['status']=='error' and 'error' in rows[0]['results']
    finally:weather_module.get_city_weather=old
    return {'expanded_schema':True,'five_calls':True,'paper_score_range':True,'sandbox_chain':True,
            'live_dependency_and_provenance':True,'upstream_failure_blocks_dependent':True,'budget_fallback':True,'full20_candidates':True,
            'score_repair_bounds':True,'reply_evidence_excludes_diagnostics':True,'weather_network_failure_not_success':True,
            'cancelled_plan_never_dispatches':True,'cancellation_between_tools_blocks_next_call':True}
if __name__=='__main__':print(json.dumps(verify(),indent=2))
