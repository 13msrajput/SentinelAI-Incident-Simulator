# Security and operating limits

Use synthetic data and a fresh local database for evaluation. Keep secrets, access links, private reports, screenshots of accounts, raw telemetry and database copies out of version control. The example environment leaves identity disabled.

## Reporting

Do not post vulnerabilities, credentials or real incident details in a public issue. Use GitHub private vulnerability reporting only if the repository displays **Report a vulnerability**. Otherwise use an established private maintainer contact. No dedicated contact is advertised here. Include the affected version and profile, a synthetic reproduction, expected behavior and a sanitized impact description.

## Trust boundaries

- Expiring guest capabilities are workspace-scoped. Private access requires a verified issuer, audience and current membership. The server checks the role for each protected operation. Browsing another workspace or changing a run label cannot transfer authority. [Identity tests](backend/tests/test_identity.py)
- CSV, JSON, logs, notes and retrieved passages are untrusted data. Text filtering is incomplete. Never use production data to exercise redaction. [Admission and malformed inputs](backend/tests/test_hardening.py)
- The default report is deterministic. A local model can only select validated existing finding indices. It has no command interface. A cited passage can still contain bad advice. [Provider tests](backend/tests/test_report_provider.py)
- The worker checks artifact hashes, shape and schema against local pins before inference. Anyone who can change both code and pins can defeat that trust boundary. [Serving verifier](scripts/verify-serving.py)
- Only the server-defined simulator restore is executable. A dry run has no effect. Approval does not trigger release. Authority, time, revision, digest and evidence are checked again. A lost response requires a state read before retry. There is no inverse action. [Policy tests](backend/tests/test_remediation.py)
- A private operator export may contain sensitive text despite actor aliases. A guest can inspect its own history but cannot browse the private security ledger. Authorization, decision journals and audit receipts are separate checks.

## Hosting limits

Keep the full backend on loopback or in an isolated test environment. The container profile is a rehearsal. The [Alpine 3.25 security database](https://secdb.alpinelinux.org/v3.25/main.json) lists SQLite 3.54.1-r2 as the fix for CVE-2026-154739 and CVE-2026-154740. The [image recipe](Dockerfile) pins that revision. Build and scan the complete image and verify the SQLite library actually loaded by Python before any deployment.

Native Python ships its own SQLite library on Windows. The Alpine pin does not update it. Treat FTS5 exposure on the native profile as unresolved. Check the [SQLite security register](https://www.sqlite.org/cves.html) and the distributor's advisories for the specific build. Use a patched runtime for sensitive workloads. Keep evaluation data synthetic.

Additional work includes constrained-worker reliability, shared admission across workers, protected connection settings, independent visitor isolation and verified identity delivery. The static recording provides no evidence of these properties. Do not expose a development server, local inference port or database publicly.

## Local response

Stop affected listeners, isolate access, preserve relevant evidence privately and rotate exposed credentials through the issuer. Use an independently verified backup for recovery. Reproduce with synthetic fixtures and retest scope, expiry and failure behavior before resuming. Never rehearse downgrades on retained data.
