"""Give a client a short-lived licence and save it for them. UNFORGED_MODE picks where it comes
from: your workspace online, or your licence server offline.

    python 35_give_licence.py "Leeds branch" leeds.lic 14 nib
"""

import sys

from unforged import Unforged

if len(sys.argv) < 3:
    sys.exit("usage: 35_give_licence.py <who it's for> <file to write> [days] [nib|loupe]")
for_name, out = sys.argv[1:3]
days = int(sys.argv[3]) if len(sys.argv) > 3 else None
includes = sys.argv[4] if len(sys.argv) > 4 else None

client = Unforged()
licence = client.licensing.give(for_name, days=days, includes=includes)
with open(out, "w") as fh:
    fh.write(licence.token + "\n")
print(
    f"{licence.for_name} can use it from {licence.valid_from} to {licence.valid_until} "
    f"({', '.join(licence.includes)}): {out}"
)

for given in client.licensing.licences():
    print(f"{given.status}  {given.valid_from} to {given.valid_until}  {given.for_name}")
