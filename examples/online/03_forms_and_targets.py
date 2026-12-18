"""Point the check at one place on a form: a box on a saved template, or exact coordinates.

    python 03_forms_and_targets.py claim-form.pdf cust-88
"""

import sys

from unforged import Unforged

document, subject = sys.argv[1:3]
client = Unforged()

by_box = client.nib.verify(
    document,
    subject=subject,
    template_id="claim-form-v3",
    target={"page": 1, "box": "claimant_signature"},
)
print(f"claimant box: {by_box.decision}")

by_region = client.nib.verify(document, subject=subject, target="2:412,1880,498,160")
print(f"page 2 region: {by_region.decision}")
