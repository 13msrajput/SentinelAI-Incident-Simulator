# Model card · Short-horizon prediction

**Use** · Compare forecasts with later simulated observations and flag traffic pressure for operator review. Warnings never trigger model changes or a restore.

**Data** · Eighty whole runs of 48 intervals, split chronologically 48/16/16. Five history intervals and two future intervals are unavailable as forecast origins. This leaves 21,648 training and 7,216 validation and test examples each before target-specific exclusions. Features use measurements available at scoring time. The test partition is generated after validation selection.

| Pressure policy | Threshold | Precision | Recall | False-positive rate | Warned onsets |
|---|---:|---:|---:|---:|---:|
| outlook-1 | 0.40 | .7105 | .8227 | .0527 | 310/470 |
| outlook-2 | 0.65 | .7873 | .5761 | .0245 | 356/470 |

Both policies share the same fitted tree. The default exceeded its validation false-positive constraint on test. The quiet period changes how point warnings map to distinct onsets. The stricter policy warned on more onsets with lower point recall. Both releases missed all 58 abrupt latency onsets. Neither latency classifier beat the prior in validation. Good aggregate calibration cannot supply a missing precursor.

The registry checks pinned JSON before use. Workspace owners can validate, promote and roll back a release. A guest has read-only registry access. Drift indicators depend on the observed service mix and limited history. [Live monitoring](../architecture/prediction.md)

[Split manifest](evidence/outlook/manifest.json) · [Selection](evidence/outlook/selection.json) · [Evaluation ledger](evidence/outlook/evaluation.json) · [Reliability](evidence/outlook/reliability.svg) · [Refit and rescore](../../REPRODUCING.md#offline-experiments)
