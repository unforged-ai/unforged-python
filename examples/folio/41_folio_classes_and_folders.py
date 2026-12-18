"""Set up a retention class and a folder for a matter, then file into them.

    UNFORGED_API_KEY=unf_... python 41_folio_classes_and_folders.py contract.pdf
"""

import sys

import unforged
from unforged import Unforged

document = sys.argv[1]
client = Unforged()
folio = client.folio

saved = folio.classes.save(
    "client-files",
    name="Client files",
    period="6 years",
    notice_days=30,
    reason_code="records_policy",
    reason_text="Six years after the matter closes, as our policy says",
)
if isinstance(saved, unforged.Approval):
    print(f"this change keeps records for less time, so a colleague needs to approve {saved.id}")
else:
    print(f"class {saved.id} is at version {saved.version}")

folio.folders.create("clients/okafor/m-1042", matter="M-1042", subject="okafor")
receipt = folio.records.file(document, folder="clients/okafor/m-1042", retention_class="client-files")
record = folio.records.get(receipt.record_id)
print(f"{record.path} is in matter {record.matter}, kept until {record.earliest_delete}")

for c in folio.classes.list():
    print(f"{c.id}: {c.name}, {c.period.get('n', '')} {c.period['unit']}, {c.lock}")
