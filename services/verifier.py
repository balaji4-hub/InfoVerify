import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer

MODEL_NAME = "cross-encoder/nli-deberta-v3-small"

_tokenizer = None
_model = None
_device = "cuda" if torch.cuda.is_available() else "cpu"


def _load_nli_model():
    global _tokenizer, _model
    if _tokenizer is None or _model is None:
        _tokenizer = AutoTokenizer.from_pretrained(MODEL_NAME)
        _model = AutoModelForSequenceClassification.from_pretrained(MODEL_NAME)
        _model.to(_device)
        _model.eval()
    return _tokenizer, _model


def verify_evidence_stance(claim_text: str, evidence_snippet: str) -> dict:
    """
    Compare an evidence snippet (premise) against a claim (hypothesis) using NLI.
    Returns stance ('supporting', 'contradicting', 'neutral') and probabilities.
    """
    tokenizer, model = _load_nli_model()

    inputs = tokenizer(
        evidence_snippet,
        claim_text,
        return_tensors="pt",
        truncation=True,
        max_length=512,
    ).to(_device)

    with torch.no_grad():
        logits = model(**inputs).logits
        probs = torch.softmax(logits, dim=-1).squeeze().tolist()

    # cross-encoder/nli-deberta-v3-small label order:
    # 0: contradiction, 1: entailment, 2: neutral
    contradiction_prob, entailment_prob, neutral_prob = probs[0], probs[1], probs[2]

    if entailment_prob >= contradiction_prob and entailment_prob >= neutral_prob:
        stance = "supporting"
    elif contradiction_prob > entailment_prob and contradiction_prob >= neutral_prob:
        stance = "contradicting"
    else:
        stance = "neutral"

    return {
        "stance": stance,
        "entailment": round(entailment_prob, 4),
        "contradiction": round(contradiction_prob, 4),
        "neutral": round(neutral_prob, 4),
    }


def compare_claim_lists(claims_a: list[str], claims_b: list[str], max_claims: int = 8) -> dict:
    """
    Compare two lists of extracted claims using NLI to highlight
    shared/aligned claims, conflicting claims, and claims unique to each side.
    """
    list_a = claims_a[:max_claims]
    list_b = claims_b[:max_claims]

    shared = []
    conflicting = []
    matched_a = set()
    matched_b = set()

    for i, claim_a in enumerate(list_a):
        best_match = None
        best_score = 0.0
        best_type = None
        best_j = None

        for j, claim_b in enumerate(list_b):
            fwd = verify_evidence_stance(claim_b, claim_a)
            rev = verify_evidence_stance(claim_a, claim_b)

            con_score = max(fwd["contradiction"], rev["contradiction"])
            ent_score = (fwd["entailment"] + rev["entailment"]) / 2.0

            if con_score >= 0.6 and con_score > ent_score and con_score > best_score:
                best_score = con_score
                best_type = "conflicting"
                best_match = claim_b
                best_j = j
            elif ent_score >= 0.45 and ent_score > best_score:
                best_score = ent_score
                best_type = "shared"
                best_match = claim_b
                best_j = j

        if best_match is not None and best_j is not None:
            entry = {
                "claim_a": claim_a,
                "claim_b": best_match,
                "score": round(best_score * 100, 1),
            }
            if best_type == "conflicting":
                conflicting.append(entry)
            else:
                shared.append(entry)
            matched_a.add(i)
            matched_b.add(best_j)

    return {
        "shared": shared,
        "conflicting": conflicting,
        "only_a": [c for i, c in enumerate(list_a) if i not in matched_a],
        "only_b": [c for j, c in enumerate(list_b) if j not in matched_b],
    }
