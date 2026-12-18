"""What needs looking at today: requests to approve, holds, and records nearing their end.

    UNFORGED_API_KEY=unf_... python 50_folio_needs_attention.py
"""

from unforged import Unforged

folio = Unforged().folio

standing = folio.standing()
if not standing.ready:
    print("Folio is still being set up; try again in a minute or two")
if standing.state != "good":
    print(f"your account is {standing.state}; access is suspended from {standing.suspends_on}")

counts = folio.attention()
print(f"{counts.records_held} records kept")
print(f"{counts.pending_approvals} requests waiting for you, {counts.my_pending_requests} of yours waiting")
print(f"{counts.active_holds} legal holds")
print(f"{counts.retention_due_30_days} records reach their end date in the next 30 days")

for request in folio.approvals.list(whose="others"):
    print(f"to decide: {request.action} {request.target} ({request.request_code}), lapses {request.expires_at:%d %b}")
