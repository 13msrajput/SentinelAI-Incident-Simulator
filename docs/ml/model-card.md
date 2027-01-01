# Model card · Commerce anomaly detection

**Decision** · Flag an unusual five-second service interval for investigation. Only commerce simulation data is eligible. An alert grants no execution authority.

**Inputs** · Mean latency, error percentage, requests per second, CPU and memory. Invalid or missing values can cause abstention. Scenario names, fault timing and evaluator labels stay outside scoring. [Feature code](../../backend/app/detection/features.py)

**Fit** · 80 simulated runs split chronologically into 48 training, 16 validation and 16 test runs. The selected Isolation Forest uses seed 3419, 32 trees and 128 observations per tree. Training used 16,278 complete healthy rows. Validation selected the threshold under a 1% healthy false-positive constraint. The larger forest's higher test F1 did not change the selection.

**Held-out results** · 410 true positives, 23 false positives, 18 false negatives and 5,533 true negatives. Seven positive abstentions count as misses. Only 14 of 28 run-wide starts matched distinct injections. Adjacent rows are correlated. Sixteen test runs give limited evidence about transfer to unfamiliar behavior.

![Mean latency across training scenarios and a simulated pool exhaustion run](evidence/training-latency.png)

[Data manifest](evidence/dataset.json) · [Selection](evidence/selection.json) · [Diagnostics](evidence/diagnostics.json) · [Evaluation](evidence/experiment.json) · [Comparators](../portfolio/project-case-study.md) · [Refit](../../REPRODUCING.md#offline-experiments)
