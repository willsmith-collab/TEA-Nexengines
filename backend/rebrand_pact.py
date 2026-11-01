"""One-time PACT rebrand of stored config text (card labels, document templates, demo notes) — never resident records or ledger rows."""
import re
from datetime import datetime, timezone

KEY = "pact_rebrand_2026_11"
SUBS = [
    (re.compile(r"UCMS Life Pass"), "PACT Life Pass"),
    (re.compile(r"Universal Case Management System \(UCMS\)"), "Personal Advancement and Career Training (PACT)"),
    (re.compile(r"Universal Case Management( System)?"), "Personal Advancement and Career Training"),
    (re.compile(r"\bUCMS\b"), "PACT"),
    (re.compile(r"(?<!PACT )Life Pass"), "PACT Life Pass"),
    (re.compile(r"\$125 Case Management"), "$125 PACT Fee"),
]
COLLS = ("nex_os_schema", "doc_templates", "demo_directory")


def _fix(v):
    if isinstance(v, str):
        for p, r in SUBS:
            v = p.sub(r, v)
        return v
    if isinstance(v, list):
        return [_fix(x) for x in v]
    if isinstance(v, dict):
        return {k: (v[k] if k in ("_id", "id", "slug", "seed_key", "modal_kind", "href") else _fix(v[k])) for k in v}
    return v


async def startup(db) -> None:
    if await db.sys_migrations.find_one({"key": KEY}):
        return
    n = 0
    for c in COLLS:
        async for d in db[c].find({}):
            new = _fix(d)
            if new != d:
                await db[c].replace_one({"_id": d["_id"]}, new)
                n += 1
    await db.sys_migrations.insert_one({"key": KEY, "at": datetime.now(timezone.utc).isoformat(), "docs": n})
