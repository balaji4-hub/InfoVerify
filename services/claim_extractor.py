import spacy

# Load spaCy English model once at module import
try:
    nlp = spacy.load("en_core_web_sm")
except OSError:
    nlp = None

OPINION_MARKERS = (
    "i think",
    "i believe",
    "in my opinion",
    "i feel",
    "imo",
    "imho",
    "personally",
    "seems like",
    "might be",
    "maybe",
    "perhaps",
)

FACTUAL_ENTITY_LABELS = {
    "PERSON",
    "ORG",
    "GPE",
    "LOC",
    "DATE",
    "TIME",
    "PERCENT",
    "MONEY",
    "QUANTITY",
    "CARDINAL",
    "ORDINAL",
    "EVENT",
    "LAW",
    "NORP",
}


def extract_claims(text: str, max_claims: int = 10) -> list[str]:
    """
    Split text into sentences and filter out questions, filler, and opinions,
    returning only checkable factual claims.
    """
    if not text or not text.strip():
        return []

    if nlp is None:
        raise RuntimeError(
            "spaCy model 'en_core_web_sm' is not installed. "
            "Run: python -m spacy download en_core_web_sm"
        )

    doc = nlp(text)
    claims = []

    for sent in doc.sents:
        s = sent.text.strip()
        if not s:
            continue

        # Skip questions
        if s.endswith("?"):
            continue

        # Skip very short sentences
        words = [t for t in sent if not t.is_punct and not t.is_space]
        if len(words) < 5:
            continue

        lower_s = s.lower()

        # Skip explicit opinion statements
        if any(marker in lower_s for marker in OPINION_MARKERS):
            continue

        # Check for factual signals: named entities, numbers, or a declarative verb
        has_entity = any(ent.label_ in FACTUAL_ENTITY_LABELS for ent in sent.ents)
        has_number = any(tok.like_num for tok in sent)
        has_verb = any(tok.pos_ in ("VERB", "AUX") for tok in sent)

        if has_verb and (has_entity or has_number):
            claims.append(s)
        elif has_verb and len(words) >= 7:
            # Fallback for factual statements without named entities (e.g. scientific facts)
            claims.append(s)

        if len(claims) >= max_claims:
            break

    return claims
