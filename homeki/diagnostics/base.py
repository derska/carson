"""Netzdiagnose: lokale Verbindung, DNS und externe Erreichbarkeit getrennt."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class DiagnosticsResult:
    local_ok: bool
    dns_ok: bool
    # Name des Testziels -> erreichbar; None = nicht prüfbar (DNS fehlt, keine feste IP)
    targets: dict[str, bool | None] = field(default_factory=dict)
    # Router zum Internet hinter dem lokalen Gateway; None = nicht konfiguriert
    upstream_ok: bool | None = None


class DiagnosticsAdapter(Protocol):
    simulated: bool

    def run(self) -> DiagnosticsResult: ...


def summarize(result: DiagnosticsResult) -> tuple[str, str]:
    """Liefert (Status, Antworttext). Status: ok | eingeschraenkt | dns | gestoert | zugang | lokal."""
    reachable = [n for n, ok in result.targets.items() if ok is True]
    failed = [n for n, ok in result.targets.items() if ok is False]

    if not result.local_ok:
        if reachable:
            return (
                "eingeschraenkt",
                "Das Internet ist erreichbar, aber der Router antwortet nicht auf die Prüfung.",
            )
        return "lokal", "Das lokale Netz ist gestört: Der Router ist nicht erreichbar."

    if result.upstream_ok is False:
        if reachable:
            return (
                "eingeschraenkt",
                "Das Internet ist erreichbar, aber der Internet-Router antwortet nicht auf die Prüfung.",
            )
        return (
            "zugang",
            "Das lokale Netz funktioniert, aber der Internet-Router ist nicht erreichbar.",
        )

    if not result.dns_ok:
        if reachable:
            return (
                "dns",
                "Die Namensauflösung (DNS) funktioniert nicht. "
                "Das Internet selbst ist per IP-Adresse erreichbar.",
            )
        if failed:
            return (
                "gestoert",
                "Die Namensauflösung (DNS) funktioniert nicht und kein Testziel ist erreichbar. "
                "Das Internet ist vermutlich nicht verfügbar.",
            )
        return (
            "dns",
            "Die Namensauflösung (DNS) funktioniert nicht. Ob das Internet sonst erreichbar ist, "
            "kann ich ohne Testziel mit fester IP-Adresse nicht prüfen.",
        )

    # DNS funktioniert grundsätzlich: ein nicht prüfbares Ziel ist ein Fehler dieses Ziels.
    failed += [n for n, ok in result.targets.items() if ok is None]

    if not result.targets:
        return "gestoert", "Es sind keine Testziele konfiguriert; ich kann das Internet nicht prüfen."
    if not reachable:
        return "gestoert", "Kein Testziel ist erreichbar. Das Internet ist vermutlich nicht verfügbar."
    if failed:
        return (
            "eingeschraenkt",
            f"Das Internet ist erreichbar. Nur {', '.join(failed)} "
            f"{'antwortet' if len(failed) == 1 else 'antworten'} nicht.",
        )
    return "ok", "Das Internet ist erreichbar."
