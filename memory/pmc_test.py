import asyncio,os,sys
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
from motor.motor_asyncio import AsyncIOMotorClient
async def m(mode):
    db=AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    await db.users.delete_many({"id":"test-pmc-0001"}); await db.sch_comm_cards.delete_many({"id":{"$in":["TEST_qc_note","TEST_qc_plain"]}})
    if mode=="make":
        sa=await db.users.find_one({"email":"qa.sa@theexchangealliance.org"})
        await db.users.insert_one({"id":"test-pmc-0001","email":"test.pmc@theexchangealliance.org","name":"TEST_Pmc","role":"staff","status":"active","pin_hash":sa["pin_hash"],"staff_permissions":["sch_pmc_cards"],"card_access":{"cap_sch_05":"view"},"visible_cards":["cap_sch_05"],"created_at":"2026-11-28"})
        base={'member_ids':[sa['id']],'resolver_id':sa['id'],'start_date':'2026-11-28','resolve_by':'2026-12-05','resolve_history':[],'created_by':{'id':sa['id'],'name':'QA Super Admin'},'created_at':'2026-11-28T10:00:00+00:00','updated_at':'2026-11-28T10:00:00+00:00','last_activity_at':'2026-11-28T10:00:00+00:00','archived':False}
        await db.sch_comm_cards.insert_one({**base,'id':'TEST_qc_note','title':'TEST_QC note','description':'messy draft','dispatch_id':'TEST','draft':True,'entries':[],'finalized_at':None,'staff_only':True})
        await db.sch_comm_cards.insert_one({**base,'id':'TEST_qc_plain','title':'TEST_QC plain project','description':'x'})
asyncio.run(m(sys.argv[1]))
