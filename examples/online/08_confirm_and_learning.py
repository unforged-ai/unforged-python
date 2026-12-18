"""After a person reviews a FLAG and finds the signature genuine, tell us, so it can become a
reference (if learning is on). Undo learning for a subject if it went wrong.

    python 08_confirm_and_learning.py application.pdf cust-88
"""

import sys

from unforged import Decision, Unforged

document, subject = sys.argv[1:3]
client = Unforged()

result = client.nib.verify(document, subject=subject)
print(result.decision)

reviewer_says_genuine = True
if result.decision in (Decision.FLAG, Decision.APPROVE) and reviewer_says_genuine:
    c = client.nib.checks.confirm(result.job_id, result.item_index or 0)
    print(f"confirmed; learning {c.learning}")

removed = client.nib.subjects.unlearn(subject, since="2026-10-01T00:00:00Z")
print(f"unlearned {len(removed)} references")
