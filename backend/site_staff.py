"""Public Supporters page · Staff section (PMC tier first). Editable from the desk card cap_site_staff."""
import asyncio
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

COLL = "site_staff"
TIERS = [{"key": "pmc", "label": "Project Management Committee"}, {"key": "staff", "label": "Staff"}]
IMG_TYPES = {"image/jpeg", "image/png", "image/webp"}
ASSET = "https://customer-assets-jt897jd0.emergentagent.net/job_exchange-landing/artifacts/"
SEED = [
    ("Will Smith", "Senior PMC Lead — Executive Admin & Finance", ASSET + "g7ak9981_Profile%20For%20Bob%20K.webp",
     "Will leads the Project Management Committee and oversees executive administration and finance for The Exchange Alliance. "
     "As founder of The Life Foundation, he brings his own journey from homelessness to military service and housing advocacy "
     "to every resident's path toward lasting stability."),
    ("Heather Alexander", "PMC Lead — Clinical Oversight & Vocational Track", "/staff/heather-alexander-card.jpg",
     "Heather leads clinical oversight and the vocational track. She keeps each resident's recovery and wellness care on course "
     "while they build the practical and job skills they need to support themselves."),
    ("Andrew McDonald, J.D.", "PMC Lead — Legal, Residential & Logistics", "/staff/andrew-mcdonald-card.jpg",
     "Andrew, an attorney, leads legal advocacy, residential operations and logistics. He keeps the program compliant, "
     "stands up for residents' rights and makes sure homes, moves and day-to-day logistics run smoothly."),
]


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


class StaffIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    title: str = Field("", max_length=160)
    excerpt: str = Field("", max_length=800)
    tier: str = Field("staff", pattern="^(pmc|staff)$")
    display_order: int = 0
    published: bool = True
    photo_url: str = Field("", max_length=500)
    photo_fit: str = Field("cover", pattern="^(cover|place)$")
    photo_zoom: float = Field(1.0, ge=0.5, le=3.0)
    photo_y: int = Field(30, ge=-100, le=100)


class GiftIn(BaseModel):
    donor: str = Field(min_length=1, max_length=160)
    amount: float = Field(gt=0, le=10_000_000)
    received_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    note: str = Field("", max_length=300)


class StaffPatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=120)
    title: Optional[str] = Field(None, max_length=160)
    excerpt: Optional[str] = Field(None, max_length=800)
    tier: Optional[str] = Field(None, pattern="^(pmc|staff)$")
    display_order: Optional[int] = None
    published: Optional[bool] = None
    photo_url: Optional[str] = Field(None, max_length=500)


PUBLIC_KEYS = ("id", "name", "title", "excerpt", "tier", "display_order", "published", "photo_url", "photo_fit", "photo_zoom", "photo_y")
# Will's photo is the guide (as-is); the tighter crops are placed smaller so heads match his
# Heather's and Andrew's originals were tight crops: extended around the untouched original face so heads match Will's
FRAMING = {"Will Smith": ("cover", 1.0, 30, None), "Heather Alexander": ("cover", 1.0, 30, "/staff/heather-alexander-card.jpg"),
           "Andrew McDonald, J.D.": ("cover", 1.0, 30, "/staff/andrew-mcdonald-card.jpg")}


def _public(d: dict) -> dict:
    photo = f"/api/site/staff/{d['id']}/photo?v={d.get('updated_at', '')}" if d.get("photo_path") else d.get("photo_url") or ""
    return {**{k: d.get(k) for k in PUBLIC_KEYS}, "photo": photo}


async def startup(db):
    if not await db[COLL].find_one({"seed": "pmc_v1"}, {"_id": 1}):
        ts = now()
        await db[COLL].insert_many([{"id": str(uuid.uuid4()), "name": n, "title": t, "photo_url": p, "excerpt": e, "tier": "pmc",
                                     "display_order": i, "published": True, "seed": "pmc_v1", "created_at": ts, "updated_at": ts}
                                    for i, (n, t, p, e) in enumerate(SEED)])
    if not await db[COLL].find_one({"framing": "pmc_v4"}, {"_id": 1}):  # one-time: match head size to Will's photo
        for name, (fit, zoom, y, url) in FRAMING.items():
            await db[COLL].update_one({"seed": "pmc_v1", "name": name, "photo_path": {"$exists": False}},
                                      {"$set": {"photo_fit": fit, "photo_zoom": zoom, "photo_y": y, "framing": "pmc_v4", **({"photo_url": url} if url else {})}})

