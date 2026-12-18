"""Use your own decision policy offline, and let clear matches through as AUTO_APPROVE.

    python 25_offline_policy.py ./unforged-nib application.pdf card.png
"""

import sys

from unforged import Unforged

binary, document, card = sys.argv[1:4]

client = Unforged(mode="offline", binary=binary, auto_approve=True)

result = client.nib.verify(document, references=[card], policy={"name": "strict"})
print(result.decision, result.policy)
