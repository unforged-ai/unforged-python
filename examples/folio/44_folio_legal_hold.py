"""Place a legal hold on a matter's folder, then release it with a colleague's approval.

    UNFORGED_API_KEY=unf_... UNFORGED_APPROVER_API_KEY=unf_... python 44_folio_legal_hold.py clients/okafor

Releasing a hold takes two people, so the approval runs with a colleague's key. Without
UNFORGED_APPROVER_API_KEY the request waits for them in the dashboard.
"""

import os
import sys

from unforged import Unforged

folder = sys.argv[1]
client = Unforged()

client.folio.records.file(b"Letter before claim", name="letter-before-claim.txt", folder=folder)
hold = client.folio.holds.place(folder=folder, reason_code="litigation", reason_text="Claim 2026-114")
print(f"hold {hold.id} covers {hold.records_covered} records in {folder}")

request = client.folio.holds.request_release(hold, reason_code="settled", reason_text="Settled 12 October")
print(f"asked to release it: request {request.id} is {request.state}")

approver_key = os.environ.get("UNFORGED_APPROVER_API_KEY")
if not approver_key:
    print("a colleague can approve it from the dashboard")
    sys.exit(0)

colleague = Unforged(api_key=approver_key)
done = colleague.folio.approvals.approve(request.id, reason_code="settled", reason_text="Checked the settlement")
print(f"approved: hold released ({done.state})")
print(f"active holds now: {len(client.folio.holds.list())}")
