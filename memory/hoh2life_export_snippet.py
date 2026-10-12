# --- hoh2life: read-only resident export for The Exchange Alliance ---
# 1) Add EXPORT_TOKEN=c_d4fuypRyLay6EwapW8GSWTFKsew29X1qiVZXMa1FA to hoh2life backend/.env
# 2) Paste below into hoh2life backend/server.py (after `db` and `api_router` are defined,
#    before `app.include_router(api_router)`), then redeploy hoh2life.
import os, hmac
from fastapi import Header, HTTPException

EXPORT_FIELDS = {"_id": 0, "name": 1, "full_name": 1, "first_name": 1, "last_name": 1,
                 "display_name": 1, "resident_id": 1, "id": 1, "ucms_id": 1, "status": 1,
                 "current_status": 1, "phase": 1, "stage": 1, "bed": 1, "bed_assignment": 1,
                 "room": 1, "intake_date": 1, "admitted_at": 1, "created_at": 1}

@api_router.get("/export/residents")
async def export_residents(limit: int = 200, x_export_token: str = Header(default="")):
    expected = os.environ.get("EXPORT_TOKEN", "")
    if not expected or not hmac.compare_digest(x_export_token, expected):
        raise HTTPException(status_code=401, detail="invalid export token")
    limit = max(1, min(limit, 1000))
    docs = await db.residents.find({}, EXPORT_FIELDS).limit(limit).to_list(limit)
    for d in docs:
        for k, v in list(d.items()):
            if hasattr(v, "isoformat"):
                d[k] = v.isoformat()
    return {"residents": docs}
