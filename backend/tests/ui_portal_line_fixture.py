# UI fixture for portal per-line fix buttons: `python ui_portal_line_fixture.py make` / `restore`
import copy, json, os, sys
from pymongo import MongoClient
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID, FID, BAK = open("/tmp/rid").read().strip(), "TEST_ui_portal_fixture", "/tmp/ui_portal_bak.json"
if sys.argv[1] == "make":
    src = db.fin_portal_reports.find_one({"id": RID}, {"_id": 0})
    for x in src["invoices"]:
        a = db.fin_invoices.find_one({"invoice_number": x["invoice_number"], "flow": "receivable", "archived": {"$ne": True}}, {"_id": 0})
        if a and len(x["lines"]) >= 2 and db.fin_invoice_lines.count_documents({"invoice_id": a["id"]}) == len(x["lines"]):
            break
    json.dump({"inv": a, "lines": list(db.fin_invoice_lines.find({"invoice_id": a["id"]}, {"_id": 0}))}, open(BAK, "w"), default=str)
    fx = copy.deepcopy(src) | {"id": FID, "filename": "TEST_fixture.pdf", "created_at": "2099-01-01T00:00:00+00:00", "resolutions": {}, "log": []}
    fx["header"] = {**fx["header"], "range_end": "2000-01-01"}
    fi = next(v for v in fx["invoices"] if v["invoice_number"] == x["invoice_number"])
    fi["lines"].pop()
    fi["lines"][0]["billed"] += 11.11
    fi["lines"].append({**fi["lines"][0], "resident": "TEST_Fake Resident", "billed": 42.0})
    db.fin_portal_reports.insert_one(fx)
    print(x["invoice_number"])
else:
    b = json.load(open(BAK))
    iid = b["inv"]["id"]
    db.fin_invoice_lines.delete_many({"invoice_id": iid})
    if b["lines"]:
        db.fin_invoice_lines.insert_many(b["lines"])
    db.fin_invoices.replace_one({"id": iid}, b["inv"])
    db.sys_deletion_log.delete_many({"via": "employer_invoice_report", "items.invoice_id": iid})
    db.fin_portal_reports.delete_one({"id": FID})
    print("restored", iid)
