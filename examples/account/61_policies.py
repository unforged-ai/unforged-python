"""Save a stricter decision policy and check a document with it.

    UNFORGED_API_KEY=unf_... python 61_policies.py application.pdf cust-88
"""

import sys

from unforged import Unforged

document, subject = sys.argv[1:3]
nib = Unforged().nib

policy = nib.policies.save("strict", approve_threshold=0.9, fail_threshold=0.3, auto_threshold=0.75)
print(f"saved {policy.id}")
for p in nib.policies.list():
    print(f"{p.id}: approve from {p.approve_threshold}, fail below {p.fail_threshold}")

result = nib.verify(document, subject=subject, policy="strict")
print(f"{document} under strict: {result.decision}")
