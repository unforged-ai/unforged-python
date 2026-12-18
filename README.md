# Unforged for Python

Check signatures with Nib from Python, through our API or entirely on your own servers with the
offline binary, and keep your records in Folio for as long as you need to. Nib's code runs the
same either way, so you can build against the API and move to offline (or back) by changing one
setting.

```bash
pip install unforged
```

It needs Python 3.9 or later and nothing else.

## Check a signature

```python
from unforged import Unforged

client = Unforged(api_key="unf_...")

client.nib.enrol("cust-88", ["signature-card.png"], source="signature_card")

result = client.nib.verify("application.pdf", subject="cust-88", reference="APP-1042")
print(result.decision)                      # APPROVE, FLAG, FAILED …
print(result.best_match.match_probability)  # 0.94
for reason in result.best_match.reasons:
    print(reason)
```

`verify` waits for the answer. You can compare against reference files instead of an enrolled
person with `references=["card.png", "passport.pdf"]`, and point at one place on a form with
`target={"page": 2, "box": "applicant_signature"}` or `target={"page": 1, "bbox": [x, y, w, h]}`.

Files can be paths, bytes, open files, or URLs from your allowlist (`unforged.Url("https://…")`).

## Run it offline

With the `unforged-nib` binary and your licence from the delivery pack:

```python
# the licence comes from UNFORGED_LICENSE
client = Unforged(mode="offline", binary="/opt/unforged/unforged-nib")  # or on your PATH

result = client.nib.verify("application.pdf", references=["card.png", "passport.pdf"])
```

The licence can live wherever you keep secrets: put the contents of `nib.lic` in the
`UNFORGED_LICENSE` environment variable, or pass `licence=` with either the file's path or its
contents.

Offline, the SDK never keeps reference signatures anywhere: you hand them over for each check,
as paths, bytes, open files or a folder, from wherever you already hold them. Anything you
pass as bytes is written to a private temporary file for the moment the check runs, then
deleted; `temp_dir=` puts those files somewhere of your choosing, such as an encrypted volume.

If your code checks against a person (`subject="cust-88"`), tell the client how to find their
references in your own systems with `reference_source`, and the same call works online and
offline:

```python
def references_for(subject):
    return vault.signature_cards(subject)   # paths, bytes or open files

client = Unforged(mode="offline", reference_source=references_for)
client.nib.verify("application.pdf", subject="cust-88")
```

`reference_source` can also be a dict of `{subject: files}`, or a folder with `{subject}` in
its path (`"/secure/references/{subject}"`), which the SDK only ever reads. Adding or removing
references (`enrol`, `subjects`) is online only.

```python
lic = client.nib.licence()
print(lic.customer, lic.term_end)
```

To switch without touching code, set the environment instead:

| Variable | Online | Offline |
|---|---|---|
| `UNFORGED_MODE` | `hosted` (the default) | `offline` |
| `UNFORGED_API_KEY` | your API key | |
| `UNFORGED_REGION` | optional: your region, as your API host names it | |
| `UNFORGED_NIB_BINARY` | | path to `unforged-nib` |
| `UNFORGED_LICENSE` | | the licence itself, the text inside `nib.lic` |
| `UNFORGED_LICENSE_FILE` | | or the path to `nib.lic` |
| `UNFORGED_REFERENCE_SOURCE` | | optional: a folder with `{subject}` in its path |

A few things differ between the two. Online, `policy` names one of your saved policies;
offline it's a policy JSON file or a dict. Offline reads local files only, so download anything
at a URL first. Usage figures, check history, confirmations and signer match are online only,
and finding every signature in a batch of documents (`extract_signatures`) is offline only. A
call that isn't available raises `NotSupportedError` with what to do instead.

## Batches and history (online)

