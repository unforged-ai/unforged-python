# Unforged for Python

Check signatures with Nib and documents with Loupe, keep records in Folio, and send documents for
signing with Sig. Nib and Loupe also run offline on your own servers, and the same code works in
both modes.

```bash
pip install unforged
```

Python 3.9 or later, with no other dependencies.

## Nib: check a signature

```python
from unforged import Unforged

client = Unforged(api_key="unf_...")
client.nib.enrol("cust-88", ["signature-card.png"], source="signature_card")

result = client.nib.verify("application.pdf", subject="cust-88")
print(result.decision, result.best_match.match_probability)   # APPROVE 0.94
```

Pass `references=["card.png"]` to compare with files instead of an enrolled person, and
`target={"page": 2, "box": "applicant_signature"}` to check one place on a form. A file can be a
path, bytes, an open file or `unforged.Url("https://...")`.

## Loupe: check a statement or payslip

```python
from unforged import Declared

report = client.loupe.check(["statement.pdf"], declared=Declared(yearly_income=4_200_000))
print(report.result.verdict, report.result.top_reasons)
```

Amounts are in pence. `loupe.checks` covers the review queue, `loupe.cases` follows one applicant
over several rounds of documents, and `loupe.requests` emails them an upload link.

## Offline

```python
client = Unforged(mode="offline")   # licence from UNFORGED_LICENSE
client.nib.verify("application.pdf", references=["card.png", "passport.pdf"])
client.loupe.check(["statement.pdf"])
```

The SDK runs `unforged-nib` and `unforged-loupe` from your `PATH`, or from `binary=` and
`loupe_binary=`. Offline it never stores reference signatures: you pass them with each check, or
give `reference_source=` (a function, a dict, or a folder such as `"/secure/refs/{subject}"`) so
`subject="cust-88"` works as it does online. Loupe's queue and cases go to your local API at
`local_url=`.

| Variable | Online | Offline |
|---|---|---|
| `UNFORGED_MODE` | `hosted` (default) | `offline` |
| `UNFORGED_API_KEY` | your API key | a local key, if your local API asks for one |
| `UNFORGED_LICENSE` or `UNFORGED_LICENSE_FILE` | | the licence, or the path to it |
| `UNFORGED_NIB_BINARY`, `UNFORGED_LOUPE_BINARY` | | where the binaries are |
| `UNFORGED_LOCAL_URL` | | your local API |

A call that only works in one mode raises `NotSupportedError` and says what to use instead.

## Folio: keep records

```python
receipt = client.folio.records.file("contract.pdf", folder="clients/okafor", retention_class="client-files")
client.folio.records.download(receipt.record_id, "copies/")
big = client.folio.uploads.file("scan-archive.zip", folder="clients/okafor")   # over 50 MB
```

Folio also covers search, legal holds, retention, the ledger, erasure, exports and reasons for
opening records. Changes that protect a record less return an `Approval` for a colleague to approve.

## Sig: send for signing

```python
package = client.sig.create_package(["lease.pdf"], [{"name": "Ada Lovelace", "email": "ada@example.com"}])
if client.sig.get_package(package).completed:
    signed = client.sig.download_signed(package, package.documents[0].id)
```

## Licences for your clients

```python
licence = client.licensing.give("Leeds branch", days=14, includes=["nib"])
```

This works online, and offline through your own `unforged-licence-server`.

## Errors and webhooks

Every error is an `UnforgedError`, such as `NotFoundError`, `CheckFailedError`, `RateLimitError`
or `LicenceError`, with `code` and `detail`. Busy and rate-limited requests are retried with the
same idempotency key, so a document is never checked twice.

```python
from unforged import webhooks

event = webhooks.construct_event(raw_body, request.headers["Unforged-Signature"], secret)
```

## Examples

Each script says at the top how to run it.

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

| Loupe | |
|---|---|
| [`70_loupe_quickstart`](examples/loupe/70_loupe_quickstart.py) | Check a statement or payslip, online or offline |
| [`71_loupe_what_they_told_you`](examples/loupe/71_loupe_what_they_told_you.py) | Send what the applicant declared with their documents |
| [`72_loupe_review_queue`](examples/loupe/72_loupe_review_queue.py) | Read the summary of each check waiting for a person, and decide |
| [`73_loupe_cases`](examples/loupe/73_loupe_cases.py) | A case with rounds of documents, a request for more, and a decision |
| [`74_loupe_upload_link`](examples/loupe/74_loupe_upload_link.py) | Email an applicant a link to upload their documents |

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

To try the online examples without an account, run the stand-in API:

```bash
PYTHONPATH=src python3 -m tests.stand_in_api
export UNFORGED_BASE_URL=http://127.0.0.1:8765 UNFORGED_API_KEY=test UNFORGED_APPROVER_API_KEY=colleague
```

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -t .
```

Set `UNFORGED_TEST_BINARY`, `UNFORGED_TEST_LICENCE` and `UNFORGED_TEST_FILES` to run the offline
tests against a real `unforged-nib` as well.

## Licence

MIT (see `LICENSE`). The offline binaries come with your Unforged licence.
