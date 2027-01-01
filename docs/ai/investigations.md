# Cited investigations

The [reader](../../backend/app/knowledge/report.py) constructs findings from an authorized version of an incident. A claim names a source field or passage. Missing data remains visible. Repeating a historical report uses the captured evidence and edition, even if the current runbook changes.

## Retrieval

The [lexical ranker](../../backend/app/knowledge/retrieval.py) searches authorized passages using TF-IDF cosine similarity. BM25 is an offline comparator. [Relevance labels](relevance.json) describe synthetic operational queries. The [evaluation](retrieval-results.json) distinguishes retrieving the right guide from retrieving its diagnostic steps. A good guide match can still surface a symptom paragraph. The evaluation covers 75 passages, eleven answerable held-out queries and two absence cases. It cannot estimate performance on an organization's private runbooks.

## Highlight selection

Deterministic reporting works offline. Private operators may opt into a local selector. The adapter sends a bounded JSON representation of eligible findings, with up to two redacted excerpts as untrusted data. The output schema enumerates permitted IDs. The adapter rejects duplicates, unsupported IDs, incomplete responses and tool calls. It accepts one to three existing highlights. It cannot add a claim, mutate a procedure or execute remediation.

The public adapter identifies its schema-only request as `schema-selection-v1`. Earlier local measurements used a different request format. The [six historical fixtures](../testing/evidence/m7-local-qwen.json) used a pinned Qwen2.5 1.5B CPU model. It highlighted the origin in two of four fault cases, compared with four of four for the deterministic path. A hostile passage influenced selection. The attempted state change had no effect. Available system memory fell to 25 MiB. Those measurements do not establish the quality or resource use of this adapter.

[Four briefing fixtures](briefing-results.json) check 58 claims against their sources. [Negative tests](../../backend/tests/test_report_provider.py) cover permission, truncation, injection, redaction and output validation. A valid citation establishes where a claim came from. An operator still needs to evaluate its advice.
