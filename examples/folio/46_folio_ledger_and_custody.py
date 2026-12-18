"""Read the ledger, print a record's custody report, and check its bytes are the ones filed.

    UNFORGED_API_KEY=unf_... python 46_folio_ledger_and_custody.py contract.pdf
"""

import sys
from itertools import islice

from unforged import Unforged

document = sys.argv[1]
folio = Unforged().folio

receipt = folio.records.file(document, folder="custody-demo")
folio.records.get(receipt.record_id)

report = folio.records.custody(receipt.record_id)
print(f"custody of {report.folder}/{report.name}")
for event in report.events:
    why = f" because {event.reason_code}" if event.reason_code else ""
    print(f"  {event.at:%Y-%m-%d %H:%M} {event.action}{why}")
print(f"integrity: {report.integrity.result}")

check = folio.records.check_integrity(receipt.record_id)
print(f"checked again just now: {check.result}")

print("latest ledger entries about records:")
for event in islice(folio.ledger.list(action="record."), 5):
    print(f"  #{event.seq} {event.action} {event.target}")
