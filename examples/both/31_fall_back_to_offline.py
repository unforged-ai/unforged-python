"""Use the API, and fall back to the offline binary when the network is down.

    UNFORGED_API_KEY=unf_... UNFORGED_NIB_BINARY=./unforged-nib UNFORGED_LICENSE="$(cat nib.lic)" \
        python 31_fall_back_to_offline.py application.pdf card.png
"""

import sys

import unforged
from unforged import Unforged

document, *references = sys.argv[1:]

online = Unforged(max_retries=1, timeout=10)
offline = Unforged(mode="offline")

try:
    result = online.nib.verify(document, references=references)
except (unforged.APIConnectionError, unforged.ServerError):
    result = offline.nib.verify(document, references=references)
print(result.decision, "offline" if result.licensed_to else "online")