```python
job = client.nib.checks.create(
    [
        {"file": "app-1041.pdf", "subject_reference": "cust-88", "reference": "APP-1041"},
        {"file": "app-1042.pdf", "subject_reference": "cust-91", "reference": "APP-1042"},
    ],
    process="loan-application",
)
job = client.nib.checks.wait(job.job_id)
for r in job.results:
    print(r.reference, r.decision)

for item in client.nib.checks.items(decision="FLAG", since="2026-10-01T00:00:00Z"):
    print(item.job_id, item.reference)

client.nib.checks.confirm(job.job_id, 0)   # a genuine signature, which may become a reference
print(client.nib.usage().estimated_charge)
```

Did these people sign these documents?

```python
match = client.nib.signer_match(
    {"Jane Okafor": ["jane-licence.jpg"], "Sam Okafor": ["sam-passport.pdf"]},
    ["contract.pdf", "transfer.pdf"],
)
```

## Keep records in Folio (online)

Folio keeps the documents you file, unchanged, for as long as their retention class says, and
records every look and every change in a ledger you can read.

```python
receipt = client.folio.records.file("contract.pdf", folder="clients/okafor", retention_class="client-files")
print(receipt.record_id, receipt.earliest_delete)

record = client.folio.records.get(receipt.record_id)
client.folio.records.download(receipt.record_id, "copies/")   # checked against its receipt as it arrives

for r in client.folio.records.list("clients", recursive=True):
    print(r.path, r.earliest_delete)

for hit in client.folio.search('"notice period"', content=True, folder="clients"):
    print(hit.record.path, hit.pages)
```

Filing the same document under the same folder and name twice gives you the same receipt, so a
retry never files twice. A document checked with Nib can go straight in with its result:
`client.folio.records.file_from_check(result, folder="applications")`. For a big batch,
`client.folio.filings.queue(...)` takes each file straight away and `filings.wait_all(...)`
tells you how each went.

Where your organisation asks for a reason before records are opened, give one for a whole folder
while you work through it, or for a single look:

```python
with client.folio.reasons.open("internal_review", folder="hr/cases") as reason:
    client.folio.records.get(record_id, reason=reason)

client.folio.records.download(record_id, reason_code="internal_review", reason_text="Year-end check")
```

Changes carry a reason too (`reason_code=`, `reason_text=`), and the ones that protect a record
less need a second person: releasing a legal hold, deleting early, erasing someone's records,
moving out of a protected folder, or a retention class that keeps things for less time. Those
calls return an `Approval`, which a colleague approves or refuses with their own key:

```python
hold = client.folio.holds.place(matter="M-1042", reason_code="litigation", reason_text="Claim 2026-114")
request = client.folio.holds.request_release(hold, reason_code="settled")

colleague.folio.approvals.approve(request.id, reason_code="settled")
```

| Area | |
|---|---|
| `folio.records` | `file`, `file_from_check`, `list`, `get`, `download`, `move`, `extend_retention`, `request_early_delete`, `custody`, `check_integrity` |
| `folio.filings` | `queue`, `get`, `wait`, `wait_all` |
| `folio.reasons` | `open`, `end` |
| `folio.holds` | `place`, `list`, `request_release` |
| `folio.approvals` | `list`, `approve`, `refuse` |
| `folio.classes` | `list`, `get`, `save`, `preview_extension`, `request_extension` |
| `folio.folders` | `list`, `create` |
| `folio.ledger` | `list`, `page`, `activity` |
| `folio.erasure` | `assess`, `request` |
| `folio.webhooks` | `list`, `create`, `delete` |
| `folio` | `search`, `attention`, `standing` |

Folio works online only.

## Send documents for signing with sig (online)

sig is in beta, so ask us to switch it on for your organisation first.

```python
package = client.sig.create_package(
    ["lease.pdf"],
    [{"name": "Ada Lovelace", "email": "ada@example.com"}],
    title="Lease for 4 Harbour Row",
)

package = client.sig.get_package(package)
if package.completed:
    for doc in package.documents:
        open(f"signed-{doc.name}", "wb").write(client.sig.download_signed(package, doc.id))
    open("certificate.pdf", "wb").write(client.sig.download_certificate(package))
```

Pass `send=False` to keep a package as a draft, then `client.sig.send_package(package)` when it's ready. `remind`, `void_package` and `correct_signer` handle the rest, `check_copy` tells you whether a signed copy has changed since, and `client.sig.webhooks` lets us tell you when people view, sign or decline.

