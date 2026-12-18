"""Go through the checks waiting for a person, read the summary and record a decision.

    UNFORGED_API_KEY=unf_... python 72_loupe_review_queue.py
"""

from unforged import Unforged

client = Unforged()
for check in client.loupe.checks.list(limit=20):
    if check.review or check.result is None or check.result.approved:
        continue
    summary = client.loupe.summary(check.id)
    if summary:
        print(f"{check.id}: {summary.wrong}")
    client.loupe.review(check.id, "fraud", "Balances don't follow from the transactions")
    print(f"{check.id}: marked as fraud")
