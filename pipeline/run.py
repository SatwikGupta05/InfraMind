import argparse
import importlib
import json
import os
import time

import yaml
from dotenv import load_dotenv

from pipeline import profile as profiler

def main():
    load_dotenv()
    p = argparse.ArgumentParser()
    p.add_argument("--run-id", required=True)
    p.add_argument("--source", default="pipeline/data/source.csv")
    a = p.parse_args()

    base = os.path.join("runs", a.run_id)
    logs = os.path.join(base, "logs")
    os.makedirs(logs, exist_ok=True)

    stages = yaml.safe_load(open("pipeline/pipeline.yaml"))["stages"]
    ctx = {"run_id": a.run_id}
    metrics = {"run_id": a.run_id, "stages": []}
    failed = False

    for s in stages:
        name = s["name"]
        entry = {"stage": name}
        if failed:
            entry["status"] = "skipped"
            metrics["stages"].append(entry)
            continue

        mod = importlib.import_module(f"pipeline.{name}")
        start = time.time()
        with open(os.path.join(logs, f"{name}.log"), "w") as log:
            log.write(f"INFO start {name}\n")
            try:
                m = mod.run(a.source, ctx)
                entry.update(status="success", **m)
                log.write(f"INFO ok {json.dumps(m)}\n")
            except Exception as e:
                entry.update(status="failed", error=str(e))
                log.write(f"ERROR {type(e).__name__}: {e}\n")
                failed = True
        entry["duration_s"] = round(time.time() - start, 3)
        metrics["stages"].append(entry)

    with open(os.path.join(base, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)
    if "rows" in ctx:
        with open(os.path.join(base, "profile.json"), "w") as f:
            json.dump(profiler.build(ctx["rows"]), f, indent=2)

    status = "FAILED" if failed else "OK"
    print(f"{a.run_id}: {status}")

if __name__ == "__main__":
    main()
