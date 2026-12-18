"""Open records in a protected folder, giving a reason as your organisation asks.

    UNFORGED_API_KEY=unf_... python 49_folio_reasons.py hr/confidential
"""

import sys

import unforged
from unforged import Unforged

folder = sys.argv[1]
folio = Unforged().folio

receipt = folio.records.file(b"Grievance notes", name="grievance.txt", folder=folder)

try:
    folio.records.get(receipt.record_id)
except unforged.ReasonRequiredError:
    print("opening it needs a reason")

with folio.reasons.open("internal_review", folder=folder, text="Quarterly HR file review") as reason:
    for record in folio.records.list(folder):
        opened = folio.records.get(record.id, reason=reason)
        print(f"opened {opened.path} under reason {reason.code}")

one_off = folio.records.download(receipt.record_id, reason_code="internal_review", reason_text="Checking one file")
print(f"read {len(one_off)} bytes with a one-off reason")
