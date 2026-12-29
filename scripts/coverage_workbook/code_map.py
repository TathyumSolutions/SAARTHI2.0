"""Make code_map.json: for each test, the app code it runs - the files and
functions it executes that most other tests do not. This fills the "Code
tested" column of the workbook, so a case can be traced to the code.

    python -m pytest tests --cov=app --cov-context=test --cov-report=
    python scripts/coverage_workbook/code_map.py          # reads .coverage

Shared start-up code (run by a large share of all tests: app factory,
models, config) is left out, so what remains is what the test is about.
"""
from __future__ import annotations

import ast
import json
import sqlite3
import sys
from collections import Counter, defaultdict
from pathlib import Path

from coverage.numbits import numbits_to_nums

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = HERE / "code_map.json"
SHARED = 0.25          # a file run by more than this share of tests is start-up code
MAX_FILES, MAX_FUNCS = 3, 4


def _functions(path: Path) -> dict[int, str]:
    """{line: innermost function or Class.method name} for one file."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, UnicodeDecodeError):
        return {}
    where: dict[int, str] = {}

    def walk(node, prefix=""):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                if not isinstance(child, ast.ClassDef):
                    for ln in range(child.lineno, (child.end_lineno or child.lineno) + 1):
                        where[ln] = name
                walk(child, name + ".")
            else:
                walk(child, prefix)
    walk(tree)
    return where


def main(db_path: str = str(ROOT / ".coverage")) -> int:
    con = sqlite3.connect(db_path)
    files = {i: Path(p) for i, p in con.execute("select id, path from file")}
    contexts = {i: c for i, c in con.execute("select id, context from context")}
    per_test: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    for file_id, ctx_id, bits in con.execute("select file_id, context_id, numbits from line_bits"):
        ctx = contexts.get(ctx_id) or ""
        if "::" not in ctx:
            continue
        test = ctx.rsplit("|", 1)[0].split("[", 1)[0]         # parametrised variants together
        per_test[test][file_id].update(numbits_to_nums(bits))
    if not per_test:
        sys.exit("No per-test data in .coverage: run pytest with --cov=app --cov-context=test")

    spread = Counter(f for hits in per_test.values() for f in hits)
    limit = SHARED * len(per_test)
    funcs_cache: dict[int, dict[int, str]] = {}
    out = {}
    for test, hits in sorted(per_test.items()):
        ranked = sorted((f for f in hits if spread[f] <= limit), key=lambda f: (spread[f], -len(hits[f])))
        parts = []
        for f in ranked[:MAX_FILES]:
            if f not in funcs_cache:
                funcs_cache[f] = _functions(files[f])
            names = Counter(funcs_cache[f].get(ln) for ln in hits[f])
            names.pop(None, None)
            top = [n for n, _ in names.most_common(MAX_FUNCS)]
            rel = files[f].resolve().relative_to(ROOT).as_posix() if files[f].is_absolute() else files[f].as_posix()
            parts.append(rel + (": " + ", ".join(top) if top else ""))
        out[test] = parts
    OUT.write_text(json.dumps(out, indent=1, sort_keys=True), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)} for {len(out)} tests")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
