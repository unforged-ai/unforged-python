"""Hear from Folio when a record is filed or a hold changes, then tidy up an endpoint you no longer need.

    UNFORGED_API_KEY=unf_... python 51_folio_webhooks.py https://hooks.example.com/folio
"""

import sys

from unforged import Unforged

url = sys.argv[1]
webhooks = Unforged().folio.webhooks

endpoint = webhooks.create(url, ["folio.record.filed", "folio.hold.applied", "folio.hold.released"])
print(f"endpoint {endpoint.id}; keep its secret safe, it's shown only once")

for w in webhooks.list():
    print(f"{w.id}: {w.url} {', '.join(w.events)}")

webhooks.delete(endpoint)
print(f"{len(webhooks.list())} folio endpoints left")
