"""Keep a picture of each signature that was checked, for your case file.

    python 15_save_signature_crops.py application.pdf cust-88 crops/
"""

import sys

from unforged import Unforged

document, subject, out = sys.argv[1:4]
client = Unforged()

result = client.nib.verify(document, subject=subject, save_crops=out)
for sig in result.signatures:
    print(f"page {sig.page}: {sig.decision}, saved to {sig.crop}")

png = client.nib.checks.image(result.job_id, result.item_index or 0)
print(f"{len(png)} bytes")
