"""Check a signature entirely on your own machine with the offline binary.

    export UNFORGED_LICENSE="$(cat nib.lic)"        # or keep it in your secrets manager
    python 20_offline_quickstart.py ./unforged-nib application.pdf card.png passport.pdf
"""

import sys

from unforged import Unforged

binary, document, *references = sys.argv[1:]

client = Unforged(mode="offline", binary=binary)
result = client.nib.verify(document, references=references)

print(f"{result.decision}  (licensed to {result.licensed_to}{', trial' if result.trial else ''})")
for sig in result.signatures:
    print(f"  page {sig.page} at {sig.box}: {sig.decision}, {sig.match_probability}")
    for score in sig.per_reference:
        print(f"    {score.ref}: {score.probability:.2f}")
