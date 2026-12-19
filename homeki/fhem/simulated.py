"""Simulierter FHEM-Adapter ohne Netzwerkzugriff. Protokolliert jeden Aufruf."""

from __future__ import annotations

from homeki.fhem.base import FhemError, FhemTimeout


class SimulatedFhem:
    simulated = True

    def can_write(self, fhem_name: str, state: str) -> bool:
        return True

    def __init__(
        self,
        states: dict[str, str] | None = None,
        write_timeout: bool = False,
        read_timeout: bool = False,
        apply_on_timeout: bool = False,
    ) -> None:
        self.states = dict(states or {})
        self.write_timeout = write_timeout
        self.read_timeout = read_timeout
        # Simuliert den Fall, dass der Befehl trotz Timeout angekommen ist.
        self.apply_on_timeout = apply_on_timeout
        self.calls: list[tuple] = []

    @property
    def writes(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "set"]

    @property
    def reads(self) -> list[tuple]:
        return [c for c in self.calls if c[0] == "read"]

    def read_state(self, fhem_name: str) -> str:
        self.calls.append(("read", fhem_name))
        if self.read_timeout:
            raise FhemTimeout("Simulation: keine Antwort beim Lesen")
        if fhem_name not in self.states:
            raise FhemError("Simulation: Gerät unbekannt")
        return self.states[fhem_name]

    def set_state(self, fhem_name: str, state: str) -> None:
        self.calls.append(("set", fhem_name, state))
        if self.write_timeout:
            if self.apply_on_timeout:
                self.states[fhem_name] = state
            raise FhemTimeout("Simulation: keine Antwort beim Schreiben")
        if fhem_name not in self.states:
            raise FhemError("Simulation: Gerät unbekannt")
        self.states[fhem_name] = state
