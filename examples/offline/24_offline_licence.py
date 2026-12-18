"""Check the offline licence before a run, and act on its notices (such as a term ending soon).

    python 24_offline_licence.py ./unforged-nib
"""

import sys
import warnings

import unforged
from unforged import Unforged

client = Unforged(mode="offline", binary=sys.argv[1])

try:
    with warnings.catch_warnings(record=True) as notices:
        warnings.simplefilter("always", unforged.LicenceNotice)
        lic = client.nib.licence()
except unforged.LicenceError as e:
    sys.exit(f"the licence isn't usable: {e}")

print(f"{'trial' if lic.trial else 'licence'} for {lic.customer}: {lic.term_start} to {lic.term_end}")
print(f"can run: {', '.join(lic.commands)}")
for n in notices:
    print(f"notice: {n.message}")
