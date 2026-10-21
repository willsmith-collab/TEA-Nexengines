"""iteration_153: issue a resident portal token for a Z- resident (arg: resident_id)."""
import asyncio, sys, os
sys.path.insert(0, "/app/backend")
from dotenv import load_dotenv
load_dotenv("/app/backend/.env")
from motor.motor_asyncio import AsyncIOMotorClient
from resident_engine.portal import issue_token
async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    print(await issue_token(db, sys.argv[1], {"name": "qa"}))
asyncio.run(main())