## Settings, keys and status (online)

```python
client.nib.policies.save("strict", approve_threshold=0.9, fail_threshold=0.3, auto_threshold=0.75)
client.nib.templates.create("claim-v1", "blank-claim.png", {"claimant_signature": (400, 1860, 520, 200)})
endpoint = client.nib.webhooks.create("https://hooks.example.com/unforged", ["job.completed"])
session = client.nib.sessions.create("cust-88")         # a one-check token for your app

key = client.platform.keys.create("reporting", ["nib:checks:read"])
for entry in client.platform.audit(action="key.*"):
    print(entry.at, entry.action)
```

| Area | |
|---|---|
| `nib.sessions` | `create`, `revoke` |
| `nib.policies` | `list`, `get`, `save` |
| `nib.templates` | `list`, `get`, `create`, `delete` |
| `nib.webhooks` | `list`, `create`, `delete`, `roll_secret`, `deliveries`, `redeliver` |
| `nib.settings` | `history`, `set_history`, `learning`, `set_learning` |
| `nib.bucket_keys` | `list`, `create`, `revoke` |
| `nib.checks` | also `specimen_image` for a signer match |
| `platform.keys` | `list`, `create`, `revoke` |
| `platform` | `audit`, `health`, `ready`, `versions` |

A key's, webhook's or session's secret is in the object you get back when it's made, and only
then, so store it straight away.

## Licences for your own clients

If your plan lets you give your clients short-lived licences, the same call gives one from your
workspace online, or from your own licence server with no network at all:

```python
licence = client.licensing.give("Leeds branch", days=14, includes=["nib"])
with open("leeds.lic", "w") as fh:
    fh.write(licence.token)
```

Leave out the days and it runs for 30, or for the longest you may give if that's shorter. Leave
out what it includes and it gets everything you're allowed to give. `from_="2026-12-01"` starts it
on a later day. `licences()` lists the ones you've given either way.

Online, you can also read your main licence (`main_licence()`, or `master()` with its text), look
one licence up with `licence(id)`, revoke one so it stops counting towards your limit, make a
`download_link(id, version, platform)` your client opens to get the binaries for their licence,
and see what you can download with `releases()` and `release_file(version, name)`.

Offline, the client runs `unforged-licence-server`, from `licence_server_binary=`,
`UNFORGED_LICENCE_SERVER_BINARY` or your `PATH`. Give it the server's pass and your main licence,
as files or their contents, and nothing needs loading on that machine, which suits a container:

```python
client = Unforged(
    mode="offline",
    licence_server_pass="/run/secrets/server.lic",
    licence_server_main_licence="/run/secrets/licence.lic",
)
status = client.licensing.status()
if not status.ready:
    print(status.message)
```

Or load them once with `load("server.lic")` and `load("licence.lic")`, and use
`licence_server_state_dir=` to choose where the server keeps what it has loaded. `test(licence)`
tells you what any Unforged licence is and whether it works on that computer today. A licence your
server gave works offline until its last day, so it can't be revoked: give shorter ones instead.

## Errors

Every error is an `UnforgedError`. The ones you're most likely to handle:

| Error | When |
|---|---|
| `NotFoundError` | No such check, subject, reference or record, or no references to compare with (online or offline) |
| `CheckFailedError` | The document couldn't be checked; `type` and `detail` say why |
| `AuthenticationError`, `PermissionDeniedError` | The key is wrong, or can't do this |
| `RateLimitError` | Too many requests, or the month's checks are used up |
| `LicenceError`, `NotLicensedError` | Offline: the licence is missing or expired, or doesn't cover this |
| `InvalidRequestError` | The request can't be used, such as a licence for more days than you may give |
| `CheckTimeoutError` | The check is still running; `job_id` finds it later |
| `ReasonRequiredError` | Opening this record needs a reason |
| `ConflictError` | The change isn't possible now: a record under a hold, a Locked record, or your own request to approve |
| `IntegrityError` | A downloaded document didn't match its receipt, so it wasn't kept; try again |

