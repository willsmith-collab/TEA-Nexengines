"""Archive Center: one place to see Active / Archived / All for every record type, archive or unarchive in groups,
and (super admin only) permanently delete archived items. Archiving only hides a record from its normal card; money
totals and balances never change. Residents use the resident archive (reason + auto-close); deleting an archived
resident erases the resident and everything linked to them (used for test records)."""
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from resident_engine.access import has, is_sa
from resident_engine.archive import ARCHIVE_REASONS, PERM, archive_one, unarchive_one
from resident_engine.common import actor, now

# kind: (label, group, collection, mode, title fields, subtitle fields, date field)
# mode: "flag" = archived bool · ("status", archived_value, restore_value) · "resident"
KINDS = {
    "residents": ("Residents", "Residents", "re_residents", "resident", ("first_name", "last_name"), ("archive_reason", "current_phase"), "intake_date"),
    "case_notes": ("Case notes", "Resident records", "re_case_notes", "flag", ("category",), ("body",), "created_at"),
    "check_ins": ("Check-ins", "Resident records", "re_check_ins", "flag", ("type",), ("status", "notes"), "occurred_at"),
    "conduct": ("Conduct entries", "Resident records", "re_conduct_ledger", "flag", ("infraction_label",), ("infraction_tier_label", "points"), "incident_at"),
    "incidents": ("Incidents", "Resident records", "re_incidents", "flag", ("title", "incident_type"), ("description",), "incident_date"),
    "memos": ("Memos", "Resident records", "re_memos", ("status", "archived", "open"), ("subject",), ("body",), "created_at"),
    "documents": ("Resident files", "Resident records", "re_documents", ("status", "archived", "active"), ("label",), ("document_type",), "uploaded_at"),
    "pillar_work": ("Pillar assignments", "Resident records", "re_pillar_assignments", "flag", ("pillar_id",), ("status", "program_week"), "assigned_at"),
    "homework": ("Homework tasks", "Resident records", "re_homework_tasks", "flag", ("title", "pillar_id"), ("status",), "assigned_at"),
    "checkouts": ("Campus check-outs", "Resident records", "re_campus_checkouts", "flag", ("destination",), ("note",), "left_at"),
    "weekly_checkins": ("Weekly check-ins", "Resident records", "re_weekly_checkins", "flag", ("kind",), ("program_week",), "submitted_at"),
    "reviews": ("Weekly reviews", "Resident records", "re_resident_reviews", "flag", ("days",), ("summary",), "reviewed_at"),
    "paychecks": ("Paychecks", "Money", "fin_paychecks", "flag", ("employer",), ("gross_amount", "status"), "pay_period_end"),
    "penalties": ("Penalties", "Money", "fin_penalties", "flag", ("penalty_type",), ("reason", "amount"), "created_at"),
    "savings": ("Savings requests", "Money", "fin_savings_requests", "flag", ("request_type", "status"), ("amount", "reason"), "created_at"),
    "ledger": ("Ledger entries", "Money", "fin_transactions", "flag", ("type", "bucket"), ("amount", "description"), "created_at"),
    "invoices": ("Invoices", "Money", "fin_invoices", "flag", ("invoice_number", "status"), ("total_amount",), "pay_date"),
    "vendors": ("Vendors", "Everything else", "fin_vendors", "flag", ("name",), ("type",), "created_at"),
    "rent_roll": ("Rent roll", "Money", "fin_rent_roll", "flag", ("period_label", "period_start"), ("amount_due", "status"), "due_date"),
    "events": ("Appointments & sessions", "Schedule", "sch_events", "flag", ("title", "event_type"), ("location", "status"), "start_time"),
    "tasks": ("Tasks", "Schedule", "sch_tasks", "flag", ("title",), ("notes", "status"), "date"),
    "partners": ("Partners", "Everything else", "par_partners", "flag", ("organization", "first_name", "last_name"), ("type", "status"), "created_at"),
    "properties": ("Properties", "Everything else", "re_properties", "flag", ("name",), ("address",), "created_at"),
    "templates": ("Document templates", "Everything else", "doc_templates", "flag", ("name", "title"), ("document_type", "status"), "created_at"),
    "generated_docs": ("Generated documents", "Everything else", "doc_documents", "flag", ("title",), ("status",), "created_at"),
}
SKIP_PURGE = {"users", "sys_deletion_log"}
MONEY = {"paychecks", "penalties", "savings", "invoices", "rent_roll"}


