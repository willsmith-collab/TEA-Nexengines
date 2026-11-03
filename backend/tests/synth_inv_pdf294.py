import sys
sys.path.insert(0, "/app/backend")
import io
import pypdfium2 as pdfium
from finance_engine.invoice_pdf import invoice_pdf

remit = {"legal_name": "The Learning Institute for Empowerment, LLC", "address": "7433 Springside Drive", "city_state_zip": "Myrtle Beach, SC 29588",
         "ein": "92-1652917", "entity_type": "South Carolina LLC", "phone": "843-555-0100", "email": "x@y.org", "instructions": "Pay by check or ACH. " * 12}
inv = {"invoice_number": "SYNTH", "vendor_name": "Synthetic", "invoice_date": "2026-11-09", "period_start": "2026-11-02", "period_end": "2026-11-08",
       "status": "approved", "total_amount": 1, "paid_amount": 0, "balance_due": 1}
for n in (int(a) for a in sys.argv[1:]):
    rows = [{"resident_id": str(i), "name": f"Resident Number {i} Longername-Hyphenated Jr.", "item": "", "reg_hours": 40.0, "ot_hours": 2.5 if i % 2 else 0,
             "rate": 14.0, "total": 612.5} for i in range(n)]
    data = invoice_pdf(inv, rows, remit)
    doc = pdfium.PdfDocument(data)
    print(n, "pages", len(doc))
    for p in range(len(doc)):
        doc[p].render(scale=1).to_pil().save(f"/tmp/synth_{n}_{p}.png")
