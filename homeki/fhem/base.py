"""Schnittstelle zu FHEM.

Adapter erhalten ausschließlich FHEM-Namen aus der Konfiguration und Zielzustände
aus der festen Liste ALLOWED_ACTIONS. Sie bauen niemals Befehle aus freiem Text.
"""

from __future__ import annotations

from typing import Protocol


class FhemError(Exception):
    """FHEM hat mit einem Fehler geantwortet oder ist nicht erreichbar."""


class FhemTimeout(FhemError):
    """FHEM hat innerhalb des Zeitlimits nicht geantwortet."""


class FhemAdapter(Protocol):
    simulated: bool

    def can_write(self, fhem_name: str, state: str) -> bool:
        """Ob dieser Schreibzugriff freigegeben ist. Bei False wird er gar nicht erst versucht."""
        ...

    def read_state(self, fhem_name: str) -> str:
        """Aktuellen Zustand lesen, z. B. 'on' oder 'off'."""
        ...

    def set_state(self, fhem_name: str, state: str) -> None:
        """Zielzustand setzen. Wirft FhemTimeout, wenn keine Antwort kommt."""
        ...
