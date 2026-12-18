"""Check the signature on a document, then keep the document with its result in Folio.

    UNFORGED_API_KEY=unf_... python 42_folio_file_a_checked_document.py application.pdf cust-88
"""

import sys

from unforged import Unforged

document, subject = sys.argv[1:3]
client = Unforged()

result = client.nib.verify(document, subject=subject)
print(f"{document}: {result.decision}")

receipt = client.folio.records.file_from_check(result, folder=f"applications/{subject}", subject=subject)
record = client.folio.records.get(receipt.record_id)
print(f"filed {record.path} with its check result ({record.nib_verdict})")
