def build(rows):
    if not rows:
        return {"row_count": 0}
    cols = list(rows[0].keys())
    return {
        "row_count": len(rows),
        "columns": {
            c: {
                "null_count": sum(1 for r in rows if not (r.get(c) or "").strip()),
                "distinct": len({r.get(c) for r in rows}),
            }
            for c in cols
        },
    }
