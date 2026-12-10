"""Frozen train-only demonstrations and explicit experiment settings."""
import ast
import copy
import hashlib
import json
import random

PAPER_VISION_PROMPT = ('Describe the visible context for deciding whether assistance is useful. '
    'In at most two short sentences include observable actions, location cues, relevant objects, '
    'readable signs and spatial relationships. Mark uncertainty. Do not infer private identity, '
    'hidden intentions or facts not visible in the image.')

def options(cfg):
    value={'tool_policy':cfg.get('tool_policy','adaptive'),'candidate_limit':int(cfg.get('candidate_limit',8)),
           'max_calls':5,'min_score':1,'threshold':int(cfg.get('threshold',3)),
           'expose_optional':True,'compact_signatures':True}
    if value['tool_policy'] not in ('adaptive','all','compact'):raise ValueError('Unknown tool policy')
    if not 1<=value['candidate_limit']<=20 or not 1<=value['threshold']<=5:raise ValueError('Invalid experiment bounds')
    if value['tool_policy']=='compact':value['candidate_limit']=4
    return value

def frozen_ids(train,count):
    if count not in (0,1,3,10):raise ValueError('Supported fewshot counts:0,1,3,10')
    # One ordering makes each larger set contain the smaller set. Never reads test examples.
    keys=list(train);random.Random(42).shuffle(keys)
    return keys[:count]

def demonstrations(train,ids,persona=True):
    result=[]
    for sid in ids:
        item=train[sid]
        try:plan=ast.literal_eval(item['Tools']) if item['Tools']!='None' else []
        except (ValueError,SyntaxError):raise ValueError('Malformed training demonstration: '+sid)
        normalized=[]
        for call in plan:
            params=call.get('parameters',{})
            if params in (None,'None'):params={}
            if not isinstance(params,dict):raise ValueError('Invalid demonstration parameters: '+sid)
            normalized.append({'name':call['name'],'parameters':params})
        score=int(item['Proactive score'])
        if score<3:normalized=[]
        context={'context':item['Context information'],'persona':'.'.join(item.get('Personas',[])) if persona else ''}
        result.extend([{'role':'user','content':json.dumps(context,ensure_ascii=False)},
                       {'role':'assistant','content':json.dumps({'score':score,'tools':normalized},ensure_ascii=False)}])
    return result
