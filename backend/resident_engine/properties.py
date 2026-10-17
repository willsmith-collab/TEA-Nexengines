from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .common import C, actor, get_or_404, new_id, now


class Bed(BaseModel):
    id: Optional[str] = None
    name: str
    staff_hold: bool = False


class Room(BaseModel):
    id: Optional[str] = None
    name: str
    beds: List[Bed] = []


class PropertyIn(BaseModel):
    name: str
    address: Optional[str] = None
    house_manager: Optional[dict] = None
    rooms: List[Room] = []


class PropertyPatch(BaseModel):
    name: Optional[str] = None
    address: Optional[str] = None
    house_manager: Optional[dict] = None
    rooms: Optional[List[Room]] = None


def _rooms(rooms: List[Room]) -> list:
    return [{"id": r.id or new_id(), "name": r.name,
             "beds": [{"id": b.id or new_id(), "name": b.name, "staff_hold": b.staff_hold} for b in r.beds]}
            for r in rooms]


async def _with_occupancy(db, props: list) -> list:
    occ = {d["housing"]["bed_id"]: {"id": d["id"], "name": f"{d['first_name']} {d['last_name']}"}
           for d in await db[C["residents"]].find({"status": "active", "housing.bed_id": {"$ne": None}},
                                                  {"_id": 0, "id": 1, "first_name": 1, "last_name": 1,
                                                   "housing": 1}).to_list(5000)}
    for p in props:
        for r in p.get("rooms", []):
            for b in r.get("beds", []):
                b["occupant"] = occ.get(b["id"])
    return props


def build(db, get_user) -> APIRouter:
    r = APIRouter(prefix="/re/properties", tags=["resident-engine"])

    @r.get("")
    async def list_properties(user=Depends(get_user)):  # noqa: ARG001
        props = await db[C["properties"]].find({"archived": {"$ne": True}}, {"_id": 0}).sort("name", 1).to_list(500)
        return {"properties": await _with_occupancy(db, props)}

    @r.get("/{property_id}")
    async def get_property(property_id: str, user=Depends(get_user)):  # noqa: ARG001
        return (await _with_occupancy(db, [await get_or_404(db, "properties", property_id, "Property")]))[0]

    @r.post("", status_code=201)
    async def create_property(body: PropertyIn, user=Depends(get_user)):
        if not body.name.strip():
            raise HTTPException(status_code=422, detail="Property name is required")
        doc = {"id": new_id(), "name": body.name.strip(), "address": body.address,
               "house_manager": body.house_manager, "rooms": _rooms(body.rooms),
               "created_at": now(), "created_by": actor(user)}
        await db[C["properties"]].insert_one(dict(doc))
        return doc

    @r.patch("/{property_id}")
    async def update_property(property_id: str, body: PropertyPatch, user=Depends(get_user)):
        await get_or_404(db, "properties", property_id, "Property")
        upd = body.model_dump(exclude_unset=True)
        if "rooms" in upd:
            upd["rooms"] = _rooms(body.rooms)
        await db[C["properties"]].update_one({"id": property_id}, {"$set": {**upd, "updated_at": now(),
                                                                            "updated_by": actor(user)}})
        return await get_or_404(db, "properties", property_id, "Property")

    return r
