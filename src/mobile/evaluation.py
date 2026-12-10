"""Explicit evaluation policies; repository compatibility is separate from strict scoring."""
import ast
import collections
import contextlib
import hashlib
import io
import json
import math
import re
from pathlib import Path
from typing import Dict, List, Tuple

NONE = (None, 'None', '')

def score(value):
    if type(value) is int and 0 <= value <= 5:
        return value
    if isinstance(value, str) and value.isdigit() and 0 <= int(value) <= 5:
        return int(value)
    return None

def calls(value):
    if value is None or value == 'None':
        return []
    if isinstance(value, str):
        try:
            value = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            return None
    if not isinstance(value, list):
        return None
    normalized = []
    for call in value:
        if not isinstance(call, dict) or not isinstance(call.get('name'), str):
            return None
        params = call.get('parameters', {})
        if params is None or params == 'None':
            params = {}
        if not isinstance(params, dict):
            return None
        normalized.append({'name': call['name'], 'parameters': params})
    return normalized

def extract_tool_literal(output):
    """Read the terminal tool section without truncating nested/quoted brackets.

    Keep malformed literals intact so callers reject them rather than treating
    them as a correct empty plan. No model output is repaired here.
    """
    marker = re.search(r'(?m)^\s*## Tool Calling:\s*', output)
    return output[marker.end():].strip() if marker else None

def score_only_metrics(records, threshold=3):
    """Score the decision independently of tool syntax; missing scores are wrong."""
    counts = collections.Counter()
    correct = valid = 0
    for row in records:
        gold = int(row['reference']['proactive_score']) >= threshold
        value = row.get('predictions', {}).get('proactive_score')
        parsed = score(value)
        if parsed is None or parsed < 1:
            counts['invalid_positive' if gold else 'invalid_negative'] += 1
            continue
        valid += 1
        prediction = parsed >= threshold
        correct += prediction == gold
        counts['tp' if gold and prediction else 'fn' if gold else 'fp' if prediction else 'tn'] += 1
    n = len(records)
    return dict(cases=n, valid_scores=valid, score_coverage=valid/n if n else None,
                accuracy_all_cases=correct/n if n else None,
                accuracy_valid_scores_only=correct/valid if valid else None,
                confusion=dict(counts))

def canonical(plan, ordered=False):
    values = [json.dumps(c, sort_keys=True, ensure_ascii=False, separators=(',', ':')) for c in plan]
    return values if ordered else sorted(values)

def strict_metrics(records, threshold=3):
    n = len(records)
    confusion = collections.Counter()
    exact = ordered_exact = valid_decisions = valid_plans = ok = 0
    conditional_args = correct_args = excluded_args = 0
    sqerr = []; precision = []; recall = []; f1 = []; issues = []
    for row in records:
        gt = row['reference']; pred = row.get('predictions', {})
        gs = score(gt.get('proactive_score')); ps = score(pred.get('proactive_score'))
        assert gs is not None, 'Invalid reference score'
        active = gs >= threshold
        decision_valid = ps is not None and row.get('status') not in ('parse_error', 'protocol_error', 'error', 'interrupted')
        valid_decisions += decision_valid
        if not decision_valid:
            confusion['invalid_positive' if active else 'invalid_negative'] += 1
        else:
            pa = ps >= threshold
            confusion['tp' if active and pa else 'fn' if active else 'fp' if pa else 'tn'] += 1
            sqerr.append((ps-gs)**2)
        gp = calls(gt.get('tools')); pp = calls(pred.get('tools'))
        names = set(gt.get('tool_planning', [c['name'] for c in gp or []]))
        plan_valid = decision_valid and 'tools' in pred and pp is not None
        valid_plans += plan_valid
        predicted = {c['name'] for c in pp or []}
        if not plan_valid:
            p = r = f = 0.0
        elif not names and not predicted:
            p = r = f = 1.0
        else:
            overlap = len(names & predicted)
            p = overlap/len(predicted) if predicted else 0.0
            r = overlap/len(names) if names else 0.0
            f = 2*p*r/(p+r) if p+r else 0.0
        precision.append(p); recall.append(r); f1.append(f)
        usable = gp is not None and row.get('argument_reference_usable', True)
        if not usable:
            excluded_args += 1
        elif plan_valid:
            exact += canonical(pp) == canonical(gp)
            ordered_exact += canonical(pp, True) == canonical(gp, True)
            if gp and collections.Counter(c['name'] for c in pp) == collections.Counter(c['name'] for c in gp):
                conditional_args += 1
                correct_args += canonical(pp) == canonical(gp)
        if row.get('status') == 'ok':
            ok += 1
        if not decision_valid or not plan_valid or not usable:
            issues.append({'id': row['sample_id'], 'decision_valid': decision_valid,
                           'plan_valid': plan_valid, 'argument_reference_usable': usable})
    div = lambda x, d=n: x/d if d else None
    return {'cases': n, 'confusion': dict(confusion), 'decision_coverage': div(valid_decisions),
            'acc_p_all_cases': div(confusion['tp']+confusion['tn']),
            'md_valid_false_negative_over_all': div(confusion['fn']),
            'fd_valid_false_positive_over_all': div(confusion['fp']),
            'miss_or_invalid_positive_over_all': div(confusion['fn']+confusion['invalid_positive']),
            'rmse_valid_decisions_only': math.sqrt(sum(sqerr)/len(sqerr)) if sqerr else None,
            'rmse_denominator': len(sqerr), 'valid_plan_coverage': div(valid_plans),
            'tool_macro_precision': div(sum(precision)), 'tool_macro_recall': div(sum(recall)),
            'tool_macro_f1': div(sum(f1)), 'strict_plan_unordered_accuracy': div(exact, n-excluded_args),
            'strict_plan_ordered_accuracy': div(ordered_exact, n-excluded_args),
            'args_given_exact_tool_multiset': div(correct_args, conditional_args),
            'args_conditional_denominator': conditional_args, 'argument_reference_excluded': excluded_args,
            'execution_success_rate': div(ok), 'invalid_or_reference_issues': issues,
            'final_answer_correctness': 'requires independent manual review; not inferred from status',
            'policy': 'Invalid decisions/plans never count as correct abstention. Empty valid tool sets both empty score1. RMSE excludes invalid predictions with coverage reported. Strict args compare planned values structurally; no semantic/date equivalence inferred. Conditional args require exact nonempty tool-name multiset.'}

