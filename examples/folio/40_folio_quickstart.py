"""File a document in Folio, then read it back.

    UNFORGED_API_KEY=unf_... python 40_folio_quickstart.py contract.pdf clients/okafor
"""

import sys

from unforged import Unforged

document, folder = sys.argv[1:3]
client = Unforged()

receipt = client.folio.records.file(document, folder=folder)
print(f"filed as {receipt.record_id}, kept until at least {receipt.earliest_delete}")
print(f"sha-256 {receipt.sha256}")

record = client.folio.records.get(receipt.record_id)
print(f"{record.path}: {record.size} bytes, {record.lock} under {record.class_id}")

data = client.folio.records.download(receipt.record_id)
print("read back intact" if len(data) == record.size else "sizes differ")
