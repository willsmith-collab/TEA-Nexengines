import os, sys, json
import dotenv, httpx
dotenv.load_dotenv("/app/backend/.env")
dotenv.load_dotenv("/app/frontend/.env")
API = os.environ["REACT_APP_BACKEND_URL"]
RUN = "--run" in sys.argv
c = httpx.Client(timeout=120)
tok = c.post(f"{API}/api/auth/sign-in", json={"identifier": "qa.sa@theexchangealliance.org", "pin": "246810"}).json()["token"]
H = {"Authorization": f"Bearer {tok}"}
items = [p for p in c.get(f"{API}/api/problems", headers=H).json().get("problems", []) if p["code"] == "selflog_unpaid_invoice"]
print("candidates", len(items))
for p in items:
    rid, ctx = p["resident_id"], p["ctx"]
    body = {"week": ctx["week"], "paycheck_id": ctx["paycheckId"], "note": "Employer invoice not paid yet; pay was self-logged early"}
    r = c.post(f"{API}/api/fin/flow/dues/{rid}/undo-selflog/preview", json=body, headers=H).json()
    if "detail" in r:
        print("STOP", p["resident_name"], ctx["week"], r["detail"])
        continue
    short = r["shortfall"]
    line = f"{p['resident_name']} · week {ctx['week']} · ${r['paycheck']['gross_amount']} · inv #{r['invoice']['number']} · reverse {len(r['counters'])} rows · fixes {[(f['field'], f['delta'], f['included']) for f in r['reverts']]} · moves {[(m['amount'], m['reverse_amount'], m['included']) for m in r['moves']]} · cash {r['balances']['checking']['before']}→{r['balances']['checking']['after']} · savings {r['balances']['savings']['before']}→{r['balances']['savings']['after']}"
    if not ctx.get("exactMatch"):
        print("REVIEW (pay amount doesn't match the invoice line — left for you)", line)
        continue
    if short:
        print("SHORTFALL (skipped, needs your choice)", line, short)
        continue
    if RUN:
        out = c.post(f"{API}/api/fin/flow/dues/{rid}/undo-selflog", json=body, headers=H).json()
        print("DONE" if out.get("ok") else f"FAIL {out}", line)
    else:
        print("WOULD", line)
