"""Enable loss-only evaluation for the audited Liger0.5.10 qwen2 forward.

The upstream training branch already implements the full masked fused CE. Its
eval branch materializes vocabulary logits even for loss-only validation. Change
only that branch guard on this model instance; leave child eval/dropout states,
all labels, and no-label generation unchanged. Never edit the installed package.
"""
import ast
import __future__
import hashlib
import inspect
from pathlib import Path
import types

UPSTREAM_SHA256='0331cdd8ab74b8f7cfa00f10f1949dd4426bae0a61888c47a211a1c40a65bbbc'

def bind_fused_eval(model):
    base=model.get_base_model() if hasattr(model,'get_base_model') else model
    assert base.config.model_type=='qwen2'
    original=base.forward
    source=inspect.getsource(original)
    assert hashlib.sha256(source.encode()).hexdigest()==UPSTREAM_SHA256,'Unreviewed Liger forward version'
    tree=ast.parse(source)
    expected=ast.dump(ast.parse('self.training and (labels is not None or shift_labels is not None)',mode='eval').body)
    matches=[node for node in ast.walk(tree) if isinstance(node,ast.If) and ast.dump(node.test)==expected]
    assert len(matches)==1,'Expected exactly one audited loss branch'
    matches[0].test=matches[0].test.values[1]
    namespace=dict(inspect.unwrap(original.__func__).__globals__)
    exec(compile(ast.fix_missing_locations(tree),'<contextagent:liger-fused-eval>','exec',flags=__future__.annotations.compiler_flag),namespace)
    base.forward=types.MethodType(namespace['lce_forward'],base)
    return dict(upstream_forward_sha256=UPSTREAM_SHA256,
                adapter_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                policy='Full masked fused CE for label-bearing eval; no-label logits and all train/eval module flags preserved')
