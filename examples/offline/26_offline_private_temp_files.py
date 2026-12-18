"""Files you pass as bytes are copied to a private temporary file while the check runs, then
deleted. Choose where those copies go, such as an encrypted volume.

    python 26_offline_private_temp_files.py ./unforged-nib application.pdf card.png /mnt/encrypted/tmp
"""

import os
import sys

from unforged import Unforged

binary, document, card, temp_dir = sys.argv[1:5]
os.makedirs(temp_dir, exist_ok=True)

client = Unforged(mode="offline", binary=binary, temp_dir=temp_dir)
with open(document, "rb") as fh:
    result = client.nib.verify(fh.read(), references=[card])
print(result.decision, "- temp folder now holds", os.listdir(temp_dir))
