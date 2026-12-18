"""What can go wrong, and what to do about each. Busy and rate-limited requests are already
retried for you (with the same idempotency key, so nothing is checked twice).

    python 13_handling_errors.py application.pdf cust-88
"""

import sys

import unforged
from unforged import Unforged

document, subject = sys.argv[1:3]
client = Unforged(max_retries=3, timeout=30)

try:
    result = client.nib.verify(document, subject=subject, timeout=120)
    print(result.decision)
except unforged.NotFoundError:
    print(f"{subject} has no references yet: enrol some first")
except unforged.CheckFailedError as e:
    print(f"couldn't check this document ({e.type}): {e.detail}")
except unforged.CheckTimeoutError as e:
    print(f"still running; collect it later with checks.wait({e.job_id!r})")
except unforged.InvalidRequestError as e:
    print(f"the request needs fixing: {e.detail}")
except unforged.AuthenticationError:
    print("the API key is missing or wrong")
except unforged.PermissionDeniedError as e:
    print(f"this key can't do that: {e.detail}")
except unforged.BillingRequiredError:
    print("checks need billing set up on the organisation")
except unforged.RateLimitError as e:
    print(f"slow down; try again in {e.retry_after or 'a few'} seconds")
except unforged.APIConnectionError:
    print("couldn't reach Unforged; check the network")
except unforged.APIError as e:
    print(f"something else went wrong: {e} (quote request {e.request_id} if you contact us)")
