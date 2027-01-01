"""Score the frozen manually labeled lexical task. No model or network required."""

import json
import math
import sys
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.knowledge.library import TEMPLATE_INDEX, TEMPLATES
from app.knowledge.retrieval import rank


def measures(got, relevant):
    matches = [j for j, x in enumerate(got, 1) if x in relevant]
    dcg = sum(1 / math.log2(j + 1) for j in matches)
    ideal = sum(1 / math.log2(j + 1) for j in range(1, min(len(relevant), 3) + 1))
    return {
        "precision": len(matches) / 3,
        "recall": len(matches) / len(relevant),
        "hit": float(bool(matches)),
        "mrr": 1 / matches[0] if matches else 0,
        "ndcg": dcg / ideal,
    }


def score():
    labels = json.loads((ROOT / "docs/ai/relevance.json").read_text())
    items = [x for group in TEMPLATE_INDEX.values() for x in group]
    results = {}
    for partition in ("development", "held_out"):
        results[partition] = {}
        for method in ("tfidf", "bm25"):
            rows = []
            for question, relevant in labels[partition]:
                hits = rank(items, question, 3, method)
                faults = [TEMPLATES[h.doc_id].document.tags[0] for h in hits]
                # Document relevance credits each guide at most once, preserving rank slots.
                unique = [
                    x if x not in faults[:j] else None for j, x in enumerate(faults)
                ]
                diagnostics = [
                    x if h.section == "Diagnostic steps" else None
                    for h, x in zip(hits, faults, strict=True)
                ]
                rows.append(
                    {
                        "query": question,
                        "relevant": relevant,
                        "retrieved": faults,
                        "citations": [h.citation for h in hits],
                        "guide": measures(unique, relevant) if relevant else None,
                        "passage": measures(diagnostics, relevant)
                        if relevant
                        else None,
                    }
                )
            summary = {
                level: {
                    m: round(mean(r[level][m] for r in rows if r[level]), 4)
                    for m in ("precision", "recall", "hit", "mrr", "ndcg")
                }
                for level in ("guide", "passage")
            }
            results[partition][method] = {"summary": summary, "rows": rows}
    return results


if __name__ == "__main__":
    print(json.dumps(score(), indent=2))
