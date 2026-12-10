"""Materialize only the fixed upstream Git blobs consumed by the app and trainer."""
import argparse
import subprocess
from pathlib import Path

REVISION = "f4674bf2a1385ce829c6a7f2ea9c53871dd1a8ce"
ROOT = Path(__file__).resolve().parents[1]


def prepare(checkout):
    mapping = {}
    for folder, names in {
        "data/cab": ["cab_train.json", "cab_test.json", "cab_train_sft.json"],
        "data/tools": ["last_song.json", "meetings_db.json", "outbox.json", "test_fitbit.csv", "test_img.png"],
    }.items():
        for name in names:
            mapping[f"{folder}/{name}"] = f"{folder}/{name}"
    for name in ["1.jpg", "2.jpg", "3.jpg"]:
        mapping[f"data/vision_examples/{name}"] = f"LLaMA-Factory/data/mllm_demo_data/{name}"
    mapping["data/vision_examples/logo.png"] = "LLaMA-Factory/assets/logo.png"
    for name in (ROOT / "tools/upstream-files.txt").read_text().splitlines():
        mapping[name] = name
    for dest, source in mapping.items():
        blob = subprocess.check_output(["git", "-C", checkout, "show", f"{REVISION}:{source}"])
        target = ROOT / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(blob)
    from mobile_fixtures import build
    build(ROOT)
    print(f"Prepared {len(mapping)} public assets from {REVISION}.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    prepare(parser.parse_args().checkout)
