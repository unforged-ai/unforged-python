"""Issue a narrower API key for a backend, revoke it, and read what changed in the audit log.

    UNFORGED_API_KEY=unf_... python 66_api_keys_and_audit.py
"""

from itertools import islice

from unforged import Unforged

platform = Unforged().platform

key = platform.keys.create("reporting", ["nib:checks:read"])
print(f"issued {key.display_prefix}…; store the key now, it's shown only once")

for k in platform.keys.list():
    print(f"{k.name}: {', '.join(k.permissions)} {'active' if k.active else 'revoked'}")

platform.keys.revoke(key)

for entry in islice(platform.audit(), 10):
    print(f"{entry.at} {entry.action} {entry.target or ''}")
