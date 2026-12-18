"""Offline, look a person's references up in your own systems on every check: the SDK never
stores them. Here they come from a database; a vault or your own storage works the same way.

    python 21_offline_references_from_your_database.py ./unforged-nib application.pdf cust-88
"""

import sqlite3
import sys

from unforged import Unforged

binary, document, subject = sys.argv[1:4]

db = sqlite3.connect(":memory:")
db.execute("create table signature_cards (subject text, image blob)")
with open(document, "rb") as fh:
    db.execute("insert into signature_cards values (?, ?)", (subject, fh.read()))


def references_for(subject: str):
    """Return paths, bytes or open files. An empty list means no references."""
    return [row[0] for row in db.execute("select image from signature_cards where subject = ?", (subject,))]


client = Unforged(mode="offline", binary=binary, reference_source=references_for)
result = client.nib.verify(document, subject=subject)
print(result.decision)
