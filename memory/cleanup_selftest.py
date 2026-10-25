import os,asyncio,uuid,sys
from dotenv import load_dotenv; load_dotenv('/app/backend/.env')
from motor.motor_asyncio import AsyncIOMotorClient
db=AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
async def m(step):
  if step=='seed':
    r={'id':'fb87290a-a9c4-4517-a745-bb90c2e6c72c'}
    base={**(await db.fin_transactions.find_one({'type':'savings_deposit','voided':{'$ne':True}},{'_id':0})),'resident_id':r['id']}
    for i,desc in enumerate(['SELFTEST dup','SELFTEST dup','SELFTEST a','SELFTEST b']):
      amt=1.23 if i<2 else 2.34
      d={**base,'id':str(uuid.uuid4()),'amount':amt,'direction':'credit','bucket':'savings','type':'savings_deposit','description':desc,'reference_id':None,'reference_type':'selftest','created_at':'2026-10-25T15:00:0%d+00:00'%i,'effective_date':'2026-10-25','voided':False,'legacy_import':False}
      d.pop('void_of',None); d.pop('voided_by',None)
      await db.fin_transactions.insert_one(d)
    await db.sys_migrations.delete_one({'id':'attention_cleanup_2026_06'})
  elif step=='check':
    print(await db.sys_migrations.find_one({'id':'attention_cleanup_2026_06'},{'_id':0,'result':1,'status':1}))
    print([(x['description'],x['amount'],x.get('voided'),x['type']) async for x in db.fin_transactions.find({'description':{'$regex':'SELFTEST'}},{'_id':0})])
  elif step=='clean':
    ids=[x['id'] async for x in db.fin_transactions.find({'description':{'$regex':'SELFTEST'}},{'id':1})]
    r=await db.fin_transactions.delete_many({'$or':[{'id':{'$in':ids}},{'void_of':{'$in':ids}}]}); print('deleted',r.deleted_count)
asyncio.run(m(sys.argv[1]))
