import csv

def run(source, ctx):
    with open(source, newline="") as f:
        rows = list(csv.DictReader(f))
    ctx["rows"] = rows
    ctx["columns"] = list(rows[0].keys()) if rows else []
    return {"row_count": len(rows)}
