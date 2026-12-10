#!/usr/bin/env python3
"""Planning-only base/adapter comparison through the vendored Huggingface engine."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

root = Path(__file__).resolve().parents[1]
os.chdir(root)
p = argparse.ArgumentParser()
p.add_argument('--label', choices=['base-validation','control-validation','canonical-validation'], required=True)
p.add_argument('--adapter', type=Path)
p.add_argument('--resume', action='store_true')
p.add_argument('--protocol',choices=['format-control'],default='format-control')
p.add_argument('--message-layout',choices=['system','user'],default='system')
p.add_argument('--context-layout',choices=['repository','training'],default='repository')
p.add_argument('--inputs',type=Path)
p.add_argument('--output',type=Path)
p.add_argument('--pause-file',type=Path)
a = p.parse_args()
assert (a.label not in ['base-dev40','base-validation']) == bool(a.adapter)
lock = (root / 'training.lock').open('a')
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
os.environ.update(HF_HOME=str(root / '.cache/huggingface'), HF_HUB_OFFLINE='1',
                  HF_HUB_DISABLE_IMPLICIT_TOKEN='1', TOKENIZERS_PARALLELISM='false', WANDB_DISABLED='true',
                  TRITON_CACHE_DIR=str(root / '.cache/triton'),
                  ZIG_GLOBAL_CACHE_DIR=str(root / '.cache/zig'))
data_path = (a.inputs or root/'training/generated/evaluation-inputs-validation.json').resolve()
data = json.loads(data_path.read_text())
repo = root
data['source_inventory'] = {
    name: hashlib.sha256((repo/name).read_bytes()).hexdigest()
    for name in ['src/utils.py', 'src/calculate_scores.py', 'src/mobile/evaluation.py', data['system_prompt_path']]
}
sys.path.insert(0, str(repo / 'src'))
from utils import parse_proactive_agent_results
from mobile.evaluation import calls, strict_metrics, repository_metrics
if data.get('balanced_parser_audit'):
    from mobile.evaluation import extract_tool_literal,score_only_metrics

if a.output:
    output=a.output.resolve();assert output.is_relative_to(root/'evaluation')
elif a.message_layout!='system' or a.context_layout!='repository':
    output=root/'evaluation/layout-v2'/a.protocol/(a.message_layout+'-'+a.context_layout)/a.label
else:
    output = (root / 'evaluation/format-control' / a.label) if a.protocol=='format-control' else (root / 'evaluation' / a.label)
output.mkdir(parents=True, exist_ok=True)
adapter_digest = None
if a.adapter:
    a.adapter = a.adapter.resolve()
    assert a.adapter.is_relative_to(root / 'runs')
    adapter_digest = hashlib.sha256((a.adapter / 'adapter_model.safetensors').read_bytes()).hexdigest()
contract = dict(label=a.label, protocol=a.protocol, inputs_sha256=hashlib.sha256(data_path.read_bytes()).hexdigest(),
                adapter=str(a.adapter) if a.adapter else None, adapter_file_sha256=adapter_digest,
                generation=data['generation'], prompt_policy=data['prompt_policy'], source_inventory=data['source_inventory'],
                runner_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
contract.update(message_layout=a.message_layout,context_layout=a.context_layout,repository_path=str(repo.relative_to(root)))
contract_path = output / 'contract.json'
if contract_path.exists():
    assert a.resume and json.loads(contract_path.read_text()) == contract, 'Use explicit same-contract resume'
else:
    assert not a.resume and not any(output.iterdir())
    contract_path.write_text(json.dumps(contract, indent=2) + '\n')
records_path = output / 'samples.jsonl'
records = [json.loads(line) for line in records_path.read_text().splitlines()] if records_path.exists() else []
assert [row['sample_id'] for row in records] == [row['sample_id'] for row in data['cases'][:len(records)]]
state = dict(status='starting', label=a.label, pid=os.getpid(), completed=len(records), total=len(data['cases']))
state_path = output / 'state.json'
def save():
    temporary = state_path.with_suffix('.tmp')
    temporary.write_text(json.dumps(state, indent=2) + '\n')
    temporary.replace(state_path)
save()
try:
    import torch
    import bitsandbytes as bnb
    from llamafactory.chat import ChatModel
    args = dict(model_name_or_path=str(root / 'models/Qwen2.5-7B-Instruct'), trust_remote_code=False,
                template='qwen', finetuning_type='lora', infer_backend='huggingface', infer_dtype='bfloat16',
                quantization_method='bnb', quantization_bit=4, quantization_type='nf4', double_quantization=True,
                flash_attn='sdpa', do_sample=False, max_new_tokens=1024)
    if a.adapter:
        args['adapter_name_or_path'] = str(a.adapter)
    model = ChatModel(args)
    assert getattr(model.engine.model, 'is_loaded_in_4bit', False)
    state['four_bit_linear_modules'] = sum(isinstance(module, bnb.nn.Linear4bit) for module in model.engine.model.modules())
    assert state['four_bit_linear_modules'] == 196
    state.update(status='running', started_at_unix=time.time())
    save()
    system = (repo / data.get('system_prompt_path','prompt/prompt_sys.txt')).read_text()
    for case in data['cases'][len(records):]:
        if a.pause_file and a.pause_file.exists():
            state.update(status='paused',pause_reason='project pause marker');save();raise SystemExit(75)
        inp = case['input']
        user = f"Sensory Context:\n{inp['sensory_context']}\nPersona Context:\n{inp['persona']}"
        if a.context_layout=='training':
            user=f"Sensory Context: \n{inp['sensory_context']}\nPersona Context: \n{inp['persona']}\n"
        messages=[dict(role='user',content=user if a.message_layout=='system' else system+'\n'+user)]
        started = time.monotonic()
        responses = model.chat(messages, system=system if a.message_layout=='system' else None, do_sample=False, max_new_tokens=1024)
        assert len(responses) == 1
        response = responses[0]
        _, index, score, _, tools = parse_proactive_agent_results(response.response_text)
        plan = calls(tools)
        tail = response.response_text.split('## Tool Calling:', 1)[-1].strip()
        valid_score = score.isdigit() and 1 <= int(score) <= 5
        valid = (valid_score and index.lower() in ['true', 'false', 'medium'] and plan is not None
                 and '## Tool Calling:' in response.response_text and response.finish_reason == 'stop')
        record = dict(sample_id=case['sample_id'], status='ok' if valid else 'protocol_error',
                      reference=case['ground_truth'], argument_reference_usable='bad_tools_json' not in case.get('flags', []),
                      predictions=dict(proactive_score=score, proactive_idx=index, tools=tools,
                                       tool_planning=[call['name'] for call in plan] if plan is not None else []),
                      raw_output=response.response_text, prompt_tokens=response.prompt_length,
                      output_tokens=response.response_length, finish_reason=response.finish_reason,
                      wall_s=time.monotonic()-started, tool_execution='not performed',
                      repository_parser_truncated_valid_tail=plan is None and calls(tail) is not None)
        if valid_score:
            record['index_consistent_with_score'] = ((index.lower() in ['true', 'medium']) == (int(score) >= 3))
        if data.get('balanced_parser_audit'):
            literal=extract_tool_literal(response.response_text)
            balanced_plan=calls(literal) if literal is not None else None
            record['balanced_predictions']=dict(record['predictions'],tools=literal)
            record['balanced_status']='ok' if (valid_score and index.lower() in ['true','false','medium'] and balanced_plan is not None and response.finish_reason=='stop') else 'protocol_error'
        with records_path.open('a') as stream:
            stream.write(json.dumps(record, ensure_ascii=False) + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        records.append(record)
        state.update(completed=len(records), last_sample=case['sample_id'], elapsed_s=time.time()-state['started_at_unix'])
        save()
    strict = strict_metrics(records)
    strict.pop('execution_success_rate', None)
    legacy = repository_metrics(records, repo)
    legacy.pop('repository_argument_accuracy', None)
    legacy.pop('argument_denominator', None)
    report = dict(scope=data['policy'], contract=contract, strict=strict, repository_compatibility=legacy,
                  parser_diagnostics=dict(truncated_valid_tail=sum(row['repository_parser_truncated_valid_tail'] for row in records)),
                  limitations=['Planning only; tools and final answers not evaluated.',
                               'Previously exposed development subset, not heldout generalization.',
                               'Both models use the same NF4 inference and greedy1024-token limit.',
                               'Preserves repository inference system/user layout; training Alpaca instruction was part of user message.',
                               'Original repository tool regex can truncate nested lists or closing brackets inside quoted text; diagnostic count retained without silently repairing predictions.'])
    if data.get('balanced_parser_audit'):
        balanced=[dict(row,predictions=row['balanced_predictions'],status=row['balanced_status']) for row in records]
        report['balanced_parser_strict']=strict_metrics(balanced)
        report['score_only']=score_only_metrics(records)
        report['limitations'][3]='Message/task position and context whitespace are explicit experimental factors in the contract; all historical outputs are retained.'
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    state.update(status='completed', finished_at_unix=time.time())
    save()
except BaseException as exc:
    if isinstance(exc,SystemExit) and exc.code==75:raise
    state.update(status='error', error_type=type(exc).__name__, error=str(exc)[:1200])
    save()
    (output / 'exception.txt').write_text(traceback.format_exc())
    raise
