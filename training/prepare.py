#!/usr/bin/env python3
"""Freeze a train-only split and separate syntax/canonical variants; keep originals."""
import collections
import copy
import hashlib
import json
from pathlib import Path
import re
import sys

base = Path(__file__).resolve().parents[1]
repo = base
sys.path.insert(0, str(repo / 'src'))
from utils import parse_proactive_agent_results
from mobile.evaluation import calls, extract_tool_literal

source = base / 'data/cab/cab_train_sft.json'
expected_sha = '71e8be53e5acd99f76f8e6d690b32ef9bda4600b966b0e6ebb0c72c9aea1971a'
assert hashlib.sha256(source.read_bytes()).hexdigest() == expected_sha
rows = json.loads(source.read_text())
raw_path = repo / 'data/cab/cab_train.json'
raw = list(json.loads(raw_path.read_text()).items())
assert len(rows) == len(raw) == 600
target = base / 'training/generated'
target.mkdir(parents=True, exist_ok=True)

def frozen(name, obj):
    path = target / name
    text = json.dumps(obj, ensure_ascii=False, indent=2) + '\n'
    assert not path.exists() or path.read_text() == text, 'Frozen input differs: ' + name
    path.write_text(text)

clean = copy.deepcopy(rows)
repairs = []
parser_truncations = []
metadata = []
for i, (row, (sid, case)) in enumerate(zip(rows, raw)):
    assert case['Context information'] in row['input'], (i, sid)
    thoughts, index, score, _, legacy = parse_proactive_agent_results(row['output'])
    assert score.isdigit() and 1 <= int(score) <= 5
    assert (index.lower() in ('true', 'medium')) == (int(score) >= 3)
    literal = extract_tool_literal(row['output'])
    assert literal is not None
    plan = calls(literal)
    if plan is None:
        # Only repair a uniquely parseable single surplus right brace.
        candidates = {}
        for pos, char in enumerate(literal):
            if char == '}':
                candidate = literal[:pos] + literal[pos + 1:]
                if calls(candidate) is not None:
                    candidates.setdefault(candidate, pos)
        assert len(candidates) == 1, ('Needs manual target review', i)
        replacement, pos = next(iter(candidates.items()))
        clean[i]['output'] = row['output'].replace(literal, replacement, 1)
        repairs.append(dict(index=i, sample_id='cab_train-' + sid,
                            operation='delete one surplus right brace', offset_in_tool_literal=pos,
                            old_literal=literal, new_literal=replacement))
        plan = calls(replacement)
    elif calls(legacy) is None:
        parser_truncations.append(i)
    assert plan is not None and len(plan) <= 5
    metadata.append(dict(index=i, sample_id='cab_train-' + sid, category=case['Category'],
                         score=int(score), index_label=index, thoughts=thoughts.strip(),
                         sensory=case['Context information'], plan=plan))
assert [x['index'] for x in repairs] == [375, 444, 483]
assert parser_truncations == [195, 343, 464, 569]
assert sum(a != b for a, b in zip(rows, clean)) == 3

# Group exact/near sensory duplicates before stratification, without inspecting test data.
features = [set(re.findall(r"\w+", m['sensory'].casefold())) for m in metadata]
parent = list(range(600))
def find(i):
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i
def similarity(i, j):
    return len(features[i] & features[j]) / len(features[i] | features[j])
for i in range(600):
    for j in range(i):
        if similarity(i, j) >= .85:
            parent[find(i)] = find(j)
groups = collections.defaultdict(list)
for i in range(600):
    groups[find(i)].append(i)
groups = list(groups.values())
tie = lambda g: hashlib.sha256(('seed42:' + ','.join(map(str, g))).encode()).hexdigest()
groups.sort(key=tie)
scores = collections.Counter(m['score'] for m in metadata)
categories = collections.Counter(m['category'] for m in metadata)
selected_scores = collections.Counter()
selected_categories = collections.Counter()
validation = []
available = groups[:]
while len(validation) < 60:
    options = [g for g in available if len(g) <= 60 - len(validation)]
    assert options, 'Unable to create a 60-case group-preserving validation split'
    def cost(g):
        ss = selected_scores + collections.Counter(metadata[i]['score'] for i in g)
        cc = selected_categories + collections.Counter(metadata[i]['category'] for i in g)
        return (sum((ss[k] - n * .1)**2 / max(1, n * .1) for k, n in scores.items())
                + .2 * sum((cc[k] - n * .1)**2 / max(1, n * .1) for k, n in categories.items()), tie(g))
    group = min(options, key=cost)
    available.remove(group)
    validation.extend(group)
    selected_scores.update(metadata[i]['score'] for i in group)
    selected_categories.update(metadata[i]['category'] for i in group)
validation.sort()
training = sorted(set(range(600)) - set(validation))
assert len(training) == 540 and not set(training) & set(validation)
max_cross = max(similarity(i, j) for i in training for j in validation)
assert max_cross < .85

