import json, sys
from bson import json_util
L = lambda n: json_util.loads(open(f"/tmp/live/{n}.json").read())
res = L("re_residents")
first, last = (sys.argv[1:3] + ["", ""])[:2]
r = next(x for x in res if (x.get("first_name") or "").lower() == first.lower() and (x.get("last_name") or "").lower().startswith(last.lower()))
rid = r["id"]
print("RES", rid, r.get("status"))
print("PIN", [p for p in L("fin_pay_source_pins") if p.get("resident_id") == rid])
invs = {i["id"]: i for i in L("fin_invoices")}
print("\nPAYCHECKS")
for p in sorted([p for p in L("fin_paychecks") if p.get("resident_id") == rid], key=lambda p: p.get("pay_period_end") or ""):
    print(p["id"][:8], p.get("status"), p.get("gross_amount"), "ppe", p.get("pay_period_end"), "inv", (invs.get(p.get("invoice_id")) or {}).get("invoice_number"), "vs", p.get("vendor_status"),
          "split", p.get("split"), "legacy", bool(p.get("legacy")), "by", (p.get("submitted_by") or {}).get("name") if isinstance(p.get("submitted_by"), dict) else p.get("submitted_by"), p.get("created_at", "")[:16], "wf", (p.get("waterfall") or {}).get("breaks"))
print("\nLINES")
for l in L("fin_invoice_lines"):
    if l.get("resident_id") == rid:
        i = invs.get(l["invoice_id"]) or {}
        print(l["id"][:8], i.get("invoice_number"), i.get("status"), i.get("period_start"), i.get("period_end"), "pay", l.get("line_pay"), "pc", (l.get("paycheck_id") or "")[:8], "paid", i.get("paid_amount"), i.get("total_amount"))
print("\nFIXES")
for f in L("fin_dues_week_fixes"):
    if f.get("resident_id") == rid:
        print(json.dumps({k: v for k, v in f.items() if k not in ("before", "after", "_id")}, default=str)[:900])
print("\nTXNS (non legacy cm slices)")
for t in sorted([t for t in L("fin_transactions") if t.get("resident_id") == rid and t.get("reference_type") != "legacy:cm_allocation"], key=lambda t: t["created_at"]):
    print(t["created_at"][:16], t["id"][:8], t["bucket"], t["direction"], t["amount"], t.get("type"), t.get("reference_type"), (t.get("reference_id") or "")[:20], "void_of" if t.get("void_of") else "", "VOIDED" if t.get("voided") else "", "excl" if t.get("excluded_from_balance") else "", (t.get("description") or "")[:70])
