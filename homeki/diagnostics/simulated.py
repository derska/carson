"""Simulierte Diagnose mit fest vorgegebenen Ergebnissen."""

from __future__ import annotations

from homeki.diagnostics.base import DiagnosticsResult


class SimulatedDiagnostics:
    simulated = True

    def __init__(self, result: DiagnosticsResult) -> None:
        self.result = result
        self.calls = 0

    def run(self) -> DiagnosticsResult:
        self.calls += 1
        return self.result
