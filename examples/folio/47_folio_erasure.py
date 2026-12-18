"""Assess a request to erase someone's records, and ask for what can be erased.

    UNFORGED_API_KEY=unf_... UNFORGED_APPROVER_API_KEY=unf_... python 47_folio_erasure.py jane-okafor
"""

import os
import sys

import unforged
from unforged import Unforged

subject = sys.argv[1]
client = Unforged()
folio = client.folio

folio.classes.save("enquiries", name="Enquiries", period="1 year", start="event", reason_code="records_policy")
folio.records.file(b"Enquiry from 2019", name="enquiry-2019.txt", folder=f"people/{subject}", subject=subject,
                   retention_class="enquiries", source_system="old-crm", original_date="2019-03-01")
folio.records.file(b"Current account agreement", name="agreement.txt", folder=f"people/{subject}", subject=subject)

assessment = folio.erasure.assess(subject)
for standing, items in assessment.by_standing().items():
    print(f"{standing}: {len(items)}")
    for item in items:
        print(f"  {item.record_id}: {item.explanation}")

try:
    request = folio.erasure.request(subject, reason_code="erasure_request", reason_text="Asked by email, 3 October")
except unforged.ConflictError:
    print("nothing can be erased yet")
    sys.exit(0)

approver_key = os.environ.get("UNFORGED_APPROVER_API_KEY")
if not approver_key:
    print(f"request {request.id} is waiting for a colleague's approval")
    sys.exit(0)
done = Unforged(api_key=approver_key).folio.approvals.approve(request.id, reason_code="erasure_request")
print(f"erased {len(done.result['erased'])}, kept {len(done.result['kept'])}")
