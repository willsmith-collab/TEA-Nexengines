# UI seed/cleanup for PIN sign-in tests: python _ui_seed_pin.py seed|clean|code <email>
import hashlib, os, sys
from dotenv import load_dotenv
from pymongo import MongoClient
load_dotenv("/app/backend/.env")
sys.path.insert(0, "/app/backend")
from resident_engine.lifepass_pin import phone_hash  # noqa: E402
db = MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RES, STF = "ztest.ui.res@example.com", "ztest.ui.staff@example.com"
cmd = sys.argv[1]
if cmd == "seed":
    db.re_residents.update_one({"id": "ztest-ui-res"}, {"$set": {"first_name": "Zuitest", "last_name": "Resident", "status": "active", "current_phase": "I",
                               "email": RES, "mobile_phone_hash": phone_hash("+15553216549"), "mobile_phone_last4": "6549"}, "$unset": {"pin_hash": ""}}, upsert=True)
    db.users.update_one({"id": "ztest-ui-staff"}, {"$set": {"email": STF, "name": "Z-TEST UiStaff", "role": "staff", "status": "active", "staff_permissions": []}}, upsert=True)
elif cmd == "code":
    print(db.auth_pin_codes.update_one({"email": sys.argv[2]}, {"$set": {"code_hash": hashlib.sha256(b"123456").hexdigest()}}).matched_count)
else:
    for e in [RES, STF]:
        db.auth_pin_codes.delete_many({"email": e}); db.auth_pin_attempts.delete_many({"key": f"pin:{e}"})
    db.re_residents.delete_many({"$or": [{"id": "ztest-ui-res"}, {"email": {"$in": [RES, STF]}}]})
    db.par_partners.delete_many({"email": {"$in": [RES, STF]}})
    db.users.delete_many({"$or": [{"id": "ztest-ui-staff"}, {"email": {"$in": [RES, STF]}}]})
    db.re_portal_tokens.delete_many({"resident_id": "ztest-ui-res"})
