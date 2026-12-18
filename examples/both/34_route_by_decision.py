"""Turn a decision into what your process does next: pass, send to a person, or stop.

    python 34_route_by_decision.py application.pdf cust-88
"""

import sys

from unforged import Decision, Unforged, Verification


def next_step(result: Verification) -> str:
    if result.decision in Decision.APPROVED:
        return "continue"
    if result.decision == Decision.FLAG:
        flags = result.best_match.flags if result.best_match else []
        return "review" + (f" ({', '.join(flags)})" if flags else "")
    if result.decision == Decision.FAILED:
        return "stop and investigate"
    return "ask for a clearer copy"


document, subject = sys.argv[1:3]
client = Unforged()
result = client.nib.verify(document, subject=subject)
print(f"{result.decision}: {next_step(result)}")
