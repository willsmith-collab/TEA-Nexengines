"""One-shot migration: imported `hoh2life` DB -> clean re_* collections in TEA's DB.
Only active residents (status active, not deleted, not archived) and their related records.
Rebuilds re_* from scratch each run. Usage: python resident_engine/migrate.py"""
import asyncio
import base64
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
load_dotenv(Path(__file__).resolve().parents[1] / ".env")

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from resident_engine.common import C, CORE, encrypt, ensure_indexes, new_id, now  # noqa: E402
from resident_engine.documents import store_file  # noqa: E402

SSN_KEY = "social_security_c4e610"
MIRROR = {"date_of_birth_501746": "dob", "phone_number_88cf0f": "phone", "email_address_ee2670": "email"}
SKIP_ANSWERS = {SSN_KEY, "preferred_name___alias_1c3fdc", "demerit_count_c2b8dd", *MIRROR}
IMPORT_ACTOR = {"id": None, "name": "hoh2life import", "email": None}


def _ssn(raw) -> str | None:
    if raw in (None, ""):
        return None
    digits = "".join(ch for ch in str(int(raw) if isinstance(raw, float) else raw) if ch.isdigit())
    return encrypt(digits.zfill(9)) if 0 < len(digits) <= 9 else None


def _property(p: dict) -> dict:
    return {
        "id": p["id"], "name": (p.get("property_name") or p["id"]).strip(), "address": p.get("address"),
        "house_manager": {"name": p.get("assigned_house_manager_name"), "email": p.get("assigned_house_manager_email"),
                          "phone": p.get("assigned_house_manager_phone")},
        "rooms": [{"id": r["room_id"], "name": (r.get("room_name") or "Room").strip(),
                   "beds": [{"id": b["bed_id"], "name": b.get("bed_name") or "Bed",
                             "staff_hold": bool(b.get("staff_occupant_id"))} for b in r.get("beds") or []]}
                  for r in p.get("rooms") or []],
        "source": "hoh2life", "created_at": p.get("created_at") or now(),
    }


def _resident(r: dict, props: dict) -> dict:
    ha = r.get("housing_assignment") or {}
    live = ha.get("assigned_property_id") and not ha.get("vacated_at")
    housing = {"property_id": ha.get("assigned_property_id"), "room_id": ha.get("assigned_room_id"),
               "bed_id": ha.get("assigned_bed_id")} if live else None
    hm = (props.get((housing or {}).get("property_id")) or {}).get("house_manager")
    bf = r.get("big_four") or {}
    gov = {k: (bf.get(k) or {}).get("status") or "missing" for k in ("ss_card", "birth_certificate", "state_id", "dd214")}
    ssn = _ssn((r.get("dynamic_attributes") or {}).get(SSN_KEY))
    if ssn:
        gov["ssn"] = ssn
    return {
        "id": r["id"], "first_name": (r.get("first_name") or "").strip(), "last_name": (r.get("last_name") or "").strip(),
        "preferred_name": r.get("preferred_name"), "status": "active", "current_phase": r.get("current_phase") or "I",
        "intake_date": r.get("intake_date"),
        "case_manager": {"name": hm.get("name"), "email": hm.get("email")} if hm else None,
        "housing": housing, "government_ids": gov,
        "created_at": r.get("created_at") or now(), "updated_at": now(), "created_by": IMPORT_ACTOR,
    }


def _intake(r: dict) -> dict:
    dyn = r.get("dynamic_attributes") or {}
    answers = {k: v for k, v in dyn.items() if k not in SKIP_ANSWERS and v not in (None, "")}
    answers.update({top: r.get(top) or dyn.get(k) for k, top in MIRROR.items() if r.get(top) or dyn.get(k)})
    ts = r.get("created_at") or now()
    return {"id": new_id(), "resident_id": r["id"], "status": "approved", "schema_version": "hoh2life-import",
            "answers": answers, "submitted_at": ts, "submitted_by": IMPORT_ACTOR,
            "reviewed_by": IMPORT_ACTOR, "reviewed_at": now(), "created_at": ts}


def _memo_note(m: dict) -> dict:
    parts = [f"{m['subject']}" if m.get("subject") else None, m.get("body")]
    for rep in m.get("replies") or []:
        who = rep.get("author_name") or rep.get("author_kind") or "reply"
        parts.append(f"— {who}: {rep.get('body') or rep.get('text') or ''}")
    return {"id": m.get("id") or new_id(), "resident_id": m["resident_id"],
            "author": {"id": None, "name": m.get("author_name"), "email": m.get("author_email")},
            "body": "\n\n".join(p for p in parts if p), "category": "memo", "created_at": m.get("created_at") or now()}


