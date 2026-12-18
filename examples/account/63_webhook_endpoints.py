"""Add a webhook endpoint, look over its deliveries, send a failed one again, and roll its secret.

    UNFORGED_API_KEY=unf_... python 63_webhook_endpoints.py https://hooks.example.com/unforged
"""

import sys

from unforged import Unforged

url = sys.argv[1]
webhooks = Unforged().nib.webhooks

endpoint = webhooks.create(url, ["job.completed", "job.failed"])
print(f"endpoint {endpoint.id}; keep its secret safe, it's shown only once")

for delivery in webhooks.deliveries(endpoint):
    print(f"{delivery.event_type} attempt {delivery.attempt}: {delivery.status} {delivery.response_status or ''}")
    if not delivery.succeeded:
        webhooks.redeliver(endpoint, delivery)
        print("  sent again")

rolled = webhooks.roll_secret(endpoint)
print("rolled the secret; update your receiver" if rolled.secret != endpoint.secret else "unchanged")

for w in webhooks.list():
    print(f"{w.id}: {w.url} {w.events}")
