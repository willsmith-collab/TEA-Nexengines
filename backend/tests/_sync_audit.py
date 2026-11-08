import sys, os
sys.path.insert(0, "/app/backend/tests")
from test_invoice_pc_sync_iter330 import _mongo
db = _mongo()
invs = {i["id"]: i for i in db.fin_invoices.find({}, {"_id": 0, "id": 1, "invoice_number": 1, "period_start": 1, "period_end": 1, "flow": 1, "status": 1, "voided": 1})}
num = {i["invoice_number"]: i["id"] for i in invs.values() if i.get("invoice_number")}
pcs = {p["id"]: p for p in db.fin_paychecks.find({"status": {"$ne": "voided"}}, {"_id": 0, "history": 0})}
act = set(db.re_residents.distinct("id", {"status": {"$in": ["active", "ACTIVE", "Active"]}}))
names = {r["id"]: r.get("name") or f'{r.get("first_name","")} {r.get("last_name","")}' for r in db.re_residents.find({}, {"_id": 0, "id": 1, "name": 1, "first_name": 1, "last_name": 1})}
mis, dup = [], []
lines = list(db.fin_invoice_lines.find({"paycheck_id": {"$nin": [None, ""]}}, {"_id": 0}))
claim = {}
for p in pcs.values():
    n = (p.get("source_info") or {}).get("invoice_short_id")
    if n and n in num and not p.get("archived"):
        claim.setdefault((p["resident_id"], num[n]), []).append(p)
for ln in lines:
    p = pcs.get(ln["paycheck_id"])
    if not p:
        continue
    n = (p.get("source_info") or {}).get("invoice_short_id")
    if n and n in num and num[n] != ln["invoice_id"]:
        mis.append((names.get(ln["resident_id"]), invs[ln["invoice_id"]]["invoice_number"], "-> pc names", n, p["id"][:8], ln.get("paycheck_linked_by"), ln["resident_id"] in act))
for p in pcs.values():
    if p.get("auto_logged_by_sync"):
        others = [q for q in claim.get((p["resident_id"], p["invoice_id"]), []) if q["id"] != p["id"]]
        if others:
            dup.append((names.get(p["resident_id"]), invs[p["invoice_id"]]["invoice_number"], p["gross_amount"], "also claimed by", [(q["id"][:8], q["gross_amount"]) for q in others], p["resident_id"] in act))
print("MISLINKED lines (linked pc names another invoice):", len(mis))
for m in mis: print(" ", m)
print("AUTO-LOGGED duplicates (another live pc names same invoice):", len(dup))
for d in dup: print(" ", d)
