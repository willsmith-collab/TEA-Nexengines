import asyncio,os,sys
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
from motor.motor_asyncio import AsyncIOMotorClient
async def m(mode):
    db=AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    await db.users.delete_many({"id":"test-pii-staff-0001"})
    if mode=="make":
        sa=await db.users.find_one({"email":"qa.sa@theexchangealliance.org"})
        await db.users.insert_one({"id":"test-pii-staff-0001","email":"test.piistaff@theexchangealliance.org","name":"TEST_Pii Staff","role":"staff","status":"active","pin_hash":sa["pin_hash"],"staff_permissions":[],"card_access":{"cap_00":"view"},"visible_cards":["cap_00"],"created_at":"2026-11-27"})
asyncio.run(m(sys.argv[1]))
