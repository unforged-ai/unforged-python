"""Pin the API host, the API version, and act for one of your child organisations.

    python 14_regions_versions_child_orgs.py
"""

import os

from unforged import Unforged

client = Unforged(region=os.environ.get("UNFORGED_REGION"))
print(client.base_url)

pinned = Unforged(api_version="2026-10-05")

child = Unforged(org=os.environ.get("CHILD_ORG_ID", "org_child_example"))

for c in (client, pinned, child):
    print(c, c.nib.usage().checks)
