REQUIRED = ["order_id", "customer_id", "product", "qty", "price"]
MAX_NULL_RATE = 0.05

def run(source, ctx):
    missing = [c for c in REQUIRED if c not in ctx["columns"]]
    if missing:
        raise ValueError(f"schema mismatch: missing columns {missing}")

    rows = ctx["rows"]
    nulls = sum(1 for r in rows if not r["customer_id"].strip())
    null_rate = nulls / len(rows) if rows else 1.0
    if null_rate > MAX_NULL_RATE:
        raise ValueError(f"null_rate customer_id={null_rate:.3f} exceeds {MAX_NULL_RATE}")
    return {"null_rate_customer_id": round(null_rate, 4)}
