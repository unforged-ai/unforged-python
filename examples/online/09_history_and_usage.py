"""Look back over past checks, and see this month's usage and charge.

    python 09_history_and_usage.py
"""

from unforged import Unforged

client = Unforged()

print("recent jobs:")
for i, job in enumerate(client.nib.checks.list()):
    print(f"  {job.job_id}  {job.status}  {job.items} items")
    if i == 9:
        break

print("flagged or failed this month:")
for item in client.nib.checks.items(decision="FLAG,FAILED", since="2026-10-01T00:00:00Z"):
    print(f"  {item.reference or item.file}: {item.decision} ({item.subject_reference})")

print("counts:", client.nib.checks.summary(since="2026-10-01T00:00:00Z"))

usage = client.nib.usage()
print(f"{usage.checks} checks, {usage.billable_checks} billable, about {usage.estimated_charge} {usage.currency.upper()}")
