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
