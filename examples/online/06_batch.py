"""Check many documents in one job, each against its own person, and wait for the lot.

    python 06_batch.py batch.csv

batch.csv has a header row: file,subject,reference
"""

import csv
import sys
from collections import Counter

from unforged import Unforged

with open(sys.argv[1], newline="") as fh:
    rows = list(csv.DictReader(fh))

client = Unforged()
job = client.nib.checks.create(
    [{"file": r["file"], "subject_reference": r["subject"], "reference": r["reference"]} for r in rows],
    process="loan-application",
    metadata={"batch": "2026-10"},
    wait=True,
    timeout=900,
)

print(f"job {job.job_id}: {job.status}")
for r in job.results:
    print(f"  {r.reference}: {r.decision or r.error.type}")
print(dict(Counter(r.decision or "ERROR" for r in job.results)))
