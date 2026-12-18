"""Send a large job without waiting, keep its id, and pick up the results later.

    python 07_submit_now_collect_later.py submit doc1.pdf doc2.pdf ...   # prints a job id
    python 07_submit_now_collect_later.py collect <job id>
"""

import sys

from unforged import CheckTimeoutError, Unforged

client = Unforged()
command, *rest = sys.argv[1:]

if command == "submit":
    job = client.nib.checks.create(
        [{"file": f, "subject_reference": "cust-88"} for f in rest],
        job_id=f"nightly-{len(rest)}-docs",
    )
    print(job.job_id)
else:
    job_id = rest[0]
    try:
        job = client.nib.checks.wait(job_id, timeout=60)
    except CheckTimeoutError:
        print(f"{job_id} is still running; try again later")
        sys.exit(0)
    for r in client.nib.checks.results(job_id):
        print(r.item_index, r.decision)
