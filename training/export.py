"""Export the selected canonical LoRA checkpoint to a Runner-compatible text model."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
BASE_REV = "a09a35458c702b33eeacc393d103063234e8bc28"
LLAMA_REV = "f477f795cb071baf5b8af6488378366a72034ac4"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--llama", type=Path, required=True, help="Pinned llama.cpp checkout with build/bin/llama-quantize")
    parser.add_argument("--output", type=Path, default=ROOT / "exports/canonical-q4")
    args = parser.parse_args()
    llama = args.llama.resolve()
    assert subprocess.check_output(["git", "-C", llama, "rev-parse", "HEAD"], text=True).strip() == LLAMA_REV
    train = json.loads((ROOT / "control/refinement-canonical-v2.json").read_text())
    assert train["status"] == "completed" and train["adapter_changed"]
    checkpoint = (ROOT / train["best_model_checkpoint"]).resolve()
    assert checkpoint.is_relative_to(ROOT / "runs/refinement-canonical-v2")
    model_dir = ROOT / "models/Qwen2.5-7B-Instruct"
    hashes = json.loads((ROOT / "training/base-hashes.json").read_text())
    assert hashes["revision"] == BASE_REV
    for item in hashes["files"]:
        file = model_dir / item["name"]
        if item["sha256"]:
            matches = digest(file) == item["sha256"]
        else:
            blob = file.read_bytes()
            matches = hashlib.sha1(f"blob {len(blob)}".encode() + bytes(1) + blob).hexdigest() == item["git_blob_sha1"]
        if not matches:
            raise ValueError(f"Base model file differs from pinned revision: {file.name}")
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    from merge_proof import merge_with_proof
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as work:
        work = Path(work)
        merged, bundle = work / "merged", work / "bundle"
        bundle.mkdir()
        base = AutoModelForCausalLM.from_pretrained(model_dir, torch_dtype=torch.bfloat16, local_files_only=True, device_map={"": "cpu"}, low_cpu_mem_usage=True, attn_implementation="sdpa")
        model, proof = merge_with_proof(PeftModel.from_pretrained(base, checkpoint, autocast_adapter_dtype=True, device_map={"": "cpu"}, low_cpu_mem_usage=False))
        model.save_pretrained(merged, safe_serialization=True, max_shard_size="2GB")
        tokenizer = AutoTokenizer.from_pretrained(model_dir, local_files_only=True)
        tokenizer.save_pretrained(merged)
        if not (merged / "chat_template.jinja").exists():
            (merged / "chat_template.jinja").write_text(tokenizer.chat_template)
        bf16, weight = work / "model-BF16.gguf", bundle / "model-Q4_0.gguf"
        subprocess.run([sys.executable, llama / "convert_hf_to_gguf.py", merged, "--outfile", bf16, "--outtype", "bf16"], check=True)
        subprocess.run([llama / "build/bin/llama-quantize", "--pure", bf16, weight, "Q4_0", "4"], check=True)
        for name in ["config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "chat_template.jinja",
                     "generation_config.json", "added_tokens.json", "merges.txt", "vocab.json"]:
            if (merged / name).is_file():
                shutil.copy2(merged / name, bundle / name)
        restored = AutoTokenizer.from_pretrained(bundle, local_files_only=True)
        probe = [{"role": "user", "content": "What time is it?"}]
        assert tokenizer.apply_chat_template(probe) == restored.apply_chat_template(probe)
        manifest = dict(status="completed", base_repo="Qwen/Qwen2.5-7B-Instruct", base_revision=BASE_REV,
                        variant="canonical", planner_protocol="canonical-sft-v1", quantization="pure Q4_0",
                        source_commit=LLAMA_REV, adapter_sha256=digest(checkpoint / "adapter_model.safetensors"),
                        merge_proof=proof, files_sha256={p.name: digest(p) for p in bundle.iterdir()})
        (bundle / "export-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        bundle.rename(output)
    print(output)


if __name__ == "__main__":
    main()
