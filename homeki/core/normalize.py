"""Textnormalisierung für die Absichtserkennung."""

from __future__ import annotations

import re

_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
# Zeichen, die in gesprochener Sprache nicht vorkommen, wohl aber in Shell- oder
# FHEM-Befehlen. Ihr Auftreten führt zur Ablehnung der gesamten Eingabe.
SUSPICIOUS_CHARS = frozenset(";|&$`<>{}\\\n\r")
_PUNCTUATION = re.compile(r"[.,!?:\-–—()]+")
_SPACES = re.compile(r"\s+")


def has_suspicious_chars(text: str) -> bool:
    return any(ch in SUSPICIOUS_CHARS for ch in text)


def normalize(text: str) -> str:
    """Kleinschreibung, Umlaute ersetzen, Satzzeichen entfernen, Leerraum vereinheitlichen."""
    text = text.lower().translate(_UMLAUTS)
    text = _PUNCTUATION.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def tokenize(text: str) -> list[str]:
    return normalize(text).split()
