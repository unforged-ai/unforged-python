"""Give your end-user app a short-lived token for one check, so your API key stays on your server.

    UNFORGED_API_KEY=unf_... python 60_sessions_for_your_app.py cust-88
"""

import sys

from unforged import Unforged

subject = sys.argv[1]
sessions = Unforged().nib.sessions

session = sessions.create(subject, ttl_seconds=300)
print(f"session {session.id} for {session.subject_reference}, until {session.expires_at}")
print("hand session.token to the app; it works for one check")

sessions.revoke(session)
print("revoked")
