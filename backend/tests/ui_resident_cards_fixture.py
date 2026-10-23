"""Iter198: temp partner assignment (qa.partner -> James Shaw) + perm overrides for resident-cards UI. Usage: setup|grant <key>|deny <key>|clear|teardown|show"""
import os
import sys
from datetime import datetime, timezone

import pymongo

mdb = pymongo.MongoClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
RID = "ab858666-bdfe-4aba-bad9-601994d201ba"
PID = "327abddd-b35e-4ee8-b520-c01962ff7bc4"
AID = "test-cards-ui-assign"
TAG = "TEST_cards_ui"
cmd = sys.argv[1]
ts = datetime.now(timezone.utc).isoformat()
if cmd == "setup":
    mdb.par_assignments.delete_many({"id": AID})
    mdb.par_assignments.insert_one({"id": AID, "partner_id": PID, "resident_id": RID, "status": "active", "assigned_at": ts, "created_at": ts,
                                    "end_date": None, "history": [], "notes": "TEST"})
elif cmd in ("grant", "deny"):
    mdb.par_permissions.delete_many({"partner_id": PID, "key": sys.argv[2]})
    mdb.par_permissions.insert_one({"partner_id": PID, "key": sys.argv[2], "granted": cmd == "grant", "set_by": TAG, "set_at": ts})
elif cmd == "clear":
    print("perm", mdb.par_permissions.delete_many({"partner_id": PID, "set_by": TAG}).deleted_count)
elif cmd == "show":
    print(list(mdb.par_permissions.find({"partner_id": PID}, {"_id": 0})))
    print(list(mdb.par_assignments.find({"partner_id": PID, "status": "active"}, {"_id": 0, "id": 1})))
else:
    print("perm", mdb.par_permissions.delete_many({"partner_id": PID, "set_by": TAG}).deleted_count,
          "assign", mdb.par_assignments.delete_many({"id": AID}).deleted_count)
