"""Enrol someone's reference signatures once, then check a document against them.

    UNFORGED_API_KEY=unf_... python 01_quickstart.py cust-88 signature-card.png application.pdf
"""

import sys

from unforged import Unforged

subject, card, document = sys.argv[1:4]

client = Unforged()

enrolment = client.nib.enrol(subject, [card], source="signature_card")
for ref in enrolment.references:
    print(f"reference {ref.ref_id}: {ref.status}" + (f" ({ref.detail})" if ref.detail else ""))

result = client.nib.verify(document, subject=subject)
print(f"{document}: {result.decision}")
if result.best_match:
    print(f"  match probability {result.best_match.match_probability:.2f}")
    for reason in result.best_match.reasons:
        print(f"  {reason}")