def money_txns(kind: str, ids: list) -> dict:
    """Ledger rows whose money belongs to these records (archiving them takes the money out of balances)."""
    if kind == "ledger":
        return {"id": {"$in": ids}}
    return {"reference_id": {"$in": ids}}


async def money_out(db, kind: str, ids: list, user: dict) -> int:
    if kind not in MONEY and kind != "ledger":
        return 0
    flt = money_txns(kind, ids)
    if kind == "paychecks":
        extra = [t for p in await db.fin_paychecks.find({"id": {"$in": ids}}, {"_id": 0, "ledger_txn_ids": 1}).to_list(500) for t in p.get("ledger_txn_ids") or []]
        flt = {"$or": [{"reference_id": {"$in": ids}}, {"id": {"$in": extra}}]}
    res = await db.fin_transactions.update_many({**flt, "excluded_from_balance": {"$ne": True}}, {"$set": {
        "excluded_from_balance": True, "archive_excluded": True, "archived": True, "archived_via": kind, "exclusion_reason": "archived", "archived_by": actor(user), "archived_at": now()}})
    return res.modified_count


async def money_back(db, kind: str, ids: list) -> int:
    if kind not in MONEY and kind != "ledger":
        return 0
    if kind == "paychecks":
        extra = [t for p in await db.fin_paychecks.find({"id": {"$in": ids}}, {"_id": 0, "ledger_txn_ids": 1}).to_list(500) for t in p.get("ledger_txn_ids") or []]
        flt = {"$or": [{"reference_id": {"$in": ids}}, {"id": {"$in": extra}}]}
    else:
        flt = money_txns(kind, ids)
    if kind == "ledger":
        flt = {**flt, "archived_via": {"$in": [None, "ledger"]}}
    res = await db.fin_transactions.update_many({**flt, "archive_excluded": True}, {"$set": {"excluded_from_balance": False, "archived": False, "exclusion_reason": None},
                                                                                     "$unset": {"archive_excluded": "", "archived_via": ""}})
    return res.modified_count


def archived_q(mode, archived: bool) -> dict:
    if mode == "resident":
        return {"status": "archived"} if archived else {"status": {"$ne": "archived"}}
    if mode == "flag":
        return {"archived": True} if archived else {"archived": {"$ne": True}}
    return {"$or": [{"status": mode[1]}, {"archived": True}]} if archived else {"status": {"$ne": mode[1]}, "archived": {"$ne": True}}


def is_arch(mode, d: dict) -> bool:
    if mode == "resident":
        return d.get("status") == "archived"
    return d.get("archived") is True or (isinstance(mode, tuple) and d.get("status") == mode[1])


MONEY_FIELDS = {"gross_amount", "amount", "total_amount", "amount_due"}


def _fmt(f: str, v) -> str:
    if f in MONEY_FIELDS and isinstance(v, (int, float)):
        return f"${v:,.2f}"
    return str(v).replace("_", " ") if isinstance(v, str) and "_" in v and " " not in v else str(v)


def _txt(d: dict, fields) -> str:
    return " · ".join(_fmt(f, d[f]) for f in fields if d.get(f) not in (None, ""))[:160]


def rq(kind: str, rid: str):
    """Filter for one resident's records (None if this record type isn't tied to residents)."""
    if not rid:
        return {}
    if kind in ("events",):
        return {"assigned_resident_ids": rid}
    if kind in ("incidents", "invoices"):
        return {"resident_ids": rid}
    if kind in ("tasks", "vendors", "partners", "properties", "templates", "generated_docs", "residents"):
        return None
    return {"resident_id": rid}


