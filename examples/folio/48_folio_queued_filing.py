"""File a whole folder of documents through the queue, then report how each one went.

    UNFORGED_API_KEY=unf_... python 48_folio_queued_filing.py ./scans import/2026-10
"""

import os
import sys

from unforged import Unforged

source, folder = sys.argv[1:3]
filings = Unforged().folio.filings

queued = []
for name in sorted(os.listdir(source)):
    path = os.path.join(source, name)
    if os.path.isfile(path):
        queued.append(filings.queue(path, folder=folder, source_system="scanner", source_ref=name))
print(f"queued {len(queued)} documents")

for filing in filings.wait_all(queued):
    outcome = filing.record_id if filing.state == "filed" else filing.error
    print(f"{filing.name}: {filing.state} {outcome}")
