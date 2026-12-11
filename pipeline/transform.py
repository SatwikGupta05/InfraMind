import os
import time

TIMEOUT_S = float(os.environ.get("TRANSFORM_TIMEOUT_S", "2"))

def run(source, ctx):
    start = time.time()
    if os.environ.get("SLOW_TRANSFORM"):
        time.sleep(3)  # planted failure: slow transform

    out = []
    for r in ctx["rows"]:
        total = round(int(r["qty"]) * float(r["price"]), 2)
        out.append({**r, "total": total})
    ctx["out"] = out

    elapsed = time.time() - start
    if elapsed > TIMEOUT_S:
        raise TimeoutError(f"transform took {elapsed:.1f}s, limit {TIMEOUT_S}s")
    return {"row_count": len(out)}