def build(db, get_user, put_object, get_object):
    pub = APIRouter(prefix="/site/staff", tags=["public-site"])
    adm = APIRouter(prefix="/site-admin/staff", tags=["site-admin"])

    async def _rows(q: dict) -> list:
        rows = await db[COLL].find(q, {"_id": 0}).to_list(500)
        order = {t["key"]: i for i, t in enumerate(TIERS)}
        rows.sort(key=lambda d: (order.get(d.get("tier"), 9), d.get("display_order", 0), d.get("name", "")))
        return [_public(d) for d in rows]

    @pub.get("")
    async def public_staff():
        return {"tiers": TIERS, "staff": await _rows({"published": True, "deleted": {"$ne": True}})}

    @pub.get("/{sid}/photo")
    async def photo(sid: str):
        d = await db[COLL].find_one({"id": sid, "deleted": {"$ne": True}}, {"_id": 0, "photo_path": 1, "photo_type": 1})
        if not d or not d.get("photo_path"):
            raise HTTPException(status_code=404, detail="Not found")
        data, ctype = await asyncio.to_thread(get_object, d["photo_path"])
        return Response(content=data, media_type=d.get("photo_type") or ctype, headers={"Cache-Control": "public, max-age=86400"})

    @adm.get("")
    async def list_all(user=Depends(get_user)):
        return {"tiers": TIERS, "staff": await _rows({"deleted": {"$ne": True}})}

    @adm.post("")
    async def create(body: StaffIn, user=Depends(get_user)):
        ts = now()
        d = {"id": str(uuid.uuid4()), **body.model_dump(), "created_at": ts, "updated_at": ts, "updated_by": user.get("email")}
        await db[COLL].insert_one({**d})
        return _public(d)

    @adm.patch("/{sid}")
    async def edit(sid: str, body: StaffPatch, user=Depends(get_user)):
        patch = {**body.model_dump(exclude_none=True), "updated_at": now(), "updated_by": user.get("email")}
        unset = {"photo_path": "", "photo_type": ""} if body.photo_url is not None else {}
        r = await db[COLL].find_one_and_update({"id": sid, "deleted": {"$ne": True}}, {"$set": patch, **({"$unset": unset} if unset else {})}, projection={"_id": 0}, return_document=True)
        if not r:
            raise HTTPException(status_code=404, detail="Not found")
        return _public(r)

    @adm.post("/{sid}/photo")
    async def upload(sid: str, file: UploadFile = File(...), user=Depends(get_user)):
        if not await db[COLL].find_one({"id": sid, "deleted": {"$ne": True}}, {"_id": 1}):
            raise HTTPException(status_code=404, detail="Not found")
        if file.content_type not in IMG_TYPES:
            raise HTTPException(status_code=415, detail="Upload a JPG, PNG or WebP photo")
        data = await file.read()
        if not data or len(data) > 8 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Photo must be under 8 MB")
        path = f"nex-engines/site/staff/{sid}/{uuid.uuid4().hex}"
        await asyncio.to_thread(put_object, path, data, file.content_type)
        r = await db[COLL].find_one_and_update({"id": sid}, {"$set": {"photo_path": path, "photo_type": file.content_type, "photo_url": "", "photo_fit": "cover", "photo_zoom": 1.0, "photo_y": 30, "updated_at": now(), "updated_by": user.get("email")}},
                                               projection={"_id": 0}, return_document=True)
        return _public(r)

    @adm.delete("/{sid}")
    async def remove(sid: str, user=Depends(get_user)):
        r = await db[COLL].update_one({"id": sid, "deleted": {"$ne": True}}, {"$set": {"deleted": True, "published": False, "deleted_at": now(), "deleted_by": user.get("email")}})
        if not r.modified_count:
            raise HTTPException(status_code=404, detail="Not found")
        return {"ok": True}

    gifts = APIRouter(prefix="/site-admin/gifts", tags=["site-admin"])

    @gifts.get("")
    async def gift_list(user=Depends(get_user)):
        rows = await db.site_gifts.find({"deleted": {"$ne": True}}, {"_id": 0}).sort("received_on", -1).to_list(500)
        return {"gifts": rows, "total": round(sum(g["amount"] for g in rows), 2)}

    @gifts.post("")
    async def gift_add(body: GiftIn, user=Depends(get_user)):
        d = {"id": str(uuid.uuid4()), **body.model_dump(), "donor": body.donor.strip(), "created_at": now(), "created_by": user.get("email")}
        await db.site_gifts.insert_one({**d})
        return d

    @gifts.delete("/{gid}")
    async def gift_remove(gid: str, user=Depends(get_user)):
        r = await db.site_gifts.update_one({"id": gid, "deleted": {"$ne": True}}, {"$set": {"deleted": True, "deleted_at": now(), "deleted_by": user.get("email")}})
        if not r.modified_count:
            raise HTTPException(status_code=404, detail="Not found")
        return {"ok": True}

    return [pub, adm, gifts]
