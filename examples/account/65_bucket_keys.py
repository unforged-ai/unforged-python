"""Issue an access key for dropping documents into your bucket, then list and revoke keys.

    UNFORGED_API_KEY=unf_... python 65_bucket_keys.py
"""

import time

from unforged import Unforged

keys = Unforged().nib.bucket_keys

key = keys.create()
while key is None:
    print("setting up access to your bucket; asking again shortly")
    time.sleep(1)
    key = keys.create()
print(f"issued {key.access_key_id}; store its secret now, it's shown only once")

for k in keys.list():
    note = " (needs reissuing)" if k.reissue_required else ""
    print(f"{k.access_key_id}: {k.status}{note}")

keys.revoke(key)
print(f"revoked {key.access_key_id}")
