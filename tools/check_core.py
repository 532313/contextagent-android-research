"""Exercise the same Python verification functions used by the on-device runner."""
import os
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
os.chdir(root)
sys.path.insert(0, str(root / "src"))
from mobile import test_alignment, test_evaluation, test_mobile, test_optimization, test_perception_cache, test_sft_protocol

for check in (test_mobile.verify, test_mobile.verify_agent_backend, test_mobile.verify_scalar_tool_binding,
              test_optimization.verify_optimization, test_alignment.verify, test_sft_protocol.verify,
              test_evaluation.verify, test_evaluation.verify_tool_section, test_perception_cache.verify):
    check()
    print(f"PASS {check.__module__}.{check.__name__}")
