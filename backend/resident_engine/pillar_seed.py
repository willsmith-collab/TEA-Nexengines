from pathlib import Path

from .common import C, now

PILLARS = [
    {"id": "PILLAR_1_INNER", "name": "Inner Strength & Case Management",
     "subtitle": "You cannot pour from an empty cup. We fill it first.", "kicker": "Pillar One · Foundation of Self",
     "order": 1, "color_hex": "#B45309", "icon_key": "Heart",
     "themes": ["emotional_maturity", "identity", "guided_growth"], "owner_role_default": "case_manager"},
    {"id": "PILLAR_2_VOCATION", "name": "Vocation & Practical Life Skills",
     "subtitle": "Dignity is earned in the doing. Skill is the shield.", "kicker": "Pillar Two · The Workforce Bridge",
     "order": 2, "color_hex": "#1B4332", "icon_key": "GraduationCap",
     "themes": ["employer_partnership", "financial_literacy", "practical_skills"],
     "owner_role_default": "vocational_liaison"},
    {"id": "PILLAR_3_SPIRIT", "name": "Christ-Centered Spiritual Counseling",
     "subtitle": "The anchor is not what floats you — it is what holds you.",
     "kicker": "Pillar Three · Anchoring the Heart", "order": 3, "color_hex": "#7C5A00", "icon_key": "BookOpen",
     "themes": ["voluntary_pastoral", "scripture_identity", "worship_community"], "owner_role_default": "case_manager"},
    {"id": "PILLAR_4_DAILY", "name": "The Daily Touchpoint & Residential Check-In",
     "subtitle": "Accountability is love, made visible every single day.",
     "kicker": "Pillar Four · Daily Accountability", "order": 4, "color_hex": "#0A0612", "icon_key": "Home",
     "themes": ["daily_walkthrough", "sanctuary_inspection", "milestone_visibility"],
     "owner_role_default": "sanctuary_manager"},
]
PILLAR_IDS = [p["id"] for p in PILLARS]

TEMPLATE_V1 = {
    "id": "TEMPLATE_v1", "version": 1, "name": "STS DACE Node Generator · v1", "model": "gemini-2.5-flash",
    "default_due_days": 5, "prompt_body": (Path(__file__).parent / "prompt_template_v1.txt").read_text(),
}


async def seed_pillars(db) -> None:
    for p in PILLARS:
        await db[C["pillars"]].update_one({"id": p["id"]}, {"$set": {**p, "updated_at": now()},
                                                            "$setOnInsert": {"created_at": now()}}, upsert=True)


async def seed_templates(db) -> None:
    await db[C["prompt_templates"]].update_one(
        {"id": TEMPLATE_V1["id"]}, {"$set": {**TEMPLATE_V1, "updated_at": now()},
                                    "$setOnInsert": {"created_at": now()}}, upsert=True)
