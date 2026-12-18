import argparse
import json
import os
import sys
import time

# Allow importing from project root
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from services.retriever import retrieve_evidence
from services.scorer import score_claim, score_source_credibility
from services.verifier import verify_evidence_stance

LABEL_MAP = {
    "SUPPORTS": "Supported",
    "REFUTES": "Contradicted",
    "NOT ENOUGH INFO": "Insufficient Evidence",
    "Supported": "Supported",
    "Contradicted": "Contradicted",
    "Insufficient Evidence": "Insufficient Evidence",
}

BUILTIN_SAMPLE = [
    {
        "claim": "NASA launched the James Webb Space Telescope in December 2021.",
        "label": "SUPPORTS",
    },
    {
        "claim": "The Eiffel Tower is located in Berlin, Germany.",
        "label": "REFUTES",
    },
    {
        "claim": "Water boils at 100 degrees Celsius at standard atmospheric pressure.",
        "label": "SUPPORTS",
    },
    {
        "claim": "Albert Einstein won the Nobel Prize in Literature.",
        "label": "REFUTES",
    },
]


def load_dataset(filepath: str | None, limit: int) -> list[dict]:
    if not filepath:
        return BUILTIN_SAMPLE[:limit]

    items = []
    with open(filepath, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if "claim" in obj and "label" in obj:
                items.append(obj)
            if len(items) >= limit:
                break
    return items


def evaluate(dataset: list[dict]):
    y_true = []
    y_pred = []
    latencies = []

    for i, item in enumerate(dataset, start=1):
        claim_text = item["claim"]
        gold = LABEL_MAP.get(item["label"], "Insufficient Evidence")

        start = time.perf_counter()
        evidence_items = retrieve_evidence(claim_text, top_k=4)
        evaluated = []
        for ev in evidence_items:
            nli_result = verify_evidence_stance(claim_text, ev["snippet"])
            cred = score_source_credibility(ev["source_url"])
            evaluated.append(
                {
                    "credibility_score": cred,
                    "published_date": ev.get("published_date", "Unknown"),
                    "nli": nli_result,
                }
            )
        verdict_data = score_claim(evaluated)
        elapsed = time.perf_counter() - start

        pred = verdict_data["verdict"]
        if pred == "Partially Supported":
            pred = "Insufficient Evidence"

        y_true.append(gold)
        y_pred.append(pred)
        latencies.append(elapsed)
        print(f"[{i}/{len(dataset)}] Gold={gold} | Pred={pred} | {elapsed:.2f}s")

    total = len(y_true)
    correct = sum(1 for t, p in zip(y_true, y_pred) if t == p)
    accuracy = correct / total if total else 0.0
    avg_time = sum(latencies) / total if total else 0.0

    # Macro Precision, Recall, F1
    classes = ["Supported", "Contradicted", "Insufficient Evidence"]
    precisions, recalls, f1s = [], [], []
    for cls in classes:
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p == cls)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t != cls and p == cls)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == cls and p != cls)
        prec = tp / (tp + fp) if (tp + fp) else 0.0
        rec = tp / (tp + fn) if (tp + fn) else 0.0
        f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) else 0.0
        precisions.append(prec)
        recalls.append(rec)
        f1s.append(f1)

    print("\n=== InfoVerify Evaluation Summary ===")
    print(f"Samples Evaluated : {total}")
    print(f"Accuracy          : {accuracy:.4f}")
    print(f"Macro Precision   : {sum(precisions)/len(classes):.4f}")
    print(f"Macro Recall      : {sum(recalls)/len(classes):.4f}")
    print(f"Macro F1-Score    : {sum(f1s)/len(classes):.4f}")
    print(f"Avg Response Time : {avg_time:.2f}s / claim")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate InfoVerify on FEVER-style JSONL.")
    parser.add_argument("--file", type=str, default=None, help="Path to JSONL dataset")
    parser.add_argument("--limit", type=int, default=200, help="Max claims to evaluate")
    args = parser.parse_args()

    data = load_dataset(args.file, args.limit)
    evaluate(data)
