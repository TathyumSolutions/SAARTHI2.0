"""
Gives one Saarthi account every source the question bank needs, through
Saarthi's own API: the step "Give one Saarthi account all three source
types" of tests/eval/README.md, without clicking through the UI.

    python -m tests.eval.setup_saarthi --base-url http://localhost:5000 \
        --email you@company.com --db-url postgresql://USER:PASS@HOST:5432/postgres

The password is read from EVAL_PASSWORD (or --password). The account must
exist and be able to sign in. Run it again at any time: a source that is
already there (same name) is left alone, only processed again with
--reprocess.

It adds:
- the two demo databases (lending_demo_db, manufacturing_demo_db), processed
- the agent commission and vendor rating spreadsheets
- the NPA provisioning and vendor management policy documents, processed
- the World Bank lending-rate and OSRM route APIs, processed

Processing a database or document asks the AI model and needs its key.
"""
import argparse
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

ROOT = Path(__file__).resolve().parents[2]

DATABASES = [
    ("Lending demo", "lending_demo_db",
     "NBFC lending book: loans, borrowers, branches, agents, repayments and NPA classification."),
    ("Manufacturing demo", "manufacturing_demo_db",
     "Manufacturing operations: suppliers, purchase orders, plants, machines, production and quality."),
]
SPREADSHEETS = [
    ("Agent commission slabs", ROOT / "demo_lending/output/excel/03_agent_commission_slabs.xlsx"),
    ("Vendor rating card", ROOT / "demo_manufacturing/output/excel/03_vendor_rating_card.xlsx"),
]
DOCUMENTS = [
    ROOT / "demo_lending/output/guidelines/npa_provisioning_norms.docx",
    ROOT / "demo_manufacturing/output/guidelines/vendor_management_policy.docx",
]
APIS = [
    {"integrationName": "world_bank_lending_rate", "baseUrl": "https://api.worldbank.org",
     "endpoint": "/v2/country/IN/indicator/FR.INR.LEND?format=json&per_page=10", "method": "GET",
     "authType": "No Auth", "apiToken": "",
     "apiDescription": "World Bank: India's lending interest rate (%), one value per year (indicator FR.INR.LEND)."},
    {"integrationName": "osrm_driving_route", "baseUrl": "https://router.project-osrm.org",
     # Saarthi sends the model's arguments as query parameters, not path
     # parts, so the route is fixed to the bank's Pune -> Mumbai sample.
     "endpoint": "/route/v1/driving/73.8567,18.5204;72.8777,19.0760?overview=false", "method": "GET",
     "authType": "No Auth", "apiToken": "",
     "apiDescription": "OSRM: driving distance (metres) and duration (seconds) from Pune (18.5204, 73.8567) "
                       "to Mumbai (19.0760, 72.8777)."},
]


class Saarthi:
    def __init__(self, base_url):
        self.base = base_url.rstrip("/")
        self.http = requests.Session()

    def call(self, method, path, timeout=900, **kw):
        r = self.http.request(method, self.base + path, timeout=timeout, **kw)
        try:
            body = r.json()
        except ValueError:
            body = {"raw": r.text[:300]}
        return r.status_code, body

    def login(self, email, password):
        code, body = self.call("POST", "/api/auth/login", json={"email": email, "password": password})
        if code != 200 or not body.get("access_token"):
            sys.exit(f"Could not sign in as {email}: HTTP {code} {body.get('message')}")
        self.http.headers["Authorization"] = "Bearer " + body["access_token"]


def report(what, code, body):
    ok = 200 <= code < 300
    print(f"  {'OK  ' if ok else 'FAIL'} {what}: HTTP {code} {body.get('message') or body.get('error') or ''}".rstrip())
    return ok


def setup(s, db_url, reprocess=False):
    u = urlparse(db_url)
    all_ok = True

    print("Databases")
    _, listed = s.call("GET", "/api/databases/")
    existing = {d["name"]: d for d in listed.get("databases", [])}
    for name, database, description in DATABASES:
        conn = existing.get(name)
        if conn is None:
            code, body = s.call("POST", "/api/databases/", json={
                "name": name, "type": "PostgreSQL", "host": u.hostname, "port": u.port or 5432,
                "database": database, "username": u.username, "password": u.password or "",
                "description": description})
            all_ok &= report(f"add {name}", code, body)
            conn = body.get("database") or {}
        if conn.get("id") and (reprocess or conn.get("status") != "processed"):
            code, body = s.call("POST", f"/api/databases/{conn['id']}/process")
            all_ok &= report(f"process {name}", code, body)

    print("Spreadsheets")
    for name, path in SPREADSHEETS:
        if any(n.startswith(name) for n in existing):
            print(f"  OK   {name}: already there")
            continue
        with open(path, "rb") as f:
            code, body = s.call("POST", "/api/databases/excel", data={"name": name},
                                files={"file": (path.name, f)})
        all_ok &= report(f"upload {path.name}", code, body)
        for conn in body.get("databases") or ([body["database"]] if body.get("database") else []):
            code, body2 = s.call("POST", f"/api/databases/{conn['id']}/process")
            all_ok &= report(f"process {conn.get('name')}", code, body2)

    print("Documents")
    _, files = s.call("GET", "/api/datasources/")
    have = {str(d.get("name") or d.get("file_name")): d for d in files.get("datasources", [])}
    for path in DOCUMENTS:
        doc = have.get(path.name)
        if doc is None:
            with open(path, "rb") as f:
                code, body = s.call("POST", "/api/upload/unstructured", data={"file_type": "documents"},
                                    files=[("files", (path.name, f))])
            all_ok &= report(f"upload {path.name}", code, body)
            doc = (body.get("files") or [{}])[0]
        code_ = doc.get("document_code")
        if code_ and (reprocess or doc.get("status") not in ("processed", "Processed")):
            code, body = s.call("POST", f"/api/datasources/unstructured/{code_}/process")
            all_ok &= report(f"process {path.name}", code, body)

    print("APIs")
    for api in APIS:
        code, body = s.call("POST", "/api_connectors/save_tool", json=api)
        all_ok &= report(f"save {api['integrationName']}", code, body)
        code, body = s.call("POST", f"/api_connectors/tools/{api['integrationName']}/process")
        all_ok &= report(f"process {api['integrationName']}", code, body)
    return all_ok


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base-url", default=os.getenv("EVAL_BASE_URL", "http://localhost:5000"))
    ap.add_argument("--email", default=os.getenv("EVAL_EMAIL"))
    ap.add_argument("--password", default=os.getenv("EVAL_PASSWORD"))
    ap.add_argument("--db-url", default=os.getenv("EVAL_DB_URL"),
                    help="PostgreSQL server holding the demo databases, as Saarthi should reach it")
    ap.add_argument("--reprocess", action="store_true", help="process sources that are already there again")
    args = ap.parse_args(argv)
    if not (args.email and args.password and args.db_url):
        ap.error("--email, --password (or EVAL_PASSWORD) and --db-url (or EVAL_DB_URL) are required")
    s = Saarthi(args.base_url)
    s.login(args.email, args.password)
    started = time.time()
    ok = setup(s, args.db_url, reprocess=args.reprocess)
    print(f"{'Done' if ok else 'Done, with failures above'} in {time.time() - started:.0f} s")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
