# Investigate a database slowdown

In the [recorded replay](https://sentinelai-replay.vercel.app/), seek to 01:20 in the database case. Follow the timeout from the pool metric to the failed span and the ranked dependencies. Open the cited guide. The reviewer in this recording was a script. Replay controls only navigate saved observations.

## Native walkthrough


Start with the [local setup](../../REPRODUCING.md). Use an empty disposable database. For a second visitor, repeat in a separate browser context. A demo expires in 30 minutes. Seed 42, steady traffic and database pool exhaustion are the reference case. Do not pause or use **Restore traffic** during the approval path. If the disturbance ends, start a fresh run. Check its identity before requesting a new decision.

| Step | Action or event | Check |
|---|---|---|
| 1 | Open [account access](http://127.0.0.1:5173/auth/login). | Native server ready, correct loopback address. |
| 2 | **Enter demo workspace → Open operational overview**. | Fresh authorized demo scope. The second visitor has independent state. |
| 3 | **Start traffic**. | Database healthy, simulated service measurements visible. |
| 4 | Open **Topology**, then return to Monitoring. | Eleven nodes, caller → dependency direction. A healthy graph can have insufficient incident evidence. |
| 5 | **Activate fault** with database pool exhaustion selected. | Active disturbance and degraded database. |
| 6 | Select the database and inspect pool utilization, latency and errors. | Five-second observations, linked log and trace available. |
| 7 | Compare detector score and threshold. | A crossing has an associated source metric. |
| 8 | Check **Incidents** for the current database degradation. | Distinguish another run with a similar title. |
| 9 | Return to the alert and open **Investigate this alert**. | Blast radius shows affected callers and observed states. |
| 10 | Inspect **Candidate origins**. | Database leads. Compare an alternative and its evidence. |
| 11 | Open **Error log** in the inspector. | Connection acquisition timed out. Close the evidence panel. |
| 12 | Open **Open associated trace**, select **database.request**. | Check waterfall nesting, error status and the same timeout. |
| 13 | Open the current incident, acknowledge, assign to self and move to Investigating. Choose **AI investigator → Start investigation → Generate report**. | A versioned simulator guide is retrieved for the selected snapshot. |
| 14 | Use **Inspect source** on a claim and a runbook passage. | Review the actual mode, excerpt, revision, missing evidence and uncertainty. |
| 15 | **Review simulator remediation → Dry run**. | Confirm supported policy, target database, current run, effect and unavailable rollback. |
| 16 | **Request approval → Approve**. Give a specific reason and confirm. | Approved proposal with remaining time. No restore yet. |
| 17 | **Release to executor**. Review the same target, supply a reason and confirm. | A single simulated effect enters Verifying. |
| 18 | Remain on the review. | Require three complete five-second intervals, **Succeeded** and **Recovery · Verified** together. Open the Succeeded history entry before leaving. |
| 19 | Promptly open **Response**, select the transition to Resolved and provide an evidence-based summary. | Separate resolution succeeds only with fresh incident evidence. |
| 20 | Open **Timeline** and compare **Remediation** lifecycle history. | Incident revisions and proposal states are distinct journals. |
| 21 | Write a final postmortem via Response, inspect it and use **Export JSON report** in this disposable guest only. | Check revision order, recovery event, summary and provenance. Keep the export local. |
| 22 | Reconcile recorded incident and action receipts in the controlled fixture. | Each incident revision has a corresponding security receipt. Approval, execution and verification remain distinct. Only authorized private owners or administrators can list the workspace ledger. |

The [native journeys](../../frontend/tests/browser/remediation.spec.ts) and [restart verifier](../../scripts/verify-remediation-restart.py) exercise failure and replay. For the audit check use the disposable store in read-only mode or the [authorized endpoint](../../backend/app/api/v1/identity.py) in an isolated owner fixture. Never grant a guest additional access. Public visitors can inspect recorded decisions. Concurrent hosted operation is unverified.

**Optional local inference demonstration.** Use the [installed CPU procedure](../../REPRODUCING.md#optional-inference) only on an authorized disposable private fixture. Confirm the actual model, mode, prompt version and a resolved source. Stop Ollama afterward. With the provider disabled, repeat the request and show the explicit deterministic fallback. The default guest path uses deterministic generation throughout.

## Interrupted recovery

**Peer admission.** The first automated visitor used 89 requests from admission through export. An immediate second guest from the same laptop received two request-rate 429 responses and could not open the case in the test window. Independent workspaces share the same peer rate guard. For a repeat from this machine, allow 61 seconds between demonstrations. This does not demonstrate concurrent visitor capacity.

**Measured versus recorded recovery.** On the first spaced repeat both guests resolved their incidents. The second switched to Response as soon as the measurement heading said **Recovery · Verified**. Its action remained **Verifying**. Eight incident revisions had matching receipts, but the expected ninth revision and the action success receipt were absent. No final verification POST appeared for this guest. The first guest had nine matched revisions and six action receipts.

[The review component](../../frontend/src/features/remediation/Review.tsx) can show a computed outcome while the action is still Verifying. A visible-tab effect schedules the separate verification write after 100 ms and cancels the timer on cleanup. Leaving at the first heading is consistent with the missing request. [Incident resolution](../architecture/incidents.md#lifecycle-and-operator-authority) checks fresh observations independently. Do not infer an action receipt from resolution. Keep the review open until both states are visible and check lifecycle history. If interrupted, return to the original incident and inspect the saved state. Never release again to obtain a missing verification receipt.

The final controlled repeat waited for **both** states without changing timeouts or admission. Both visitors finished with nine incident revisions matched to receipts and six action receipts each. [Aggregate evidence](../testing/evidence/m13/verification.json) includes all attempts. The early-navigation hazard remains.
