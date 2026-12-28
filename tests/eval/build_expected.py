"""Build the expected answers for the question-bank evaluation.

Runs every reference query in tests/eval/catalogue/*.yaml against the seeded
demo databases and writes tests/eval/expected/<catalogue>.json. The demo data
uses a fixed random seed, so the files only change when a generator or a
reference query changes - commit them with the catalogue.

    python -m tests.eval.build_expected --db-url postgresql://user:pass@localhost:5432/postgres
    python -m tests.eval.build_expected --only LEN-S1,LEN-M2 --show

--db-url points at any database on the server; each catalogue names its own
database (lending_demo_db, manufacturing_demo_db), which replaces the path.
"""
from __future__ import annotations

import argparse
import datetime as dt
import decimal
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse, urlunparse

from tests.eval.catalogue_io import CATALOGUE_DIR, EXPECTED_DIR, load_catalogues, reference_sql

MAX_ROWS = 5000  # rows kept per reference; more than any question needs


def _json_value(v):
    if isinstance(v, decimal.Decimal):
        return int(v) if v == v.to_integral_value() and abs(v) < 10**15 and v.as_tuple().exponent >= 0 else float(v)
    if isinstance(v, (dt.date, dt.datetime)):
        return v.isoformat()
    return v


def _db_url(base: str, database: str) -> str:
    p = urlparse(base)
    return urlunparse(p._replace(path="/" + database))


def run_reference(conn, sql: str, params: dict) -> dict:
    with conn.cursor() as cur:
        t0 = time.time()
        cur.execute(sql, params)
        cols = [d[0] for d in cur.description]
        rows = cur.fetchmany(MAX_ROWS + 1)
        took = time.time() - t0
    truncated = len(rows) > MAX_ROWS
    rows = rows[:MAX_ROWS]
    return {
        "columns": cols,
        "rows": [[_json_value(v) for v in r] for r in rows],
        "row_count": len(rows),
        "truncated": truncated,
        "seconds": round(took, 2),
    }


def fingerprint(conn) -> dict:
    """Row counts of every table, so a run can tell if the data differs."""
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' ORDER BY 1")
        tables = [r[0] for r in cur.fetchall()]
        out = {}
        for t in tables:
            cur.execute(f'SELECT COUNT(*) FROM "{t}"')
            out[t] = cur.fetchone()[0]
    return out


def main(argv=None) -> int:
    import psycopg2

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db-url", default=os.getenv("EVAL_DB_URL", "postgresql://postgres:postgres@localhost:5432/postgres"))
    ap.add_argument("--only", help="comma-separated question ids")
    ap.add_argument("--show", action="store_true", help="print the first rows of each result")
    args = ap.parse_args(argv)
    only = set(args.only.split(",")) if args.only else None

    EXPECTED_DIR.mkdir(parents=True, exist_ok=True)
    failures = 0
    for name, cat in load_catalogues().items():
        qs = [q for q in cat["questions"] if not only or q["id"] in only]
        if not qs or not any(q.get("reference") for q in qs):
            continue
        conn = psycopg2.connect(_db_url(args.db_url, cat["database"]))
        conn.set_session(readonly=True, autocommit=True)
        out_path = EXPECTED_DIR / f"{name}.json"
        existing = json.loads(out_path.read_text(encoding="utf-8")) if out_path.exists() and only else {}
        result = {
            "catalogue": f"tests/eval/catalogue/{name}.yaml",
            "database": cat["database"],
            "built_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"),
            "fingerprint": fingerprint(conn),
            "questions": existing.get("questions", {}),
        }
        for q in qs:
            refs = {}
            for ref in q.get("reference") or []:
                params = {**cat.get("params", {}), **(q.get("params") or {})}
                try:
                    refs[ref["name"]] = run_reference(conn, reference_sql(ref), params)
                except Exception as e:  # report every broken query, not just the first
                    failures += 1
                    print(f"  FAIL {q['id']}.{ref['name']}: {e}".rstrip(), file=sys.stderr)
                    continue
                r = refs[ref["name"]]
                print(f"  {q['id']}.{ref['name']}: {r['row_count']} rows in {r['seconds']}s")
                if args.show:
                    print("     ", r["columns"])
                    for row in r["rows"][:8]:
                        print("     ", row)
            if refs:
                result["questions"][q["id"]] = refs
        conn.close()
        out_path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"wrote {out_path.relative_to(CATALOGUE_DIR.parent.parent.parent)}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
