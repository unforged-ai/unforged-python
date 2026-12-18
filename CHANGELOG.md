# Changelog

## Unreleased

## 0.1.0

- Loupe, online and offline: check documents, wait for the result, read and review checks,
  fraud cases with rounds, asking the applicant for more, upload links (including one for
  whoever gives part of the deposit), the fraud network, questions about a check, summaries,
  introducer figures and the overview. Everything the applicant declared can go with a check;
  amounts are in pence, `yearly_income` included.
- Offline Loupe runs `unforged-loupe check`, or talks to your local API for the queue, cases and
  reviews. An offline client no longer needs `unforged-nib` installed until you make a Nib call.
- Examples for Loupe, and a shorter README.
- Folio: files over 50 MB go up in parts with `folio.uploads.file()`. Also exports, pins,
  imports, download links, restores from the archive, folder protection and renaming, storage
  usage, residency and access grants.
- Sig: copy a package, save a draft, counts by status, and where signers go when they finish.
- Nib: images of the specimen pages and document signatures behind a signer match.
- Licences: your developer licence, and every file of a release for one platform.
- Webhooks for Folio and Sig, as for Nib, with a test delivery.
- The SDK passes the shared conformance scenarios every Unforged SDK runs.
