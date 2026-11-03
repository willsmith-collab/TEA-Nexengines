import asyncio,os,sys
sys.path.insert(0,'/app/backend')
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
load_dotenv('/app/backend/.env')
async def m():
    db=AsyncIOMotorClient(os.environ['MONGO_URL'])[os.environ['DB_NAME']]
    from finance_engine.dues import ledger_loc
    led=await ledger_loc(db)
    import httpx
    API=open('/app/frontend/.env').read().split('REACT_APP_BACKEND_URL=')[1].split()[0]
    async with httpx.AsyncClient(timeout=60) as c:
        t=(await c.post(API+"/api/auth/sign-in",json={"identifier":"qa.sa@theexchangealliance.org","pin":"246810"})).json()["token"]
        h={"Authorization":"Bearer "+t}
        n=0
        async for r in db.re_residents.find({},{"_id":0,"id":1,"first_name":1,"last_name":1}):
            d=(await c.get(f"{API}/api/fin/flow/dues/{r['id']}",headers=h)).json()
            b=(await c.get(f"{API}/api/fin/residents/{r['id']}/balances",headers=h)).json()["balances"]
            top=round(-(b.get("loan") or 0),2); bot=d.get("line_of_credit") if "line_of_credit" in d else (d.get("resident") or d.get("line") or {}).get("line_of_credit")
            if bot is None: n-=0; print("ERR",r["first_name"],d.get("detail")) if r["first_name"]!="x" else None; continue
            if abs(top-bot)>0.01:
                n+=1; print(r["first_name"],r["last_name"],r["id"],"top",top,"bottom",bot,"ledger_loc",round(led.get(r["id"],0),2))
        print("mismatches",n)
asyncio.run(m())
