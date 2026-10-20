# Helper: list recent labor invoices (status) and render latest PDF page 1 to PNG
import os, requests, pypdfium2 as pdfium
API = os.environ["REACT_APP_BACKEND_URL"].rstrip("/") + "/api"
tok = requests.post(f"{API}/auth/login", json={"email": "qa.sa@theexchangealliance.org", "password": "QaSuper2026!x"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
from pymongo import MongoClient
from dotenv import dotenv_values
e = dotenv_values("/app/backend/.env")
db = MongoClient(e["MONGO_URL"])[e["DB_NAME"]]
coll = [c for c in db.list_collection_names() if "invoice" in c and "line" not in c]
print(coll)
for c in coll:
    for x in db[c].find({"kind": "resident_labor"}, {"_id": 0, "id": 1, "invoice_number": 1, "status": 1, "created_at": 1}).sort("created_at", -1).limit(6):
        print(c, x)
last = db[coll[0]].find_one({"kind": "resident_labor"}, sort=[("created_at", -1)])
p = requests.get(f"{API}/fin/invoices/{last['id']}/document", headers=H)
open("/tmp/li.pdf", "wb").write(p.content)
doc = pdfium.PdfDocument("/tmp/li.pdf")
for i in range(len(doc)):
    doc[i].render(scale=1.5).to_pil().save(f"/tmp/li_p{i+1}.png")
print("vendor", db["fin_vendors"].find_one({"id": "ef7a3519-0916-496c-a8f2-35897b324b44"}, {"_id": 0, "bill_rate": 1, "tax_id": 1}) if "fin_vendors" in db.list_collection_names() else "?")
