"""Life Pass PIN sign-in prep from the old site: resident mobile numbers (encrypted + lookup hash) and staff PIN hashes (bcrypt, same as the
old Life Pass). Only fills gaps — never overwrites a phone or PIN already set on the new site. Safe to re-run."""
import os
import re
import sys

sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv  # noqa: E402

load_dotenv("/app/backend/.env")
import json  # noqa: E402

from pymongo import MongoClient  # noqa: E402

from resident_engine.common import encrypt  # noqa: E402
from resident_engine.lifepass_pin import phone_hash  # noqa: E402

db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
CACHE = "/app/backend/legacy_cache"


def e164(raw):
    d = re.sub(r"\D", "", raw or "")
    d = "1" + d if len(d) == 10 else d
    return "+" + d if 11 <= len(d) <= 15 else None


def residents():
    done, taken = 0, set(db.re_residents.distinct("mobile_phone_hash"))
    for r in json.load(open(f"{CACHE}/residents_export.json"))["documents"]:
        ph = e164(r.get("mobile_phone_number"))
        if not ph or phone_hash(ph) in taken:
            continue
        out = db.re_residents.update_one({"id": r["id"], "mobile_phone_hash": {"$exists": False}},
                                         {"$set": {"mobile_phone_enc": encrypt(ph), "mobile_phone_hash": phone_hash(ph), "mobile_phone_last4": ph[-4:]}})
        if out.modified_count:
            taken.add(phone_hash(ph))
            done += 1
    return done


def staff():
    done, unmatched = 0, []
    for u in json.load(open(f"{CACHE}/users_export.json"))["documents"]:
        if not u.get("pin_hash"):
            continue
        ph = e164(u.get("phone_e164") or u.get("mobile_phone_number"))
        ors = [{"email": (u.get("email") or "").lower()}] + ([{"mobile_phone_number": ph}] if ph else [])
        tgt = db.users.find_one({"$or": ors}, {"_id": 0, "id": 1, "pin_hash": 1})
        if not tgt:
            unmatched.append(u.get("email"))
            continue
        if not tgt.get("pin_hash"):
            db.users.update_one({"id": tgt["id"]}, {"$set": {"pin_hash": u["pin_hash"], "pin_updated_at": u.get("pin_updated_at"), "pin_source": "legacy"}})
            done += 1
    return done, unmatched


if __name__ == "__main__":
    print("resident phones added:", residents())
    n, missing = staff()
    print("staff PINs added:", n, "· old staff with no account on the new site:", missing)
