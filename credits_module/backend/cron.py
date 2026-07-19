"""
Daily service-pool draw job.

Run standalone: `python cron.py`  (blocks; use supervisor)
Or import scheduler into server.py and start on app startup.
"""
import asyncio, logging
from datetime import datetime, timezone
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from credits import db, daily_service_draw

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("credits.cron")

async def run_daily_draws():
    today = datetime.now(timezone.utc).date()
    cursor = db.clients.find({"status": "active"}, {"id": 1, "_id": 0})
    n = 0
    async for c in cursor:
        try:
            await daily_service_draw(c["id"], today)
            n += 1
        except Exception as e:
            log.error(f"draw failed for {c['id']}: {e}")
    log.info(f"Daily draw complete: {n} clients processed")

async def main():
    sched = AsyncIOScheduler(timezone="UTC")
    sched.add_job(run_daily_draws, "cron", hour=0, minute=5)  # 00:05 UTC daily
    sched.start()
    log.info("Credits cron started — running at 00:05 UTC daily")
    await asyncio.Event().wait()

if __name__ == "__main__":
    asyncio.run(main())