Busy and rate-limited requests are retried for you, with the same idempotency key, so a retry
never checks a document twice.

## Webhooks

```python
from unforged import webhooks

event = webhooks.construct_event(raw_body, request.headers["Unforged-Signature"], secret)
if event.type == "job.completed":
    ...
```

Pass the body exactly as it arrived. We may send an event more than once, so skip an
`event.id` you've already handled. Folio's events (`folio.record.filed`, `folio.hold.applied`,
`folio.hold.released`, `folio.record.disposed`, `folio.integrity.alert`) are signed the same
way, so one receiver takes both. Add Folio's endpoints with `client.folio.webhooks.create(url, events)`
and Nib's with `client.nib.webhooks.create(url, events)`.

## Examples

[`examples/`](examples/) has a runnable script for each common job. Each one says at the top how
to run it.

| Online | |
|---|---|
| [`01_quickstart`](examples/online/01_quickstart.py) | Enrol someone's references, then check a document |
| [`02_reference_files_per_check`](examples/online/02_reference_files_per_check.py) | Check against files you pass, without enrolling anyone |
| [`03_forms_and_targets`](examples/online/03_forms_and_targets.py) | Check one box on a form, or an exact region |
| [`04_files_from_urls`](examples/online/04_files_from_urls.py) | Documents and references fetched from your storage |
| [`05_bytes_and_streams`](examples/online/05_bytes_and_streams.py) | Files held in memory or in your database |
| [`06_batch`](examples/online/06_batch.py) | A CSV of documents in one job |
| [`07_submit_now_collect_later`](examples/online/07_submit_now_collect_later.py) | Send a big job and collect the results later |
| [`08_confirm_and_learning`](examples/online/08_confirm_and_learning.py) | Confirm a reviewed signature as genuine, or undo learning |
| [`09_history_and_usage`](examples/online/09_history_and_usage.py) | Past checks, counts and this month's charge |
| [`10_manage_subjects`](examples/online/10_manage_subjects.py) | List, inspect and delete people and references |
| [`11_signer_match`](examples/online/11_signer_match.py) | Did these people sign these documents? |
| [`12_webhook_receiver`](examples/online/12_webhook_receiver.py) | Receive results as webhooks and check they're from us |
| [`13_handling_errors`](examples/online/13_handling_errors.py) | Every error, and what to do about it |
| [`14_regions_versions_child_orgs`](examples/online/14_regions_versions_child_orgs.py) | Your region's host, an API version, a child organisation |
| [`15_save_signature_crops`](examples/online/15_save_signature_crops.py) | Keep a picture of each signature checked |

| Offline | |
|---|---|
| [`20_offline_quickstart`](examples/offline/20_offline_quickstart.py) | Check a signature on your own machine |
| [`21_offline_references_from_your_database`](examples/offline/21_offline_references_from_your_database.py) | Look references up in your own database on each check |
| [`22_offline_references_from_a_folder`](examples/offline/22_offline_references_from_a_folder.py) | Read references from a folder you keep |
| [`23_offline_extract_signatures`](examples/offline/23_offline_extract_signatures.py) | Find and save every signature in a batch of documents |
| [`24_offline_licence`](examples/offline/24_offline_licence.py) | Check the licence and act on its notices |
| [`25_offline_policy`](examples/offline/25_offline_policy.py) | Your own decision policy, with AUTO_APPROVE |
| [`26_offline_private_temp_files`](examples/offline/26_offline_private_temp_files.py) | Choose where temporary copies of in-memory files go |

| Either | |
|---|---|
| [`30_same_code_both_modes`](examples/both/30_same_code_both_modes.py) | One function, online or offline by a setting |
| [`31_fall_back_to_offline`](examples/both/31_fall_back_to_offline.py) | Use the API, and the binary when the network is down |
| [`32_upload_endpoint`](examples/both/32_upload_endpoint.py) | A web endpoint that checks an uploaded document |
| [`33_folder_to_csv_report`](examples/both/33_folder_to_csv_report.py) | A folder of documents to a CSV report |
| [`34_route_by_decision`](examples/both/34_route_by_decision.py) | Pass, review or stop, by decision |
| [`35_give_licence`](examples/both/35_give_licence.py) | Give a client a short-lived licence and save it for them |

