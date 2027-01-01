# When the slowest service is a symptom

[System diagrams](architecture.md) · [Inspect the database recording](https://sentinelai-replay.vercel.app/) · [Detector card](../ml/model-card.md) · [Forecast and risk cards](../ml/predictive-model-card.md)

## The engineering question

A failed checkout raises errors at several services at once. An analyst needs to decide which dependency to inspect, whether there is enough evidence to act and whether the system recovered. Those are three different decisions. A fourth question, whether the incident could have been predicted, requires a different experiment.

In a native simulator run, mean latencies for payment, inventory and database were **204.85, 200.17 and 163.27 ms**. A descending latency sort would send the investigator to payment. The [dependency evidence](../testing/evidence/m10/after/topology-1440.png) instead puts database first. It can explain both callers. Its connection acquisition timeout and failed span supply service-local evidence. An operator can inspect competing hypotheses before deciding.

This study summarizes the frozen simulator experiments. Every workload is synthetic. The example above, the replay recordings and the evaluation partitions are different observations. They must never be pooled into an accuracy estimate.

## Constraints that shaped the implementation

A single CPU worker, 8 GB of physical RAM and ₹0 additional spend favored a modular monolith. The UI advances a logical clock. Typed routes check the principal and current workspace. The worker validates event units and links, redacts text, rejects conflicting duplicates and commits telemetry, detection, forecast points and incident changes in the same advance. The state of a lost response can be checked using the run version.

A trace can expose a propagation path without a distributed cluster. The simulator supplies eleven logical services, fifteen disturbance families and steady, burst and diurnal traffic. This makes controlled counterexamples affordable. It also removes real clock skew, network backpressure and organizational boundaries. [Generator](../architecture/simulator.md) · [Transaction design](../architecture/telemetry.md)

## Detecting unusual intervals

**Unit of prediction.** Score one five-second service interval against a reference of healthy behavior. The inputs are mean latency in ms, 100 × errors / requests, requests / 5, CPU percent and memory percent. A zero denominator, impossible counts, nonfinite values or missing required signals prevent scoring. Database pool utilization provides context for investigation. It is absent from the five forest features.

**Sampling.** The [manifest](../ml/evidence/dataset.json) fixes 80 runs of 34 observations across eleven services. The 29,920 rows came from 151,648 measurements. Each block of 16 runs includes a healthy control and one injection per fault family. An offline adapter varies amplitude, ramps some onsets, adds latency jitter and removes measurements. The original simulator remains unchanged.

| Partition in time order | Whole runs | Service intervals | Decision |
|---|---:|---:|---|
| Training | 48 | 17,952 | Fit references and forests on 16,278 complete healthy rows |
| Validation | 16 | 5,984 | Maximize F1 subject to healthy point FPR ≤1%, then freeze |
| Test | 16 | 5,984 | Score once under the frozen selection and report alternatives |

Successive starts are ten simulated minutes apart. Rolling state resets per run. No service crosses partitions within the same run. A random row split would let adjacent readings of the same fault appear on both sides. The live estimator receives no label, scenario, service ID, clock, run position, operator action or log text. Label generation and scoring are separate. See [EDA](../ml/evidence/eda.json), [missingness audit](../ml/evidence/diagnostics.json) and [feature contract](../../backend/app/detection/features.py).

**Selection.** Static deviation uses healthy service statistics. Rolling z-score reacts to changes in mean and dispersion. MAD reduces outlier influence. EWMA gives recent values more weight. A sustained fault can contaminate an adaptive baseline. Isolation Forest instead uses random splits to isolate unusual combinations with short adjusted paths. The healthy-only fit can exploit joint behavior without requiring a labeled example of every fault. Simulator labels still influence threshold selection.

| Frozen method | Validation F1 | Test precision | Test recall | Test F1 |
|---|---:|---:|---:|---:|
| Static deviation | .920 | .977 | .911 | .943 |
| Rolling z-score | .146 | .429 | .077 | .131 |
| MAD | .782 | .963 | .666 | .787 |
| EWMA | .712 | .875 | .591 | .706 |
| **32 trees, subsample 128** | **.961** | .947 | .958 | .952 |
| 64 trees, subsample 256 | .958 | .988 | .939 | .963 |

[Selection lock](../ml/evidence/selection.json) · [Experiment ledger](../ml/evidence/experiment.json) · [Scoring implementation](../../backend/app/detection/artifact.py)

The larger forest won on test F1. Switching after seeing that result would reuse the test set for selection. The selected forest retained seed 3419 and threshold **0.651411228**. Its 65,946-byte numeric export matched reference float32 scores on complete test vectors. The static rule's competitive performance is a reason to retain it in future comparisons.

**Read the denominator.** Of 428 positive and 5,556 other intervals, TP/FP/FN/TN were 410/23/18/5,533. Seven of the 115 abstentions were positive and count as misses. Average precision of .990 excludes abstentions. A 2,000-resample whole-run bootstrap gave an F1 interval of .910–.976. Sixteen independent test runs limit precision, and the interval cannot describe different traffic populations.

![Precision and recall across frozen detector candidates](../ml/evidence/precision-recall.png)

**Alert burden.** Grouping service hits at most ten simulated seconds apart matched 58/58 service episodes with 22 unmatched starts. Median delay was zero and p95 five simulated seconds. Zero means same sample. Merging across services yielded 28 run-wide starts, only 14 matched distinct injections, and one of 15 injections lacked a new start. An existing alert can absorb an onset. This discrepancy motivated a separate correlation experiment.

## Ranking an origin under partial observation

[Development](../ml/evidence/investigation/development.json), [validation](../ml/evidence/investigation/validation.json) and [held-out runs](../ml/evidence/investigation/held-out.json) use 16, 16 and 32 new seeds respectively. Test comprises 9,152 service observations across 30 injected runs and two controls. The blind comparison uses a common step-12 cutoff. Later samples contribute to separate full-run grouping metrics.

1. Corroborate a hit with a failed span and interval errors, resource saturation or a consecutive hit. Join nearby services through failed spans on the same trace. Connect components over time by greatest service overlap within ten seconds.
2. Build caller → dependency edges from the declaration and scoped child/parent pairs. Reverse breadth-first traversal finds callers that a candidate could affect. A visited set bounds cycles. Potential exposure and observed degradation are displayed separately.
3. Rank each candidate using **3C + 2S + F + E + A + T − 0.75B**. C is the share of other candidates explained as callers, S saturation, F a failed span, E capped error strength, A normalized positive detector margin and T a decreasing function of delay. B penalizes an anomalous direct dependency. The [exact scoring contract](../architecture/investigation.md#correlation-and-ranking-v1) includes exemplar choice, ties and an uncertainty gap below 0.35.

| Rule at the common cutoff | Top 1 | Top 3 | Mean reciprocal rank |
|---|---:|---:|---:|
| Graph and corroboration | 30/30 | 30/30 | 1.000 |
| Largest detector score | 14/30 | 25/30 | .658 |
| Earliest anomaly | 11/30 | 30/30 | .606 |
| Largest error rate | 10/30 | 23/30 | .573 |

The two controls have no origin to rank. Across the full runs the selected grouping produced 31 starts with 30 matches and one unmatched. The ten-second detector rule on **these same runs** produced 47 starts, 26 matches and four misses. These numbers use a different cohort from the original detector result.

The weights are engineering choices. The score orders hypotheses and has no probability interpretation. The generator propagates faults through the graph the ranker sees. Removing direct label access cannot remove that structural advantage. Shared callers can merge distinct causes. Missing spans can split groups. A credible next test would withhold edges, introduce unrelated simultaneous changes and use independently adjudicated incidents. [Comparison and limitations](../ml/evidence/investigation/held-out.json)

## From evidence to an operator decision

An incident is keyed to a workspace, environment, run and opening evidence. Its snapshot preserves the ranking and source fields used at review even as retained evidence changes. Six [incident scenarios](../testing/evidence/m6-incident-evaluation.json) include a healthy control and a two-injection run. Six injections matched six incidents, with zero unmatched incidents and zero duplicate events on replay. This checks persistence and grouping on selected fixtures. Revisions order decisions that share the same wall-clock second.

A deterministic reader assembles claims from an authorized snapshot, linked measurements and immutable runbook excerpts. Search ranks 75 passages. Five development questions precede eleven answerable and two absence cases. The [retrieval evaluation](../ai/retrieval-results.json) scores guides and their exact diagnostic passages separately.

| Held-out retrieval at three | Guide recall | Guide MRR | Diagnostic passage recall | Diagnostic passage MRR |
|---|---:|---:|---:|---:|
| TF-IDF, served | .9545 | .9091 | .5000 | .4091 |
| BM25, comparator | 1.0000 | .9545 | .6364 | .4394 |

A symptom paragraph can outrank the procedure in the correct guide. The reader also resolves the leading guide's diagnostic section when available. The small authored set favors another evaluation on unseen questions before changing the default. Four [briefing cases](../ai/briefing-results.json) produced 58/58 supported, resolvable claims, including disputed and missing evidence. These checks test values and provenance. Independent human usefulness remains unmeasured.

In an earlier [six-case local trial](../testing/evidence/m7-local-qwen.json), a previous request format for Qwen 2.5 1.5B selected bounded finding indices. It surfaced the origin in 2/4 fault cases versus 4/4 for deterministic highlights. A hostile guide reached the highlights but could neither insert a nonexistent finding nor close the incident. Whole-system available memory fell to 25 MiB during the trial. [Measured result and limitations](../ai/investigations.md) support leaving local generation optional.

## Forecasting versus early warning

The [predictive dataset](../ml/evidence/outlook/manifest.json) uses 80 independent 48-interval runs split chronologically 48/16/16 with 125 seconds between runs. The first five observations lack history and the last two lack the full horizon. Each run gives 41 × 11 eligible forecast origins, hence **21,648 / 7,216 / 7,216** rows before per-target risk exclusions.

A hand-calculated unit case caught an incorrect seasonal offset in the provisional experiment. The corrected study discarded that cohort and evaluated the corrected implementation with new seeds, times and onset draws. Only [the corrected v2 experiment](../ml/evidence/outlook/manifest.json) is used here.

Each of six metric blocks holds the present value, 5/20/25-second lags, six-sample mean and population standard deviation, and change per second. A pool availability flag brings the total to 43. Non-database services have a zero pool block. A missing database gauge or broken cadence suspends scoring until the required history returns. The target asks whether a currently subthreshold service crosses 100 ms mean latency or 14 requests/s in either of the next two intervals. Each target independently excludes existing crossings.

**Forecast selection.** Choose lowest validation mean absolute error per horizon and signal. [All MAE and RMSE comparisons](../ml/evidence/outlook/evaluation.json) include persistence, six-sample mean and the previous 30-second cycle. Selected held-out MAEs follow.

| Target | Rule | +5 s | +10 s |
|---|---|---:|---:|
| Mean latency, ms | Persistence | 9.590 | 12.099 |
| Error rate, percentage points | Persistence | .677 | .943 |
| Requests/s | Previous cycle | 2.335 | 2.315 |
| CPU, percentage points | Mean | 8.752 | 8.723 |
| Memory, percentage points | Mean | 7.151 | 7.165 |
| Database pool, percentage points | Mean | 6.499 | 6.571 |

Persistence minimizes typical latency error yet misses jumps. At ten seconds its latency RMSE is 32.591 ms. Seasonal throughput benefits from a repeating burst pattern built into this generator. The pool comparison covers 656 database origins.

**Risk selection.** Compare a service frequency prior, standardized logistic regression and a depth-five tree with at least 80 examples per leaf. Require at least 1% validation Brier improvement over prevalence. For warnings, maximize validation F1 subject to precision ≥.40 and FPR ≤.04. The [selection record](../ml/evidence/outlook/selection.json) predates the test set. An ineligible warning rule is suppressed.

| Traffic release | Precision / recall | FPR | Warned onsets | 10 s / 5 s early | False openings per service-hour |
|---|---|---:|---:|---:|---:|
| outlook-1, active at .40 | .7105 / .8227 | .0527 | 310/470 | 246 / 64 | 18.96 |
| outlook-2, candidate at .65 | .7873 / .5761 | .0245 | 356/470 | 146 / 210 | 10.58 |

The default exceeded its validation FPR constraint on test. The stricter policy lost point recall and more distant warnings but reached more distinct onsets. A premature activation can absorb a later signal during the 15-second quiet period. Both releases use the same tree and therefore share Brier .05267 and expected calibration error .00823. [Frozen ledger](../ml/evidence/outlook/evaluation.json) · [Policy review](../ml/evidence/outlook/selection.json)

![Observed traffic crossing frequency by predicted risk band](../ml/evidence/outlook/reliability.svg)

**The negative result.** Neither classifier beat the latency prior on validation. Both releases suppress latency alerts and missed **58 of 58 abrupt onsets**. The selected prior had test Brier .01640 and ECE .00014 despite providing no actionable warning. Most observations were negative. A low average loss cannot demonstrate useful lead time. Evidence of a precursor would require a signal available before the disturbance, such as a measured queue trajectory. Adding the injection schedule would leak the answer.

**Lifecycle.** The release ledger pins data, selection and artifact digests. Startup checks schema and traversability. A workspace owner can validate, promote and roll back a reviewed release. A guest cannot change the pointer. Each new point preserves its release. No feedback or drift alert automatically retrains anything.

[Drift monitoring](../architecture/prediction.md) reads the latest 60 intervals, filters by active version and requires 20 eligible samples per measurement. A maximum empirical CDF gap ≥.30 at training quantiles triggers review. Once two later samples exist, a Brier increase over .05 against the pooled test reference also triggers review. These are descriptive thresholds. Serial dependence, changing service mix and gaps between quantiles limit inference.

## Can a recommendation safely fail?

The policy needs a single supported signature, a matching unambiguous leader, fresh complete measurements, an error log, a failed span and an original guide. Only after forming a hypothesis can simulator state veto a mismatched action. An operator must approve and separately release the bound proposal. The executor can only end that simulated disturbance.

The [12-case matrix](../testing/evidence/m9-evaluation.json) verifies database, CPU, memory and traffic restorations. Ambiguous latency, unsupported payment and missing evidence were denied at policy. Other cases cover rejection, expiry, pause, partial observations and failed verification. A restart test replays the release key twice for one effect. Three complete five-second observations plus incident checks support immediate recovery. Resolution remains a separate decision. No long-term stability, rollback, human response time or production MTTR improvement follows from this test.

## Reproduction and open questions

[Generate the data and refit both model families](../../REPRODUCING.md#offline-experiments) in a separate working directory. The [detection card](../ml/model-card.md) and [prediction card](../ml/predictive-model-card.md) define the populations and the decisions these results can support.

The next test for the graph ranker is a workload with missing edges and concurrent independent incidents. The next test for warnings is a signal available before onset. For deployment, measure arrival rate, queue delay and connection waits against fixed workloads before separating ingestion from reads. Multiple workers require shared admission, ordered writes and explicit evidence watermarks. See [hosting limits](../../SECURITY.md#hosting-limits).
