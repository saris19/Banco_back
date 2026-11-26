"""Duplicate-topic detection.

Lightweight TF-IDF + cosine similarity implemented with the standard
library only, tuned for Spanish text (accent folding, stop words and a
naive plural stemmer). It compares a candidate idea against every topic
already in the bank so professors don't publish near-duplicates and
students can check whether their own idea is already taken.
"""
import math
import re
import unicodedata
from collections import Counter

SPANISH_STOPWORDS = {
    "a", "al", "algo", "ante", "antes", "aplicacion", "aplicaciones", "asi", "bajo", "base",
    "cada", "como", "con", "contra", "cual", "cuando", "de", "del", "desde", "donde", "dos",
    "e", "el", "ella", "en", "entre", "es", "esa", "ese", "esta", "este", "esto", "estos",
    "fin", "forma", "ha", "hacia", "hasta", "la", "las", "le", "lo", "los", "mas", "mediante",
    "muy", "ni", "no", "o", "otro", "para", "pero", "por", "proyecto", "que", "se", "segun",
    "ser", "si", "sin", "sistema", "sobre", "son", "su", "sus", "tambien", "tiene", "toda",
    "todo", "tras", "u", "un", "una", "uno", "unos", "uso", "y", "ya", "desarrollo",
    "propuesta", "trabajo", "estudio", "the", "of", "and", "for", "to", "in",
}

# Thresholds used by the business rules.
WARNING_THRESHOLD = 0.35   # show "similar topic" warning
BLOCKING_THRESHOLD = 0.75  # treat as duplicate


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.lower())
    return "".join(ch for ch in text if not unicodedata.combining(ch))


def stem(token: str) -> str:
    """Very small Spanish stemmer: collapses common plural/gender endings."""
    for suffix in ("ciones", "cion", "es", "s", "a", "o"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)]
    return token


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", normalize(text))
    return [stem(w) for w in words if len(w) > 2 and w not in SPANISH_STOPWORDS]