def repository_metrics(records, repo):
    """Execute the audited repository functions without importing unrelated training dependencies."""
    repo = Path(repo); paths = [repo/'src/utils.py', repo/'src/calculate_scores.py']
    names = {'calculate_set_metrics', 'initialize_level_metrics', 'safe_eval_tools',
             'assign_level_by_gt_tool_count', 'normalize_proactive_idx', 'threshold_idx_from_score', 'collect_metrics'}
    env = {'ast': ast, 'Dict': Dict, 'List': List, 'Tuple': Tuple, 'tqdm': lambda x: x}
    nodes = [node for path in paths for node in ast.parse(path.read_text()).body
             if isinstance(node, ast.FunctionDef) and node.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), '<audited repository metrics>', 'exec'), env)
    data = {}
    for row in records:
        ref = row['reference']
        data[row['sample_id']] = {'Proactive score': str(ref['proactive_score']), 'Tools': str(ref.get('tools', 'None')),
                                  'predictions': row.get('predictions', {})}
    with contextlib.redirect_stdout(io.StringIO()):
        _, _, lists, counts = env['collect_metrics'](data)
    n = len(records)
    pred = lists['pred_idx']; gt = lists['gt_idx']
    def legacy_score(x):
        try: return float(x)
        except (ValueError, TypeError): return 0.0
    mean = lambda xs: sum(xs)/len(xs) if xs else None
    return {'cases': n, 'acc_p': mean([p==g for p,g in zip(pred,gt)]),
            'md_over_all': sum(p=='false' and g=='true' for p,g in zip(pred,gt))/n if n else None,
            'fd_over_all': sum(p=='true' and g=='false' for p,g in zip(pred,gt))/n if n else None,
            'rmse_invalid_score_zero_imputed': math.sqrt(mean([(legacy_score(p)-legacy_score(g))**2 for p,g in zip(lists['pred_score'],lists['gt_score'])])) if n else None,
            'tool_macro_precision': mean(lists['P_tool']), 'tool_macro_recall': mean(lists['R_tool']),
            'tool_macro_f1': mean(lists['F1_tool']),
            'repository_argument_accuracy': 1-counts['arg_false']/counts['arg_counts'] if counts['arg_counts'] else 0,
            'argument_denominator': counts['arg_counts'],
            'source_sha256': {str(p.relative_to(repo)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
            'warning': 'Repository compatibility only. Missing score becomes false; None is a tool-name sentinel; argument metric checks execution error signals, not strict parameter values.'}
