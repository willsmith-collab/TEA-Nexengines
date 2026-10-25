"""Sort the Finance Report 'Possible duplicate' items: plan (dry run) or apply via the app's own void / review endpoints."""
import json
import re
import sys
from collections import defaultdict

import httpx

API = "https://dynamic-engine-1.preview.emergentagent.com/api"
TOK = open("/tmp/tok").read().strip()
H = {"Authorization": f"Bearer {TOK}"}
norm = lambda s: re.sub(r"^\[paired with [^\]]+\]\s*", "", (s or "")).strip()  # noqa: E731
PAYREF = ("fin_paychecks", "legacy:paycheck_backfill")


def plan(items):
    voids, fine, user = [], [], []
    for x in items:
        rows = x["rows"]
        by = defaultdict(list)
        for r in rows:
            by[norm(r["description"])].append(r)
        if all(len(v) == 1 for v in by.values()):
            fine.append((x["key"], "Different items on the same day (different descriptions / periods)"))
            continue
        if x["type"].startswith("archive_"):
            user.append((x, "Archive move recorded twice (can't be voided from the report)"))
            continue
        why, extra = None, []
        for d, g in by.items():
            if len(g) < 2:
                continue
            refs = {r["reference_id"] for r in g if r["reference_id"] and r["reference_type"] != "statement_import"}
            if len(refs) > 1 and any(r["reference_type"] in PAYREF for r in g):
                why = "Same text from two different paychecks: may be two paychecks the same week"
                break
            keep = sorted(g, key=lambda r: (not r["legacy_import"], r["created_at"]))[0]  # keep the original (old-platform row, else the earliest)
            extra += [(r, keep, d) for r in g if r["id"] != keep["id"]]
        if why:
            user.append((x, why))
        else:
            voids += extra
            if all(len(v) == 1 for v in by.values()) is False and len(by) > 1:
                pass
    return voids, fine, user


def main(apply):
    items = json.load(open("/tmp/dups.json"))
    voids, fine, user = plan(items)
    print(f"void extra copies: {len(voids)} rows (${sum(r['amount'] for r, *_ in voids):,.2f}) · mark fine: {len(fine)} · leave for you: {len(user)}")
    if not apply:
        for r, k, d in voids[:8]:
            print("  VOID", r["id"][:8], r["amount"], r["reference_type"], "keep", k["id"][:8], k["reference_type"], d[:60])
        for x, why in user[:8]:
            print("  USER", why, [r["description"][:40] for r in x["rows"]][:2])
        return
    done = {"voided": [], "fine": [], "errors": []}
    with httpx.Client(timeout=60, headers=H) as c:
        for r, k, d in voids:
            res = c.post(f"{API}/fin/flow/txn/{r['id']}/void", json={"reason": f"Duplicate of entry {k['id'][:8]} (same resident, day, bucket, amount and text: {d[:80]}) · Needs attention clean-up"})
            (done["voided"] if res.status_code == 200 else done["errors"]).append({"id": r["id"], "status": res.status_code, "detail": res.text[:200]})
        for key, note in fine:
            res = c.post(f"{API}/fin/flow/review", json={"key": key, "note": note})
            (done["fine"] if res.status_code == 200 else done["errors"]).append({"key": key, "status": res.status_code, "detail": res.text[:200]})
    json.dump({"done": done, "user": [{"key": x["key"], "why": w} for x, w in user]}, open("/app/memory/attention_cleanup_2026-06.json", "w"), indent=1)
    print({k: len(v) for k, v in done.items()})


if __name__ == "__main__":
    main("--apply" in sys.argv)