| Folio | |
|---|---|
| [`40_folio_quickstart`](examples/folio/40_folio_quickstart.py) | File a document and read it back |
| [`41_folio_classes_and_folders`](examples/folio/41_folio_classes_and_folders.py) | A retention class and a matter's folder, then file into them |
| [`42_folio_file_a_checked_document`](examples/folio/42_folio_file_a_checked_document.py) | Check a signature, then keep the document with its result |
| [`43_folio_list_and_search`](examples/folio/43_folio_list_and_search.py) | List a folder, find by name, search inside documents |
| [`44_folio_legal_hold`](examples/folio/44_folio_legal_hold.py) | Place a legal hold and release it with a colleague |
| [`45_folio_retention_and_early_delete`](examples/folio/45_folio_retention_and_early_delete.py) | Keep a record longer, or delete a copy early with approval |
| [`46_folio_ledger_and_custody`](examples/folio/46_folio_ledger_and_custody.py) | The ledger, a custody report and an integrity check |
| [`47_folio_erasure`](examples/folio/47_folio_erasure.py) | Assess and carry out a request to erase someone's records |
| [`48_folio_queued_filing`](examples/folio/48_folio_queued_filing.py) | File a whole folder through the queue |
| [`49_folio_reasons`](examples/folio/49_folio_reasons.py) | Give a reason to open records in a protected folder |
| [`50_folio_needs_attention`](examples/folio/50_folio_needs_attention.py) | Requests to approve, holds, and records nearing their end |
| [`51_folio_webhooks`](examples/folio/51_folio_webhooks.py) | Add an endpoint for Folio's events, list them, and delete one |

| Account | |
|---|---|
| [`60_sessions_for_your_app`](examples/account/60_sessions_for_your_app.py) | A one-check token for your end-user app |
| [`61_policies`](examples/account/61_policies.py) | Save a stricter policy and check with it |
| [`62_form_templates`](examples/account/62_form_templates.py) | Upload a form template and check its signature box |
| [`63_webhook_endpoints`](examples/account/63_webhook_endpoints.py) | Add an endpoint, resend a failed delivery, roll its secret |
| [`64_history_and_learning_settings`](examples/account/64_history_and_learning_settings.py) | How long history is kept, and learning from confirmations |
| [`65_bucket_keys`](examples/account/65_bucket_keys.py) | Access keys for your document bucket |
| [`66_api_keys_and_audit`](examples/account/66_api_keys_and_audit.py) | Issue and revoke an API key, and read the audit log |
| [`67_api_status`](examples/account/67_api_status.py) | Whether the API is up, and its versions |

The Folio examples that need a second person read a colleague's key from
`UNFORGED_APPROVER_API_KEY`; without it, they leave the request for a colleague to approve.

To try the online ones without an account, start the stand-in API in another terminal, which
gives made-up answers:

```bash
PYTHONPATH=src python3 -m tests.stand_in_api
export UNFORGED_BASE_URL=http://127.0.0.1:8765 UNFORGED_API_KEY=test UNFORGED_APPROVER_API_KEY=colleague
```

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t .
```

The tests run against a stand-in API and a stand-in binary, and run every example. To run the offline ones against a
real `unforged-nib` too, set `UNFORGED_TEST_BINARY`, `UNFORGED_TEST_LICENCE` (a licence file)
and `UNFORGED_TEST_FILES` (the test kit's `files/` folder). To run the licence ones against a real
`unforged-licence-server`, set `UNFORGED_TEST_LICENCE_SERVER`, with `UNFORGED_TEST_SERVER_PASS` and
`UNFORGED_TEST_MAIN_LICENCE` to give licences.

## Licence

The SDK is under the MIT licence (see `LICENSE`). The offline binaries and their models come with
your Unforged licence, not this one.
