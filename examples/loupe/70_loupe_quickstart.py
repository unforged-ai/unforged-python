"""Check a bank statement or payslip with Loupe and see what it found. Works online or offline.

    UNFORGED_API_KEY=unf_... python 70_loupe_quickstart.py statement.pdf
    UNFORGED_MODE=offline python 70_loupe_quickstart.py statement.pdf
"""

import sys

from unforged import Unforged

client = Unforged()
report = client.loupe.check(sys.argv[1:])

print("approved" if report.result.approved else f"{report.result.verdict}: look at it before you go on")
for reason in report.result.top_reasons:
    print(f"  {reason}")
