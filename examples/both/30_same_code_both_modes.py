"""One function, run against the API or the offline binary by setting UNFORGED_MODE.

    UNFORGED_API_KEY=unf_... python 30_same_code_both_modes.py application.pdf card.png
    UNFORGED_MODE=offline UNFORGED_NIB_BINARY=./unforged-nib UNFORGED_LICENSE="$(cat nib.lic)" \
        python 30_same_code_both_modes.py application.pdf card.png
"""

import sys

from unforged import Unforged


def check(client: Unforged, document: str, references: list) -> str:
    result = client.nib.verify(document, references=references, reference="APP-1042")
    return f"{result.decision} ({client.mode}, model {result.model})"


if __name__ == "__main__":
    print(check(Unforged(), sys.argv[1], sys.argv[2:]))
