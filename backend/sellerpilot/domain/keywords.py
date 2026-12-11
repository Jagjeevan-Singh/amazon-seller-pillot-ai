"""Evidence labels and deterministic local language analysis."""
from collections import Counter
from datetime import date
from math import log, sqrt

from sellerpilot.domain.negation import contains, normalized

STOP = {"and", "for", "with", "the", "of", "in", "to", "a", "an", "best"}
INTENTS = {
    "Informational": {"recipe", "how", "benefits", "meaning", "क्या", "कैसे"},
    "Transactional": {"buy", "price", "pack", "order", "online", "खरीदें", "कीमत"},
    "Comparative": {"vs", "reviews", "review", "compare", "best"},
}


def tokens(text):
    return {word for word in normalized(text).split() if word not in STOP}


def intent(term, brands):
    if any(contains(term, brand) for brand in brands):
        return "Branded navigation"
    for label, markers in INTENTS.items():
        if markers & set(term.split()):
            return label
    return "Product discovery"


def vectors(corpus):
    sets = [tokens(text) for text in corpus]
    frequency = Counter(word for words in sets for word in words)
    output = []
    for words in sets:
        weights = {word: log((len(sets) + 1) / (frequency[word] + 1)) + 1 for word in words}
        norm = sqrt(sum(w * w for w in weights.values())) or 1
        output.append({word: val / norm for word, val in weights.items()})
    return output


def analyze(entries, product, brands, listing, embeddings=None):
    terms = sorted(entries)
    lexical = vectors([product, *terms])
    reference = lexical[0]
    listing_text = normalized(listing)
    groups = []
    result = {}
    for index, term in enumerate(terms, 1):
        vector = lexical[index]
        similarity = sum(value * reference.get(word, 0) for word, value in vector.items())
        if embeddings:
            similarity = .5 * similarity + .5 * max(0, sum(a * b for a, b in zip(embeddings[0], embeddings[index])))
        group = next((group for group, leader in groups if sum(v * leader.get(w, 0) for w, v in vector.items()) >= .45), None)
        if group is None:
            group = term
            groups.append((group, vector))
        coverage = None if not listing_text else "Exact phrase" if contains(listing_text, term) else (
            "All words" if tokens(term) and tokens(term) <= tokens(listing_text) else "Missing")
        result[term] = {"cluster": group, "intent": intent(term, brands),
                        "branded": any(contains(term, brand) for brand in brands) if brands else None,
                        "relevance": round(100 * min(1, similarity)) if reference else None,
                        "listing_coverage": coverage}
    return result


def long_tail(entries, product, attributes):
    vocabulary = tokens(product)
    output = {}
    for term in entries:
        if not tokens(term) & vocabulary or len(term.split()) < 2:
            continue
        for attribute in attributes:
            attr = normalized(attribute)
            if attr and not contains(term, attr):
                phrase = (attr + " " + term).strip()
                if len(phrase) <= 80 and len(phrase.split()) <= 10 and phrase not in entries:
                    output[phrase] = term
            if len(output) >= 12:
                return output
    return output


def evidence(value, source, start: date | None = None, end: date | None = None, confidence="Reported",
             references=()):
    return {"value": value, "source": source, "start": start, "end": end,
            "confidence": confidence if value is not None else "Unavailable",
            "references": list(references)[:30]}
