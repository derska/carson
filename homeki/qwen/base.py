"""Schnittstelle zum Qwen-Rechner für allgemeine Fragen.

Antworten von Qwen sind reiner Text für die Ausgabe. Sie werden nie als Befehl
interpretiert; Qwen erhält keine Schaltrechte.
"""

from __future__ import annotations

from typing import Protocol


class QwenUnavailable(Exception):
    """Qwen ist ausgeschaltet, nicht erreichbar oder hat das Zeitlimit überschritten."""


class QwenAdapter(Protocol):
    simulated: bool

    def ask(self, question: str, timeout_s: float) -> str: ...
