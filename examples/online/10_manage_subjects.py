"""List the people you check, look at their references, and remove what you no longer need.

    python 10_manage_subjects.py cust-88
"""

import sys

from unforged import NotFoundError, Unforged

subject = sys.argv[1]
client = Unforged()

for s in client.nib.subjects.list(q="cust-"):
    print(f"{s.subject_reference}: {s.reference_count} references")

try:
    person = client.nib.subjects.get(subject)
except NotFoundError:
    sys.exit(f"{subject} isn't enrolled")

for ref in person.references:
    print(f"  {ref.ref_id} ({ref.source}), added {ref.created_at}")
    with open(f"{subject}-{ref.ref_id}.png", "wb") as fh:
        fh.write(client.nib.subjects.reference_image(subject, ref.ref_id))

if person.references:
    client.nib.subjects.delete_reference(subject, person.references[0].ref_id)

client.nib.subjects.delete(subject)
