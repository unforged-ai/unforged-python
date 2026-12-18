"""Offline, read each person's references from a folder you already keep (the SDK only reads it).

    python 22_offline_references_from_a_folder.py ./unforged-nib application.pdf cust-88 /secure/references

expects /secure/references/cust-88/ to hold that person's reference files.
"""

import os
import sys

from unforged import NotFoundError, Unforged

binary, document, subject, root = sys.argv[1:5]

client = Unforged(
    mode="offline",
    binary=binary,
    reference_source=os.path.join(root, "{subject}"),
)
try:
    print(client.nib.verify(document, subject=subject).decision)
except NotFoundError:
    print(f"no references for {subject} under {root}")

print(client.nib.verify(document, references=os.path.join(root, subject)).decision)
