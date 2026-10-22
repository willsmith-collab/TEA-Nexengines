"""Referral questionnaire schema (Exchange Alliance Resident Intake & Referral Questionnaire, sections 1–7; section 8 = PMC sign-off)."""

YN = [["yes", "Yes"], ["no", "No"]]
AGREE = [["agree", "Fully agrees & prepared to comply"], ["hesitant", "Expresses hesitation / needs clarification"]]


def F(key, label, type_="text", options=None, required=False, phi=False, hint=None, show_if=None):
    return {"key": key, "label": label, "type": type_, "options": options, "required": required, "phi": phi, "hint": hint, "show_if": show_if}


SECTIONS = [
    {"key": "referral", "no": 1, "label": "Referral Source & Administrative Data", "fields": [
        F("agency", "Referring agency / facility", "choice", [["coastal_recovery", "Coastal Recovery Centers"], ["crci", "CRCI"], ["jrldc", "J. Reuben Long Detention Center"], ["other_horry", "Other Horry Co. Agency"]], True),
        F("agency_other", "Other agency name", show_if=["agency", "other_horry"]),
        F("agent_name_title", "Referring agent name & title", required=True),
        F("agent_phone", "Referring agent phone", "tel", required=True), F("agent_email", "Referring agent direct email", "email", required=True),
        F("applicant_first_name", "Applicant legal first name", required=True), F("applicant_last_name", "Applicant legal last name", required=True),
        F("alias", "Alias / street name / AKA"),
        F("applicant_phone", "Applicant mobile phone", "tel", required=True, hint="We text the applicant a link to sign the consent (Section 7)."),
        F("dob", "Date of birth", "date", required=True), F("ssn_last4", "SSN (last 4)", "ssn4", phi=True),
        F("housing_unit", "Current housing unit / cell location"), F("discharge_date", "Anticipated discharge / release date", "date")]},
    {"key": "legal", "no": 2, "phi": True, "label": "Legal & Criminal History Risk Assessment", "fields": [
        F("legal_status", "Current legal status", "multi", [["active_charges", "Active charges pending"], ["pti", "Pre-Trial Intervention (PTI)"], ["probation_parole", "Probation / parole"],
                                                            ["reentry", "Post-incarceration re-entry"], ["specialty_court", "Drug / specialty court"], ["self_referral", "Voluntary self-referral"]], True),
        F("po_name", "Probation / parole officer name"), F("po_phone", "Officer phone", "tel"), F("po_county", "Officer county"), F("po_email", "Officer email", "email"),
        F("next_court_date", "Next court date", "date"), F("jurisdiction", "Jurisdiction"), F("extradition_warrants", "Active extradition warrants?", "yesno", YN, True),
        F("violent_history", "Violent offense history (assault, robbery, weapons, DV)", "yesno", YN, True),
        F("violent_details", "Detail charges, dates and dispositions", "textarea", show_if=["violent_history", "yes"]),
        F("sexual_history", "Sexual offense history", "yesno", YN, True), F("sex_registry", "On sex offender registry?", "yesno", YN, True, hint="Disqualification check"),
        F("sexual_details", "Details", "textarea", show_if=["sexual_history", "yes"]),
        F("arson_history", "Arson / property destruction history", "yesno", YN, True), F("arson_details", "Details", "textarea", show_if=["arson_history", "yes"])]},
    {"key": "clinical", "no": 3, "phi": True, "label": "Clinical, Substance Use & Recovery History", "fields": [
        F("primary_substance", "Primary substance"), F("route", "Route of administration"), F("secondary_substance", "Secondary substance"), F("frequency", "Frequency / amount"),
        F("last_use_date", "Date of last substance use", "date"), F("drug_screen", "Drug screen at referral", "choice", [["pass", "Pass"], ["fail", "Fail"]]),
        F("substances_detected", "Substances detected", show_if=["drug_screen", "fail"]),
        F("narcan_reversals", "Number of Narcan reversals", "number"), F("od_hospitalized", "Hospitalized for overdose?", "yesno", YN), F("last_od_date", "Date of last overdose", "date"),
        F("detox_completed", "Medical detox completed?", "yesno", YN), F("residential_programs", "Residential programs completed", "textarea"),
        F("recent_facility", "Most recent treatment facility"), F("outpatient_programs", "Outpatient programs", "textarea"),
        F("mat", "Medication-assisted treatment (current)", "multi", [["suboxone", "Suboxone / Buprenorphine"], ["methadone", "Methadone"], ["vivitrol", "Vivitrol / Sublocade"], ["none", "None"]]),
        F("mat_prescriber", "Prescribing physician / clinic")]},
    {"key": "health", "no": 4, "phi": True, "label": "Mental & Physical Health Screening", "fields": [
        F("mh_diagnoses", "Mental health diagnoses", "multi", [["depression", "Depression"], ["anxiety", "Anxiety"], ["ptsd", "PTSD"], ["bipolar", "Bipolar"], ["psychosis", "Schizophrenia / psychosis"], ["tbi", "TBI"]]),
        F("mh_other", "Other diagnosis"), F("suicide_history", "History of suicidal ideation or attempts?", "yesno", YN, True),
        F("last_ideation_date", "Date of last ideation or attempt", "date", show_if=["suicide_history", "yes"]), F("psych_oversight", "Currently receiving psychiatric oversight?", "yesno", YN),
        F("medications", "Current prescription medications (one per line)", "textarea", hint="Controlled substances require PMC pre-approval."),
        F("work_capable", "Capable of 8 hours/day physical trade work?", "yesno", YN, True), F("restrictions", "Physical restrictions / lifting limits"),
        F("medical_conditions", "Medical conditions (seizures, cardiac, diabetes, Hep C, etc.)", "textarea")]},
    {"key": "vocational", "no": 5, "label": "Vocational, Educational & Financial Profiles", "fields": [
        F("education", "Highest education level", "choice", [["hs", "High School Diploma"], ["ged", "GED"], ["some_college", "Some College"], ["trade_cert", "Trade Certificate"], ["none", "None (GED needed)"]], True),
        F("trades", "Trade & vocational experience", "multi", [["construction", "Construction"], ["electrical", "Electrical"], ["plumbing", "Plumbing"], ["carpentry", "Carpentry"], ["culinary", "Culinary"], ["automotive", "Automotive"], ["hvac", "HVAC"]]),
        F("trade_other", "Other trade"),
        F("license_status", "Driver's license status", "choice", [["active", "Active"], ["suspended", "Suspended"], ["revoked", "Revoked"], ["never", "Never issued"]], True),
        F("license_state", "Issuing state"), F("license_number", "License number", phi=True),
        F("financial_ack", "Applicant verified agreement to T.E.A.'s financial model", "yesno", YN, True,
          hint="Applicant has been fully briefed: mandatory $300/week program fee ($175 Housing + $125 Case Management), mandatory $300 weekly revenue floor, and $500 paycheck savings cap into escrow.")]},
    {"key": "compliance", "no": 6, "label": "Compliance, Motivation & Platform Rules Screening", "fields": [
        F("ncn", "Non-Compliance Notice (NCN) system", "choice", AGREE, True, hint="Accountability structure: each NCN carries a $10 restitution charge, and repeated NCNs lead to PMC review and discharge."),
        F("one_hour", "\"One-Hour Rule\" responsiveness", "choice", AGREE, True, hint="Mandatory 60-minute response time to digital check-ins and staff contacts."),
        F("immersion", "6-to-10 Immersion Protocol", "choice", AGREE, True, hint="Rigorous daily schedule: trade training, labor hours, peer recovery, life skills."),
        F("screening", "Zero-tolerance substance screening", "choice", [["consents", "Consents unconditionally"], ["refuses", "Refuses / requests exceptions (disqualifying)"]], True,
          hint="Consents to unannounced urine, saliva and breathalyzer testing anytime.")]},
]
CONSENT = [
    "I, {name}, hereby authorize The Exchange Alliance (T.E.A.), its Project Management Committee (PMC), and its partner entities (The Life Foundation, Engaging Minds Services, Vision 8:28) "
    "to exchange comprehensive confidential records—including criminal history, court transcripts, probation records, medical and psychiatric histories, substance abuse treatment records, "
    "and drug test results—with referring agencies (Coastal Recovery Centers, CRCI, J. Reuben Long Detention Center, Horry County Solicitor's Office, Probation & Parole).",
    "I certify that all information provided in this questionnaire is truthful, accurate, and complete. I understand that any deliberate omission, misrepresentation, or falsification will result "
    "in immediate rejection of my application or immediate administrative discharge from T.E.A. facilities if discovered after admission. I release T.E.A. and referring agencies from all legal "
    "liability regarding information exchange.",
]
PMC = [("will.s@theexchangealliance.com", "William Smith", "Senior PMC Lead · Administration & Finance (The Life Foundation)"),
       ("heather@theexchangealliance.com", "Heather Alexander", "PMC Lead · Clinical, Recovery & Vocational (Operations Lead)"),
       ("andrew.m@theexchangealliance.com", "Andrew McDonald, J.D.", "PMC Lead · Legal, Residential & Logistics (Compliance Lead)")]

FIELDS = {s["key"]: {f["key"]: f for f in s["fields"]} for s in SECTIONS}


def is_phi(sec: str, key: str) -> bool:
    s = next(x for x in SECTIONS if x["key"] == sec)
    return bool(s.get("phi") or FIELDS[sec][key]["phi"])


def visible(sec: str, f: dict, vals: dict) -> bool:
    return not f["show_if"] or vals.get(f["show_if"][0]) == f["show_if"][1]


def missing(answers: dict) -> list:
    out = []
    for s in SECTIONS:
        vals = answers.get(s["key"]) or {}
        out += [f"{s['no']}. {f['label']}" for f in s["fields"] if f["required"] and visible(s["key"], f, vals) and vals.get(f["key"]) in (None, "", [])]
    return out


def label(sec: str, key: str, v) -> str:
    opts = dict(FIELDS[sec][key]["options"] or [])
    if isinstance(v, list):
        return ", ".join(opts.get(x, x) for x in v)
    return opts.get(v, v) if v not in (None, "") else ""
