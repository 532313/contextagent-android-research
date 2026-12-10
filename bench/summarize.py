"""Recompute report timing tables from the published measurements, using stdlib."""
import csv
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
for workload, unit, scale in [("text", "ttft_ms", 1000), ("vision", "ttft_us", 1000000)]:
    with (ROOT / workload / "requests.csv").open() as source:
        rows = list(csv.DictReader(source))
    assert len(rows) == 36
    print(workload, "backend", "TTFT (s)", "decode (tokens/s)")
    for device in ["cpu", "gpu", "npu"]:
        cells = {}
        for row in rows:
            if row["device"] == device:
                cells.setdefault(row["cell"], []).append(row)
        assert len(cells) == 3
        timings, rates = [], []
        for cell in cells.values():
            assert [int(r["index"]) for r in cell] == [0, 1, 2, 3]
            warm = [r for r in cell if r["kind"] == "warm"]
            assert len(warm) == 3 and int(cell[0]["index"]) == 0 and cell[0] not in warm
            timings.append(median(float(r[unit]) for r in warm) / scale)
            rates.append(median(float(r["decode_tps"]) for r in warm))
        print(f"{workload} {device:3} {median(timings):7.2f} {median(rates):7.2f}")

with (ROOT / "cache/pairs.csv").open() as source:
    pairs = list(csv.DictReader(source))
assert len(pairs) == 3
prime, eager, hit = (sum(float(row[key]) for row in pairs)
                     for key in ["prime_s", "eager_followup_s", "cachehit_followup_s"])
print(f"Follow-ups: {eager:.2f} -> {hit:.2f} s ({1-hit/eager:.1%} reduction)")
print(f"Two-turn reconstruction: {prime+eager:.2f} -> {prime+hit:.2f} s ({1-(prime+hit)/(prime+eager):.1%} reduction)")
