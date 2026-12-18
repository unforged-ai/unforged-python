"""Open a case for an applicant, add their documents round by round and decide.

    UNFORGED_API_KEY=unf_... python 73_loupe_cases.py statement.pdf new-statement.pdf
"""

import sys

from unforged import Unforged

first, second = sys.argv[1:3]
cases = Unforged().loupe.cases

case = cases.open("Maya Ellison", "mortgages", reference="APP-2291")
cases.add_round(case.id, [first])
for s in cases.suggestions(case.id):
    print(f"you could ask for {s.ask}: {s.why}")
ask = cases.ask_for_more(case.id, ["three_months_statements"], note="The last three months, please", send=False)
print(f"send them this link: {ask.url}")
cases.add_round(case.id, [second], replaces=[(1, 0)])
case = cases.review(case.id, "genuine", "The new statements all add up")
print(f"case {case.id}: {case.status} after {len(case.rounds)} rounds")