class IdsIn(BaseModel):
    ids: List[str]
    reason: Optional[str] = None
    notes: Optional[str] = None


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/archive", tags=["archive-center"])

    def need(user, sa=False):
        if not (is_sa(user) if sa else has(user, PERM)):
            raise HTTPException(status_code=403, detail="Super admin only" if sa else "You need the 'Archive & unarchive records' permission")

    def kind_of(kind):
        if kind not in KINDS:
            raise HTTPException(status_code=404, detail="Unknown record type")
        return KINDS[kind]

    def ids_of(body: IdsIn):
        ids = list(dict.fromkeys(body.ids))
        if not ids or len(ids) > 500:
            raise HTTPException(status_code=422, detail="Pick between 1 and 500 items")
        return ids

    async def not_on_archived_resident(kind, coll, ids):
        """An archived resident's money already sits in Archived Funds, so their money items can't move on their own."""
        if kind not in MONEY and kind != "ledger":
            return ids
        rows = await db[coll].find({"id": {"$in": ids}}, {"_id": 0, "id": 1, "resident_id": 1}).to_list(500)
        arch = {x["id"] async for x in db.re_residents.find({"id": {"$in": list({r.get("resident_id") for r in rows})}, "status": "archived"}, {"_id": 0, "id": 1})}
        return [r["id"] for r in rows if r.get("resident_id") not in arch]

    @r.get("/kinds")
    async def kinds(resident_id: str = "", user=Depends(get_user)):
        need(user)
        out = []
        for k, (label, group, coll, mode, *_rest) in KINDS.items():
            if resident_id and (k == "residents" or group not in ("Resident records", "Money", "Schedule")):
                continue
            base = rq(k, resident_id)
            if resident_id and base is None:
                continue
            a = await db[coll].count_documents({**(base or {}), **archived_q(mode, True)})
            t = await db[coll].count_documents(base or {})
            out.append({"kind": k, "label": label, "group": group, "archived": a, "active": max(t - a, 0), "all": t})
        return {"kinds": out, "reasons": [{"key": k, "label": v} for k, v in ARCHIVE_REASONS.items()], "can_delete": is_sa(user)}

    @r.get("/items/{kind}")
    async def items(kind: str, view: str = "archived", q: str = "", skip: int = 0, limit: int = 100, resident_id: str = "", user=Depends(get_user)):
        need(user)
        label, group, coll, mode, tf, sf, df = kind_of(kind)
        flt = {**(rq(kind, resident_id) or {}), **({} if view == "all" else archived_q(mode, view == "archived"))}
        if q.strip():
            rx = {"$regex": re.escape(q.strip()), "$options": "i"}
            flt = {"$and": [flt, {"$or": [{f: rx} for f in (*tf, *sf)]}]}
        total = await db[coll].count_documents(flt)
        rows = await db[coll].find(flt, {"_id": 0}).sort(df, -1).skip(max(skip, 0)).limit(min(max(limit, 1), 200)).to_list(200)
        rids = {x.get("resident_id") for x in rows if x.get("resident_id")}
        names = {x["id"]: f"{x['first_name']} {x['last_name']}" async for x in db.re_residents.find({"id": {"$in": list(rids)}}, {"_id": 0, "id": 1, "first_name": 1, "last_name": 1})}
        if mode == "resident":
            for x in rows:
                x["archive_reason"] = ARCHIVE_REASONS.get(x.get("archive_reason"), x.get("archive_reason"))
                x["current_phase"] = f"Phase {x['current_phase']}" if x.get("current_phase") else None
        out = [{"id": x.get("id"), "title": (" ".join(filter(None, (x.get(f) for f in tf))) if mode == "resident" else _txt(x, tf)) or "(untitled)", "subtitle": _txt(x, sf), "date": x.get(df),
                "resident": names.get(x.get("resident_id")), "archived": is_arch(mode, x),
                "archived_at": x.get("archived_at"), "legacy": bool(x.get("legacy")), "note": x.get("archive_note"), "archived_by": (x.get("archived_by") or {}).get("name") if isinstance(x.get("archived_by"), dict) else x.get("archived_by")}
               for x in rows]
        return {"items": out, "total": total, "kind": kind, "label": label}

    @r.post("/items/{kind}/archive")
    async def archive(kind: str, body: IdsIn, user=Depends(get_user)):
        need(user)
        _, _, coll, mode, *_ = kind_of(kind)
        ids = ids_of(body)
        if mode == "resident":
            done, failed = 0, []
            for rid in ids:
                try:
                    await archive_one(db, rid, user, body.reason or "", body.notes)
                    done += 1
                except HTTPException as e:
                    if e.status_code == 422:
                        raise
                    failed.append({"id": rid, "error": e.detail})
            return {"archived": done, "skipped": failed}
        asked = len(ids)
        ids = await not_on_archived_resident(kind, coll, ids)
        st = {"pre_archive_status": "$status", "status": mode[1]} if isinstance(mode, tuple) else {}
        res = await db[coll].update_many({"id": {"$in": ids}, **archived_q(mode, False)}, [{"$set": {
            "archived": True, "archived_at": now(), "archived_by": {"$literal": actor(user)}, "archive_reason": {"$literal": (body.notes or "").strip()[:500] or None}, **st}}])
        moved = await money_out(db, kind, ids, user)
        return {"archived": res.modified_count, "skipped": asked - res.modified_count, "ledger_rows_excluded": moved}

    @r.post("/items/{kind}/unarchive")
    async def unarchive(kind: str, body: IdsIn, user=Depends(get_user)):
        need(user)
        _, _, coll, mode, *_ = kind_of(kind)
        ids = ids_of(body)
        if mode == "resident":
            done = 0
            for rid in ids:
                try:
                    await unarchive_one(db, rid, user)
                    done += 1
                except HTTPException:
                    pass
            return {"unarchived": done, "skipped": len(ids) - done}
        asked = len(ids)
        ids = await not_on_archived_resident(kind, coll, ids)
        if kind == "ledger":
            ids = [x["id"] for x in await db[coll].find({"id": {"$in": ids}, "archived_via": {"$in": [None, "ledger"]}}, {"_id": 0, "id": 1}).to_list(500)]
        st = {"status": {"$ifNull": ["$pre_archive_status", mode[2]]}} if isinstance(mode, tuple) else {}
        res = await db[coll].update_many({"id": {"$in": ids}, **archived_q(mode, True)}, [{"$set": {
            "archived": False, "unarchived_at": now(), "unarchived_by": {"$literal": actor(user)}, **st}}])
        back = await money_back(db, kind, ids)
        return {"unarchived": res.modified_count, "skipped": asked - res.modified_count, "ledger_rows_restored": back}

    @r.post("/items/{kind}/delete")
    async def hard_delete(kind: str, body: IdsIn, user=Depends(get_user)):
        need(user, sa=True)
        label, _, coll, mode, tf, *_ = kind_of(kind)
        ids = ids_of(body)
        targets = await db[coll].find({"id": {"$in": ids}, **archived_q(mode, True)}, {"_id": 0}).to_list(500)
        linked = {}
        if mode == "resident":
            names = [n for n in await db.list_collection_names() if n not in SKIP_PURGE and not n.startswith("system.")]
            for t in targets:
                rid = t["id"]
                for n in names:
                    if n == coll:
                        continue
                    d = (await db[n].delete_many({"resident_id": rid})).deleted_count
                    p = (await db[n].update_many({"resident_ids": rid}, {"$pull": {"resident_ids": rid}})).modified_count
                    if n == "sch_events":
                        d += (await db[n].delete_many({"assigned_resident_ids": [rid]})).deleted_count
                        p += (await db[n].update_many({"assigned_resident_ids": rid}, {"$pull": {"assigned_resident_ids": rid, "self_booked_resident_ids": rid}})).modified_count
                    if d or p:
                        linked[n] = linked.get(n, 0) + d + p
        if kind in MONEY:
            gone = [t["id"] for t in targets]
            extra = [t for x in targets for t in x.get("ledger_txn_ids") or []]
            linked["fin_transactions"] = (await db.fin_transactions.delete_many({"$or": [{"reference_id": {"$in": gone}}, {"id": {"$in": extra}}], "archive_excluded": True})).deleted_count
        res = await db[coll].delete_many({"id": {"$in": [t["id"] for t in targets]}})
        await db.sys_deletion_log.insert_one({"at": now(), "by": actor(user), "kind": kind, "count": res.deleted_count,
                                              "items": [{"id": t["id"], "title": _txt(t, tf)} for t in targets], "linked": linked})
        return {"deleted": res.deleted_count, "skipped": len(ids) - res.deleted_count, "linked": linked}

    return r
