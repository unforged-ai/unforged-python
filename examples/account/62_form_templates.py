"""Upload a blank form with the box where it's signed, then check that box on a filled-in form.

    UNFORGED_API_KEY=unf_... python 62_form_templates.py blank-claim-form.png claim-form.pdf cust-88
"""

import sys

from unforged import Unforged

blank, filled, subject = sys.argv[1:4]
nib = Unforged().nib

template = nib.templates.create(
    "claim-form-v1", blank, {"claimant_signature": (400, 1860, 520, 200)}, name="Claim form"
)
print(f"template {template.template_id} with boxes {[b['name'] for b in template.boxes]}")

result = nib.verify(filled, subject=subject, template_id="claim-form-v1", target="box:claimant_signature")
print(f"{filled}: {result.decision}")

nib.templates.delete("claim-form-v1")
print(f"{len(nib.templates.list())} templates left")
