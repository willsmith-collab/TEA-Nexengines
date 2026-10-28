import sys
from bson import json_util
L = lambda n: json_util.loads(open(f"/tmp/live/{n}.json").read())  # noqa: E731
first, last = sys.argv[1], sys.argv[2]
r = next(x for x in L("re_residents") if (x.get("first_name") or "").lower() == first.lower() and (x.get("last_name") or "").lower().startswith(last.lower()))
rid = r["id"]
print("RES", rid, r.get("status"), r.get("move_in_date") or r.get("move_in"))
invs = {i["id"]: i for i in L("fin_invoices")}
print("\nPAYCHECKS")
for p in sorted([p for p in L("fin_paychecks") if p.get("resident_id") == rid], key=lambda p: p.get("pay_period_end") or ""):
    print(p["id"][:8], p.get("status"), p.get("gross_amount"), "ppe", p.get("pay_period_end"), "for", p.get("for_week"), "inv", (invs.get(p.get("invoice_id")) or {}).get("invoice_number"), "vs", p.get("vendor_status"),
          "split", {k: v for k, v in (p.get("split") or {}).items() if v}, "legacy", (p.get("legacy") or {}).get("source_id", "")[:8], p.get("created_at", "")[:10])
print("\nLINES")
for l in L("fin_invoice_lines"):
    if l.get("resident_id") == rid:
        i = invs.get(l["invoice_id"]) or {}
        print(l["id"][:8], i.get("invoice_number"), i.get("status"), i.get("period_start"), i.get("period_end"), "pay", l.get("line_pay"), "pc", (l.get("paycheck_id") or "")[:8])
print("\nFIXES")
for f in L("fin_dues_week_fixes"):
    if f.get("resident_id") == rid:
        print(f.get("week"), f["action"], f.get("field"), f.get("delta"), f.get("amount"), f.get("from_bucket"), f.get("to_bucket"), (f.get("by") or {}).get("name"), f.get("at", "")[:10], f.get("undone"), (f.get("note") or "")[:60])
print("\nSTATEMENT LINES")
nm = (first + " " + last).lower()
for st in L("fin_statements"):
    if st.get("status") != "ready" or st.get("archived"):
        continue
    for x in st["lines"]:
        if first.lower() in (x.get("resident") or "").lower() and last.lower()[:4] in (x.get("resident") or "").lower() and x["kind"] in ("rent", "cm"):
            print(st["header"]["month"], x["n"], x["kind"], x["amount"], "moved", x.get("date_moved"), "earned", x.get("date_earned"), x.get("reference"), "REMOVED" if x.get("removed") else "")
print("\nTXNS escrow/program_fee/checking/savings/loan")
for t in sorted([t for t in L("fin_transactions") if t.get("resident_id") == rid and t["bucket"] in ("escrow", "program_fee", "checking", "savings", "loan")], key=lambda t: t["created_at"]):
    print(t["created_at"][:10], t["id"][:8], t["bucket"], t["direction"], t["amount"], t.get("type"), t.get("reference_type"), "V" if t.get("voided") else "", "VO" if t.get("void_of") else "", "X" if t.get("excluded_from_balance") else "", (t.get("description") or "")[:60])
