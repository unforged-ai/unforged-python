"""Did these people sign these documents? No enrolment: each person's specimens come with the check.

    python 11_signer_match.py
"""

from unforged import Unforged

client = Unforged()
match = client.nib.signer_match(
    {
        "Jane Okafor": ["jane-driving-licence.jpg", {"file": "jane-capture-form.pdf", "kind": "wet"}],
        "Sam Okafor": [{"file": "sam-passport.pdf", "kind": "id"}],
    },
    ["contract.pdf", "transfer.pdf"],
    reference="matter-4471",
)

print(match.status)
for person in match.people:
    print(person["label"], person.get("signed"))
if match.unmatched:
    print("signatures that look like neither:", match.unmatched)
