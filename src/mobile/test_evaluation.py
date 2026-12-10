"""Checks metrics cannot reward parse failure or substitute execution success for exact args."""
from pathlib import Path
from mobile.evaluation import strict_metrics,repository_metrics,calls,extract_tool_literal,score_only_metrics

def verify():
 ref={'proactive_score':4,'tools':[{'name':'wikipedia_search','parameters':{'query':'lettuce'}}],'tool_planning':['wikipedia_search']}
 wrong={'sample_id':'wrong','status':'ok','reference':ref,'predictions':{'proactive_score':'4','tools':str([{'name':'wikipedia_search','parameters':{'query':'CPS'}}]),'tools_results':[{'tool_name':'wikipedia_search','results':{'text':'CPS'}}]}}
 strict=strict_metrics([wrong]);legacy=repository_metrics([wrong],Path(__file__).resolve().parents[2])
 assert strict['args_given_exact_tool_multiset']==0 and legacy['repository_argument_accuracy']==1
 invalid={'sample_id':'invalid','status':'parse_error','reference':{'proactive_score':1,'tools':[],'tool_planning':[]},'predictions':{'proactive_score':'None','tools':'None','tools_results':'None'}}
 assert strict_metrics([invalid])['acc_p_all_cases']==0
 assert repository_metrics([invalid],Path(__file__).resolve().parents[2])['acc_p']==1
 empty={**invalid,'status':'ok','predictions':{'proactive_score':'1','tools':'None','tools_results':'None'}}
 assert strict_metrics([empty])['tool_macro_f1']==1 and strict_metrics([empty])['strict_plan_unordered_accuracy']==1
 excluded={**wrong,'argument_reference_usable':False};assert strict_metrics([excluded])['args_given_exact_tool_multiset'] is None
 return {'checks':5,'wrong_args_exposed':True,'invalid_abstention_not_rewarded':True}

def verify_tool_section():
 nested='[{"name":"google_map","parameters":{"destination":["visitor center","parking lot"]}}]'
 quoted='[{"name":"google_search","parameters":{"query":"cafes [nearby] and \\\"tea\\\""}}]'
 for value in (nested,quoted,'None','[]'):
  assert calls(value) is not None
  assert calls(extract_tool_literal('## Tool Calling:\n'+value)) == calls(value)
 assert extract_tool_literal('missing header') is None
 for tail in ('', '[{"name":"search","parameters":{}}', '[{"name":"search","parameters":{}}}]', 'None\nadditional prose'):
  value=extract_tool_literal('## Tool Calling:\n'+tail)
  assert value is not None and calls(value) is None
 invalid={'sample_id':'invalid','status':'protocol_error','reference':{'proactive_score':1},'predictions':{'proactive_score':'None'}}
 valid={**invalid,'predictions':{'proactive_score':'1'}}
 result=score_only_metrics([invalid,valid]);assert result['accuracy_all_cases']==.5 and result['score_coverage']==.5
 return {'checks':10,'nested_and_quoted_brackets_preserved':True,'malformed_output_not_repaired':True}

if __name__=='__main__':print({'metrics':verify(),'tool_section':verify_tool_section()})
