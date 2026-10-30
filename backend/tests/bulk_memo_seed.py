# UI helper for bulk memo tests: `seed` creates temp staff/partner (no phones), `cleanup` removes them + TEST_ memos
import sys
sys.path.insert(0, "/app/backend/tests")
import os
os.environ.setdefault("REACT_APP_BACKEND_URL", "x")
import test_partner_memos_bulk as t
import bcrypt

if sys.argv[1] == "seed":
    t._cleanup()
    h = lambda p: bcrypt.hashpw(p.encode(), bcrypt.gensalt()).decode()
    for i, e, n in t.STAFF:
        t.db.users.insert_one({"id": i, "email": e, "name": n, "role": "staff", "status": "active", "pin_hash": h(t.PIN)})
    t.db.par_partners.insert_one({"id": t.P_ACTIVE, "first_name": "TEST_Bulk", "last_name": "Active", "email": t.P_EMAIL, "phone": None,
                                  "type": "agency_caseworker", "organization": "TEST_Org", "status": "active", "pin_hash": h(t.P_PIN)})
    print("seeded")
elif sys.argv[1] == "partneraccess":
    print(t.db.users.update_many({"partner_id": t.P_ACTIVE}, {"$set": {"card_access": {"cap_par_06": "edit"}, "visible_cards": ["cap_par_06"]}}).modified_count)
elif sys.argv[1] == "memos":
    for m in t.db.par_memos.find({"subject": {"$regex": "^TEST_"}}, {"_id": 0, "subject": 1, "kind": 1, "to_staff": 1, "partner_name": 1, "sms": 1, "attachments": 1, "author": 1}):
        print(m["subject"], m["kind"], (m.get("to_staff") or {}).get("name"), m.get("partner_name"), m.get("sms"), len(m.get("attachments") or []), m["author"]["name"])
elif sys.argv[1] == "cleanup":
    t._cleanup()
    print("cleaned")
