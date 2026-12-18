"""Check files you already hold in memory: bytes from a database, or an open stream.

    python 05_bytes_and_streams.py application.pdf card.png
"""

import io
import sys

from unforged import Unforged

document_path, card_path = sys.argv[1:3]

with open(document_path, "rb") as fh:
    document_bytes = fh.read()

client = Unforged()
with open(card_path, "rb") as card:
    result = client.nib.verify(document_bytes, references=[card])
print(f"from bytes: {result.decision}")

stream = io.BytesIO(document_bytes)
result = client.nib.verify(stream, references=[card_path])
print(f"from a stream: {result.decision}")
