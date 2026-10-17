# Seed TEST_ data for Documents UI testing; `python seed_docs_ui.py clean` removes it
import json
import os
import sys
import uuid
from datetime import datetime, timezone

import bcrypt
import requests
from dotenv import load_dotenv
from pymongo import MongoClient

sys.path.insert(0, "/app/backend/tests")
load_dotenv("/app/backend/.env")
load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]


def clean():
    rids = [r["id"] for r in db.re_residents.find({"id": {"$regex": "^TEST_UIDOC"}}, {"id": 1})]
    db.doc_library.delete_many({"title": {"$regex": "^TEST_"}})
    db.doc_requests.delete_many({"title": {"$regex": "^TEST_"}})
    db.re_portal_tokens.delete_many({"resident_id": {"$in": rids}})
    db.re_residents.delete_many({"id": {"$in": rids}})
    db.par_partners.delete_many({"id": {"$regex": "^TEST_UIDOC"}})
    db.re_residents.update_many({"program_agreement_source.kind": "documents"}, {"$unset": {"program_agreement_signed_at": "", "program_agreement_source": ""}})
    print("cleaned")


if __name__ == "__main__":
    if sys.argv[1:] == ["clean"]:
        clean()
        sys.exit()
    from test_docs_simple import make_pdf, make_docx
    now = datetime.now(timezone.utc).isoformat()
    rid, pid = f"TEST_UIDOC_{uuid.uuid4().hex[:8]}", f"TEST_UIDOC_{uuid.uuid4().hex[:8]}"
    db.re_residents.insert_one({"id": rid, "first_name": "TEST_UI", "last_name": "Docsres", "status": "active", "created_at": now})
    pem = f"test_uidoc_{uuid.uuid4().hex[:6]}@example.com"
    db.par_partners.insert_one({"id": pid, "first_name": "TEST_UI", "last_name": "Docpartner", "email": pem, "type": "volunteer_mentor", "status": "active",
                                "password_hash": bcrypt.hashpw(b"TestPass123!", bcrypt.gensalt()).decode(), "created_at": now, "history": []})
    sa = {"Authorization": "Bearer " + requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]}
    tok = requests.post(f"{API}/re/residents/{rid}/portal-token", headers=sa).json()["token"]
    ids = {}
    for t, a, k, req in [("TEST_UI_ResPack", "resident", "sign", True), ("TEST_UI_ResRead", "resident", "read", True), ("TEST_UI_Staff", "staff", "sign", True), ("TEST_UI_Partner", "partner", "sign", True)]:
        r = requests.post(f"{API}/docs/library", headers=sa, files={"file": ("f.pdf", make_pdf(t), "application/pdf")}, data={"title": t, "audience": a, "kind": k, "required": str(req).lower()})
        ids[t] = r.json()["id"]
    ptok = requests.post(f"{API}/par/auth/login", json={"email": pem, "password": "TestPass123!"}).json()["token"]
    out = {"rid": rid, "pid": pid, "pemail": pem, "tok": tok, "ptok": ptok, "sa_token": sa["Authorization"][7:], "ids": ids}
    json.dump(out, open("/tmp/docs_seed.json", "w"))
    print(json.dumps(out))