def _room_ready(c: dict) -> dict:
    status = "missed" if c.get("missed") else (c.get("result") or "pending")
    return {"id": c.get("id") or new_id(), "resident_id": c["resident_id"], "type": "room_ready", "status": status,
            "notes": c.get("result_note"), "occurred_at": c.get("tapped_at") or c.get("created_at"),
            "data": {"date_et": c.get("date_et"), "property_id": c.get("property_id")},
            "recorded_by": {"id": c.get("result_by_id"), "name": c.get("result_by_name"), "email": None},
            "created_at": c.get("created_at") or now()}


def _schedule(c: dict) -> dict:
    return {"id": c.get("id") or new_id(), "resident_id": c["resident_id"], "type": "schedule",
            "status": c.get("status") or "pending", "notes": c.get("label"),
            "occurred_at": c.get("shift_start_at") or c.get("created_at"),
            "data": {"kind": c.get("kind"), "label": c.get("label"), "shift_end_at": c.get("shift_end_at"),
                     "confirmed_at": c.get("confirmed_at")},
            "recorded_by": {"id": c.get("scheduler_user_id"), "name": None, "email": c.get("scheduler_email")},
            "created_at": c.get("created_at") or now()}


async def _store_with_retry(resident_id: str, name: str, data: bytes) -> str:
    for attempt in range(4):
        try:
            return await store_file(resident_id, name, data, "application/pdf")
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise
            await asyncio.sleep(2 * (attempt + 1))
    raise RuntimeError("unreachable")


async def main() -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    src, dst = client[os.environ.get("HOH2_LOCAL_DB") or "hoh2life"], client[os.environ["DB_NAME"]]
    for coll in (C[k] for k in CORE):
        await dst.drop_collection(coll)
    await ensure_indexes(dst)

    props = {p["id"]: _property(p) for p in await src.properties.find({"archived": {"$ne": True}}).to_list(500)}
    if props:
        await dst[C["properties"]].insert_many(list(props.values()))

    raw = await src.residents.find({"status": "active", "deleted_at": None, "archived_at": None}).to_list(5000)
    ids = [r["id"] for r in raw]
    residents = [_resident(r, props) for r in raw]
    if residents:
        await dst[C["residents"]].insert_many(residents)
        await dst[C["intake"]].insert_many([_intake(r) for r in raw])
        await dst[C["phase_history"]].insert_many([{
            "id": new_id(), "resident_id": r["id"], "from_phase": None, "to_phase": r.get("current_phase") or "I",
            "reason": "Migrated from hoh2life", "changed_by": IMPORT_ACTOR,
            "changed_at": r.get("phase_started_at") or r.get("created_at") or now(), "created_at": now()} for r in raw])

    alive = {"resident_id": {"$in": ids}, "deleted_at": None}
    notes = [_memo_note(m) for m in await src.resident_memos.find(alive).to_list(10000)]
    checks = [_room_ready(c) for c in await src.room_ready_checkins.find({"resident_id": {"$in": ids}}).to_list(20000)]
    checks += [_schedule(c) for c in await src.resident_schedule_confirmations.find(
        {"resident_id": {"$in": ids}}).to_list(20000)]
    for coll, docs in (("case_notes", notes), ("check_ins", checks)):
        if docs:
            await dst[C[coll]].insert_many(docs)

    docs = []
    for v in await src.resident_pdf_vault.find({**alive, "archived_at": None, "pdf_b64": {"$nin": [None, ""]}}).to_list(5000):
        name = f"{(v.get('document_title') or v.get('document_type') or 'document').strip()}.pdf"
        path = await _store_with_retry(v["resident_id"], name, base64.b64decode(v["pdf_b64"]))
        doc_id = v.get("id") or new_id()
        docs.append({"id": doc_id, "resident_id": v["resident_id"], "kind": "signed_agreement",
                     "file_url": f"/api/re/documents/{doc_id}/file", "file_name": name,
                     "content_type": "application/pdf", "size_bytes": v.get("byte_size"), "storage_path": path,
                     "uploaded_by": {"id": v.get("witness_user_id"), "name": None, "email": v.get("witness_email")},
                     "uploaded_at": v.get("vaulted_at") or v.get("executed_at") or now(), "created_at": now(),
                     "source_type": v.get("document_type")})
    if docs:
        await dst[C["documents"]].insert_many(docs)

    for name in CORE:
        coll = C[name]
        print(f"{coll}\t{await dst[coll].count_documents({})}")


if __name__ == "__main__":
    asyncio.run(main())
