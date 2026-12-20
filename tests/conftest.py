from __future__ import annotations

import socket
from dataclasses import replace
from pathlib import Path

import pytest

from homeki.config import Config, load_config
from homeki.core.assistant import Assistant
from homeki.diagnostics.base import DiagnosticsResult
from homeki.diagnostics.simulated import SimulatedDiagnostics
from homeki.fhem.simulated import SimulatedFhem
from homeki.qwen.simulated import SimulatedQwen

ROOT = Path(__file__).resolve().parent.parent
WZ = "SIM_Licht_Wohnzimmer"
KU = "SIM_Licht_Kueche"


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Jeder Netzwerkversuch in Tests ist ein Fehler."""

    def guard(*args, **kwargs):
        raise AssertionError("Netzwerkzugriff in Tests ist nicht erlaubt")

    real_connect = socket.socket.connect

    def connect(self, address):
        # Lokale Unix-Sockets (Dienst-Tests) sind erlaubt, TCP/UDP nicht.
        if self.family == socket.AF_UNIX:
            return real_connect(self, address)
        guard()

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket, "create_connection", guard)
    monkeypatch.setattr(socket, "getaddrinfo", guard)


@pytest.fixture
def cfg() -> Config:
    loaded = load_config(ROOT / "config.example.yaml")
    # Ohne Wartezeit: genau ein Nachlesen nach dem Schalten.
    return replace(loaded, fhem=replace(loaded.fhem, confirm_timeout_s=0.0))


class Harness:
    def __init__(self, cfg: Config, **kw) -> None:
        self.fhem = SimulatedFhem(
            {WZ: "off", KU: "off"},
            write_timeout=kw.get("write_timeout", False),
            read_timeout=kw.get("read_timeout", False),
            apply_on_timeout=kw.get("apply_on_timeout", False),
        )
        self.diag = SimulatedDiagnostics(
            kw.get("diag", DiagnosticsResult(True, True, {"a": True, "b": True, "c": True}))
        )
        self.qwen = SimulatedQwen(available=kw.get("qwen_available", False))
        self.assistant = Assistant(cfg, self.fhem, self.diag, self.qwen)

    def say(self, text: str, confidence: float = 1.0):
        return self.assistant.handle(text, confidence=confidence)


@pytest.fixture
def make(cfg):
    def factory(**kw) -> Harness:
        return Harness(cfg, **kw)

    return factory
