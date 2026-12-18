"""Send what the applicant told you with their documents, so Loupe checks the two agree.

    UNFORGED_API_KEY=unf_... python 71_loupe_what_they_told_you.py statement.pdf payslip.pdf
"""

import sys

from unforged import Declared, DepositSource, Unforged

client = Unforged()
declared = Declared(
    name="Maya Ellison",
    yearly_income=4_200_000,
    deposit=3_500_000,
    deposit_sources=[DepositSource("savings", 2_500_000), DepositSource("gift", 1_000_000, giver="Ruth Ellison")],
)
report = client.loupe.check(sys.argv[1:], declared=declared, applicant="APP-2291")
print(f"check {report.check_id}: {report.result.verdict}")
