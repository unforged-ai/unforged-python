"""Keep one record for longer, and ask to delete another early, with a colleague's approval.

    UNFORGED_API_KEY=unf_... UNFORGED_APPROVER_API_KEY=unf_... python 45_folio_retention_and_early_delete.py
"""

import os
from datetime import date

from unforged import Unforged

client = Unforged()
records = client.folio.records

keep = records.file(b"Board minutes, March", name="minutes-march.txt", folder="board")
until = date(keep.earliest_delete.year + 5, 12, 31)
change = records.extend_retention(keep.record_id, until, reason_code="regulator", reason_text="Inquiry may run on")
print(f"minutes-march.txt now kept until {change.earliest_delete}")

duplicate = records.file(b"Board minutes, March (copy)", name="minutes-march-copy.txt", folder="board")
request = records.request_early_delete(duplicate.record_id, reason_code="duplicate", reason_text="Scanned twice")
print(f"asked to delete the copy early: request {request.id} is {request.state}")

approver_key = os.environ.get("UNFORGED_APPROVER_API_KEY")
if approver_key:
    done = Unforged(api_key=approver_key).folio.approvals.approve(request.id, reason_code="duplicate")
    print(f"a colleague approved it, so the copy is deleted ({done.state})")
else:
    print("a colleague can approve it from the dashboard")
