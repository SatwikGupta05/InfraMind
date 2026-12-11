import os

import psycopg2

def run(source, ctx):
    pw = os.environ.get("LOAD_PASSWORD") or os.environ["POSTGRES_PASSWORD"]
    conn = psycopg2.connect(
        host="127.0.0.1", port=5432, dbname="inframind", user="infra", password=pw
    )
    rows = ctx["out"]
    with conn:
        with conn.cursor() as cur:
            cur.execute(
                """CREATE TABLE IF NOT EXISTS orders_loaded (
                       order_id text, customer_id text, product text,
                       qty int, price numeric, total numeric, run_id text)"""
            )
            cur.execute("DELETE FROM orders_loaded WHERE run_id = %s", (ctx["run_id"],))
            for r in rows:
                cur.execute(
                    "INSERT INTO orders_loaded VALUES (%s,%s,%s,%s,%s,%s,%s)",
                    (r["order_id"], r["customer_id"], r["product"],
                     int(r["qty"]), float(r["price"]), r["total"], ctx["run_id"]),
                )
    conn.close()
    return {"row_count": len(rows)}
