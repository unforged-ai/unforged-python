"""Send an applicant a link to upload their documents, and check them when they arrive.

    UNFORGED_API_KEY=unf_... python 74_loupe_upload_link.py maya@example.com
"""

import sys

from unforged import Unforged

client = Unforged()
link = client.loupe.requests.create(
    "Maya Ellison", applicant_email=sys.argv[1], asks=["three_months_statements", "latest_payslip"], days=7
)
print(f"sent {link.url}")
