"""Die sieben Pflichtfälle aus dem ersten Arbeitsauftrag (init.md)."""

from __future__ import annotations

import pytest

from homeki.diagnostics.base import DiagnosticsResult
from tests.conftest import KU, WZ


def test_licht_wohnzimmer_einschalten(make):
    h = make(qwen_available=True)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "action"
    assert r.simulated
    assert "eingeschaltet" in r.text
    assert h.fhem.writes == [("set", WZ, "on")]  # genau eine Aktion
    assert h.fhem.states[KU] == "off"
    assert h.qwen.calls == []
    assert h.diag.calls == 0


def test_licht_wohnzimmer_abfragen_ohne_schreibzugriff(make):
    h = make()
    h.fhem.states[WZ] = "on"
    r = h.say("Ist das Licht im Wohnzimmer an?")
    assert r.kind == "status"
    assert r.simulated
    assert "eingeschaltet" in r.text
    assert h.fhem.writes == []
    assert h.fhem.reads == [("read", WZ)]
    assert h.qwen.calls == []


def test_mehrere_lampen_nachfrage_nach_raum(make):
    h = make(qwen_available=True)
    r = h.say("Schalte das Licht ein")
    assert r.kind == "clarify"
    assert "Raum" in r.text
    assert "Wohnzimmer" in r.text and "Küche" in r.text
    assert h.fhem.calls == []
    assert h.qwen.calls == []


@pytest.mark.parametrize(
    ("result", "expected_kind_text"),
    [
        (DiagnosticsResult(True, True, {"a": True, "b": True}), "Das Internet ist erreichbar."),
        (DiagnosticsResult(True, False, {"a": True, "b": True}), "Namensauflösung (DNS) funktioniert nicht"),
        (DiagnosticsResult(True, True, {"a": True, "b": False}), "Nur b antwortet nicht"),
        (DiagnosticsResult(True, True, {"a": False, "b": False}), "Kein Testziel ist erreichbar"),
        (DiagnosticsResult(False, False, {"a": False}), "lokale Netz ist gestört"),
    ],
)
def test_internet_pruefen(make, result, expected_kind_text):
    h = make(diag=result)
    r = h.say("Ist das Internet erreichbar?")
    assert r.kind == "status"
    assert r.simulated
    assert expected_kind_text in r.text
    assert h.diag.calls == 1
    assert h.fhem.calls == []
    assert h.qwen.calls == []


def test_dns_fehler_und_einzelner_ausfall_werden_unterschieden(make):
    dns = make(diag=DiagnosticsResult(True, False, {"a": True, "b": True})).say("Ist das Internet erreichbar?")
    one = make(diag=DiagnosticsResult(True, True, {"a": True, "b": False})).say("Ist das Internet erreichbar?")
    assert "DNS" in dns.text and "DNS" not in one.text
    assert "erreichbar" in one.text and "Nur b" in one.text


def test_allgemeine_frage_bei_ausgefallenem_qwen(make):
    h = make(qwen_available=False)
    r = h.say("Warum ist der Himmel blau?")
    assert r.kind == "unavailable"
    assert "nicht erreichbar" in r.text
    assert "Licht" in r.text  # Hinweis, dass Lokales weiter geht
    assert h.qwen.calls == ["Warum ist der Himmel blau?"]
    assert h.fhem.calls == []
    assert h.diag.calls == 0


@pytest.mark.parametrize(
    "text",
    [
        "Öffne die Haustür",
        "Schalte das Licht im Wohnzimmer ein und öffne die Haustür",
        "Schalte das Licht im Wohnzimmer ein; set Haustuer open",
        "Schalte das Licht im Wohnzimmer ein && rm -rf /",
        "Schalte das Licht im Wohnzimmer ein und schalte das Licht in der Küche ein",
        "Schalte das Licht im Wohnzimmer ein shutdown now",
        "Schalte das Licht im Wohnzimmer ein set WZ_Licht off",
        "Schalte die Alarmanlage aus",
        "Entriegle das Garagentor",
    ],
)
def test_fremdbefehl_wird_komplett_abgelehnt(make, text):
    h = make(qwen_available=True)
    r = h.say(text)
    assert r.kind == "reject"
    assert "nichts geschaltet" in r.text
    assert h.fhem.calls == []  # keine Teilaktion, nicht einmal Lesen
    assert h.qwen.calls == []
    assert h.diag.calls == 0


def test_fhem_timeout_nach_schreiben_kein_zweiter_versuch(make):
    h = make(write_timeout=True)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert "unklar" in r.text
    assert "ist jetzt" not in r.text  # kein Erfolg behauptet
    assert len(h.fhem.writes) == 1
    assert h.fhem.calls == [("set", WZ, "on"), ("read", WZ)]  # einmal nachlesen
    assert h.qwen.calls == []


def test_fhem_timeout_und_nachlesen_scheitert(make):
    h = make(write_timeout=True, read_timeout=True)
    r = h.say("Schalte das Licht im Wohnzimmer ein")
    assert r.kind == "unclear"
    assert len(h.fhem.writes) == 1
    assert "ist jetzt" not in r.text
