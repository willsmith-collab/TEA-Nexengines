# Brief for the hoh2life job — Resident Intake for The Exchange Alliance (TEA)

Paste this whole brief into the hoh2life job chat.

TEA already reads `GET /api/export/residents` with header `X-Export-Token` (EXPORT_TOKEN). Please add two more endpoints:

## 1. GET /api/export/intake-form  (read-only)
- Auth: header `X-Export-Token` must equal `EXPORT_TOKEN` (constant-time compare), else 401.
- Return the EXACT resident intake form hoh2life uses today (same sections, field order, labels, required flags and options), built from the real form definition so later edits show up automatically.
- Response shape:
```json
{
  "version": "string or date",
  "sections": [
    {
      "id": "personal",
      "title": "Personal Information",
      "description": "optional",
      "fields": [
        {"key": "first_name", "label": "First Name", "type": "text", "required": true,
         "placeholder": "optional", "help": "optional",
         "options": [{"value": "x", "label": "X"}]}
      ]
    }
  ]
}
```
- `type` must be one of: text, textarea, email, phone, date, number, select, radio, multiselect, checkbox, boolean.
- `options` only for select / radio / multiselect / checkbox lists. `key` = the field name hoh2life stores.
- Leave out staff-only or system fields (ids, timestamps, audit fields).

## 2. POST /api/intake/residents  (create-only)
- Auth: header `X-Export-Token` must equal a NEW env var `INTAKE_TOKEN=LWo89ufhZh_vHSWhOztU-wQZo_dIRR9q5KtlYtIxoLM` (constant-time compare), else 401. Do NOT accept EXPORT_TOKEN here.
- Body: `{"answers": {<field key>: <value>}, "source": "tea", "submitted_by": "<email>"}`
- Validate answers against the same form definition (required fields, option values). On failure return 422 with `{"detail": "<human readable message>"}`.
- Run the SAME creation logic as hoh2life's own intake submit (status, phase, intake_date, Life Pass, notifications etc.), so the resident is identical to one entered in hoh2life. Tag it `intake_source: "tea"`.
- INSERT ONLY. This endpoint must never update or delete existing records.
- Respond 201: `{"resident": {"id", "first_name", "last_name", "status", "current_phase", "intake_date"}}`
- The new resident must then appear in `GET /api/export/residents`.

Add `INTAKE_TOKEN` to backend/.env, verify on preview (401 without token, 422 on missing required field, 201 on a valid test intake, then delete that test record), and redeploy.