prompt_path = base / 'prompt/mobile_sft_canonical_v1.txt'
prompt = prompt_path.read_text()
assert hashlib.sha256(prompt.encode()).hexdigest() == 'c05c1acb881ee20037a06be2d5395cce31d0adb30d67dd77100c0b7a19329c7f'
canonical = []
cases = []
for row, m in zip(clean, metadata):
    persona = row['input'].split('\nPersona Context: \n', 1)[1].removesuffix('\n')
    inp = f"Sensory Context:\n{m['sensory']}\nPersona Context:\n{persona}"
    output = (f"<think>\n{m['thoughts']}\n</think>\n## Proactive Predictions\n"
              f'"Proactive index": {str(m["score"] >= 3).lower()}\n'
              f'"Proactive score": {m["score"]}\n## Tool Calling:\n'
              + (json.dumps(m['plan'], ensure_ascii=False) if m['plan'] else 'None'))
    assert calls(extract_tool_literal(output)) == m['plan']
    canonical.append(dict(system=prompt, instruction='', input=inp, output=output))
    cases.append(dict(sample_id=m['sample_id'], source='cab_train_validation_v1', category=m['category'],
                      input=dict(sensory_context=m['sensory'], persona=persona, image_path=None),
                      ground_truth=dict(proactive_score=m['score'], proactive_binary=m['score'] >= 3,
                                        tools=m['plan'], tool_planning=[t['name'] for t in m['plan']]), flags=[]))

frozen('syntax-clean-600.json', clean)
for prefix, dataset in [('control', rows), ('canonical', canonical)]:
    frozen(prefix + '-train.json', [dataset[i] for i in training])
    frozen(prefix + '-validation.json', [dataset[i] for i in validation])
frozen('syntax-repairs.json', repairs)
frozen('split-manifest.json', dict(seed=42, grouping='Sensory token-set Jaccard >=0.85, transitive closure',
       training_indices=training, validation_indices=validation,
       training_ids=[metadata[i]['sample_id'] for i in training], validation_ids=[metadata[i]['sample_id'] for i in validation],
       group_count=len(groups), max_cross_split_jaccard=max_cross,
       train_scores=dict(collections.Counter(metadata[i]['score'] for i in training)), validation_scores=dict(selected_scores),
       validation_categories=dict(selected_categories),
       policy='Train-only540/60 split, no frozen test access. Historical600-row adapter has seen this validation set and is not a heldout comparator.'))
inputs = json.loads((base / 'training/evaluation-template.json').read_text())
inputs.update(cases=[cases[i] for i in validation], source_sha256=expected_sha,
              policy='60 cases withheld from both fresh540-row refinement/control runs. No independent real-world or paper benchmark claim.',
              split_audit_sha256=hashlib.sha256((target / 'split-manifest.json').read_bytes()).hexdigest())
frozen('evaluation-inputs-validation.json', inputs)
frozen('manifest.json', dict(version='refinement-v1', original_sha256=expected_sha,
       raw_cab_sha256=hashlib.sha256(raw_path.read_bytes()).hexdigest(),
       generator_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
       syntax_repair_indices=[r['index'] for r in repairs], balanced_parser_recovers=parser_truncations,
       dataset_rows=600, fresh_train_rows=540, validation_rows=60,
       canonical_policy=['same score, thoughts and normalized tool/parameter values',
                         'task+frozen explicit protocol in system; sensory/persona alone in user',
                         'consistent whitespace and closing think tag; index derived from score>=3',
                         'drop tool descriptions; no-argument parameters normalized to{}'],
       experiment_policy='Two fresh5epoch rank8 NF4/Liger runs, same540/60 split. Combined layout/format/syntax intervention; not an isolated attribution to any single change.',
       primary_evaluation='Base, fresh control and canonical adapter receive identical frozen explicit-format system prompt. Original600-row model remains a development reference only.',
       promotion_gate=dict(score_accuracy='canonical>=base and fresh control', tool_macro_f1='canonical>=base and fresh control',
                           complete_protocol_coverage_min=.9, length_stops='canonical<=fresh control'),
       model_selection='Within each run choose minimum heldout loss checkpoint; then compare generation metrics. No frozen-test prompt or checkpoint tuning.'))
(target/'dataset_info.json').write_text((base/'training/dataset_info.json').read_text())
inventory = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(target.glob('*.json')) if p.name != 'source-inventory.json'}
frozen('source-inventory.json', inventory)
assert hashlib.sha256(source.read_bytes()).hexdigest() == expected_sha
print(json.dumps(dict(status='prepared', original_rows_preserved=True, syntax_repairs=3,
                     recovered_regex_truncations=4, train_rows=540, validation_rows=60,
                     max_cross_split_jaccard=max_cross, files=len(inventory))))
