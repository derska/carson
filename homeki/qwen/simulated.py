"""Simulierter Qwen-Adapter ohne Netzwerkzugriff."""

from __future__ import annotations

from homeki.qwen.base import QwenUnavailable


class SimulatedQwen:
    simulated = True

    def __init__(self, available: bool = False, answer: str = "Das ist eine simulierte Antwort.") -> None:
        self.available = available
        self.answer = answer
        self.calls: list[str] = []

    def ask(self, question: str, timeout_s: float) -> str:
        self.calls.append(question)
        if not self.available:
            raise QwenUnavailable("Simulation: Qwen ist ausgeschaltet")
        return self.answer
