"""Check documents we fetch from your own storage, by URL (the host must be on your allowlist).

    python 04_files_from_urls.py https://files.example.com/app-1041.pdf cust-88
"""

import sys

from unforged import Unforged, Url

url, subject = sys.argv[1:3]
client = Unforged()

result = client.nib.verify(Url(url), subject=subject)
print(result.decision)

client.nib.subjects.enrol(subject, {"card-2019": Url("https://files.example.com/cards/88.png")})
